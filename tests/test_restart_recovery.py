"""Restart recovery, broker reconciliation, trading calendar and gap-fill tests."""
import datetime
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

_tmp = tempfile.TemporaryDirectory()
os.environ.setdefault('DATABASE_URL', 'sqlite:///' + _tmp.name + '/recovery.db')

from config.settings import TradingConfig
from core import market_calendar
from core.state import BotState
from core.strategy import ORBStrategy
from db.database import engine as db_engine, init_db
from db.open_positions import clear_open_position, load_open_position, save_open_position
from execution.equity_engine import EquityEngine
from execution.order_safety import ExecutionBlocked, verify_flat_broker
from execution.trading_engine import TradingEngine

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
TODAY = datetime.datetime.now(IST).date()


def setUpModule():
    assert 'trading.db' not in str(db_engine.url), 'tests must never touch the real database'
    init_db()


def equity(paper=True, positions=None):
    broker = Mock()
    broker.kite.positions.return_value = {'net': positions or []}
    eng = EquityEngine(dict(id=7, name='eq', symbol='ABC', engine_type='EQUITY_ORB',
                            rules=dict(qty=10)), broker, 99)
    eng.paper = paper
    return eng


def save_eq(day=TODAY, mode='PAPER', direction='LONG'):
    save_open_position(99, 'EQUITY', 7, mode, 'ABC', direction, 10, 100.0,
                       stop_px=98.0, target_px=104.0, trading_day=day)


class EquityRestore(unittest.TestCase):
    def tearDown(self):
        for m in ('PAPER', 'LIVE'):
            clear_open_position(99, 'EQUITY', 7, m)

    def test_paper_position_resumes(self):
        save_eq()
        eng = equity()
        eng._restore_open_position()
        self.assertTrue(eng.in_pos)
        self.assertEqual((eng.entry_px, eng._stop_px, eng._target_px, eng.qty), (100.0, 98.0, 104.0, 10))

    def test_stale_record_is_dropped_not_adopted(self):
        save_eq(day=TODAY - datetime.timedelta(days=1))
        eng = equity()
        with patch('execution.equity_engine.send_trade_alert') as alert:
            eng._restore_open_position()
        self.assertFalse(eng.in_pos)
        self.assertIsNone(load_open_position(99, 'EQUITY', 7, 'PAPER'))
        alert.assert_called_once()

    def test_live_adopts_when_broker_matches(self):
        save_eq(mode='LIVE')
        eng = equity(False, [dict(tradingsymbol='ABC', product='MIS', quantity=10)])
        eng._restore_open_position()
        self.assertTrue(eng.in_pos)
        self.assertFalse(eng.execution_blocked)

    def test_live_closed_at_broker_clears_and_stands_down(self):
        save_eq(mode='LIVE')
        eng = equity(False, [dict(tradingsymbol='ABC', product='MIS', quantity=0)])
        with patch('execution.equity_engine.send_trade_alert'):
            eng._restore_open_position()
        self.assertFalse(eng.in_pos)
        self.assertTrue(eng.done)
        self.assertIsNone(load_open_position(99, 'EQUITY', 7, 'LIVE'))

    def test_live_quantity_mismatch_blocks_execution(self):
        save_eq(mode='LIVE')
        eng = equity(False, [dict(tradingsymbol='ABC', product='MIS', quantity=4)])
        eng._restore_open_position()
        self.assertTrue(eng.execution_blocked)
        self.assertFalse(eng.in_pos)

    def test_short_position_expects_negative_quantity(self):
        save_eq(mode='LIVE', direction='SHORT')
        eng = equity(False, [dict(tradingsymbol='ABC', product='MIS', quantity=-10)])
        eng._restore_open_position()
        self.assertTrue(eng.in_pos)
        self.assertEqual(eng.direction, 'SHORT')


class OptionsRestore(unittest.TestCase):
    def tearDown(self):
        for m in ('PAPER', 'LIVE'):
            clear_open_position(99, 'OPTIONS', None, m)

    def _engine(self, broker=None):
        broker = broker or Mock()
        broker.get_historical_data.return_value = [dict(high=120.0, low=95.0)]
        return TradingEngine(TradingConfig(), BotState(app_mode='PAPER'), broker, user_id=99)

    def test_open_option_position_round_trips(self):
        a = self._engine()
        a.state.position_type, a.state.entry_prem, a.state.option_label = 'CALL', 150.0, 'NIFTY 24000 CE'
        a.state.entry_nifty_px, a.state.or_high, a.state.or_low = 24010.0, 24005.0, 23950.0
        a.strategy.strike, a.strategy.target_prem, a.strategy.initial_sl_px = 24000, 280.0, 23950.0
        a.strategy._expiry_date = TODAY + datetime.timedelta(days=3)
        a._persist_position(False)

        b = self._engine()
        with patch('execution.trading_engine.send_trade_alert'), \
             patch.object(TradingEngine, '_backfill_option_chart'):
            self.assertTrue(b._restore_open_position(False))
        self.assertTrue(b.strategy.in_position and b.strategy.has_traded)
        self.assertEqual((b.strategy.strike, b.strategy.target_prem, b.strategy.initial_sl_px),
                         (24000, 280.0, 23950.0))
        self.assertEqual((b.state.position_type, b.state.entry_prem), ('CALL', 150.0))
        self.assertEqual(b.state.current_high, 120.0)   # day range rebuilt from candles

    def test_live_option_closed_at_broker_is_not_resumed(self):
        a = self._engine()
        a._live_symbol, a._live_quantity = 'NIFTY24DEC24000CE', 75
        a.state.position_type, a.state.entry_prem = 'CALL', 150.0
        a.strategy.target_prem = 280.0
        a._persist_position(True)
        broker = Mock()
        broker.kite.positions.return_value = {'net': []}
        b = self._engine(broker)
        with patch('execution.trading_engine.send_trade_alert'):
            self.assertFalse(b._restore_open_position(True))
        self.assertFalse(b.strategy.in_position)
        self.assertTrue(b.strategy.has_traded)
        self.assertIsNone(load_open_position(99, 'OPTIONS', None, 'LIVE'))

    def test_new_session_resets_day_state_but_keeps_controls(self):
        e = self._engine()
        e.state.trades_enabled = True
        e.state.or_high, e.state.net_pnl = 24000.0, 500.0
        e.strategy.has_traded = True
        e._new_session()
        self.assertEqual((e.state.or_high, e.state.net_pnl, e.strategy.has_traded), (0.0, 0.0, False))
        self.assertTrue(e.state.trades_enabled)


class LiveStartGuard(unittest.TestCase):
    def _broker(self, net, orders=()):
        b = Mock()
        b.kite.positions.return_value = {'net': net}
        b.kite.orders.return_value = list(orders)
        return b

    def test_unexplained_position_blocks(self):
        with self.assertRaises(ExecutionBlocked):
            verify_flat_broker(self._broker([dict(tradingsymbol='X', quantity=5)]))

    def test_recorded_position_is_allowed(self):
        verify_flat_broker(self._broker([dict(tradingsymbol='X', quantity=5)]), {'X': 5})

    def test_recorded_position_with_wrong_quantity_blocks(self):
        with self.assertRaises(ExecutionBlocked):
            verify_flat_broker(self._broker([dict(tradingsymbol='X', quantity=3)]), {'X': 5})

    def test_pending_order_still_blocks(self):
        with self.assertRaises(ExecutionBlocked):
            verify_flat_broker(self._broker([], [dict(status='OPEN')]))


class Calendar(unittest.TestCase):
    def test_weekend_and_listed_holiday_are_closed(self):
        self.assertFalse(market_calendar.is_trading_day(datetime.date(2026, 12, 26)))   # Saturday
        self.assertFalse(market_calendar.is_trading_day(datetime.date(2026, 12, 25)))   # holiday
        self.assertTrue(market_calendar.is_trading_day(datetime.date(2026, 12, 24)))

    def test_next_trading_day_skips_holiday_and_weekend(self):
        self.assertEqual(market_calendar.next_trading_day(datetime.date(2026, 12, 24)),
                         datetime.date(2026, 12, 28))


class StopGapFill(unittest.TestCase):
    def _exit(self, open_px):
        st = BotState(app_mode='BACKTEST')
        s = ORBStrategy(TradingConfig(), st)
        st.or_high, st.or_low = 110, 100
        ts = int(datetime.datetime(2026, 12, 10, 10, 0, tzinfo=IST).timestamp())
        self.assertEqual(s.process_tick(ts, datetime.time(10, 0), 112, 113, 111, 112)['action'], 'BUY')
        s.initial_sl_px, st.current_high, st.current_low = 100.0, 113, 100
        return s.process_tick(ts + 60, datetime.time(10, 1), open_px, open_px + .5, open_px - 1, open_px)

    def test_gap_through_stop_fills_worse_than_the_stop(self):
        normal, gapped = self._exit(100.5), self._exit(90.0)
        self.assertLess(gapped['price'], normal['price'])


if __name__ == '__main__':
    unittest.main()

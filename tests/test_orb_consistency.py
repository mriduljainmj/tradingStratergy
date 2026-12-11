"""ORB parity between backtest, paper and live: late starts, opening range
sourcing, bar tie-breaks, real-price entry, lot-size guard, holiday calendar."""
import datetime
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

_tmp = tempfile.TemporaryDirectory()
os.environ.setdefault('DATABASE_URL', 'sqlite:///' + _tmp.name + '/orb.db')

from config.settings import TradingConfig
from core.options_math import OptionsMath
from core.state import BotState
from core.strategy import ORBStrategy
from execution.historical_backtest import HistoricalBacktester
from execution.trading_engine import TradingEngine

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
DAY = datetime.date(2026, 12, 11)          # a Friday


def at(h, m, s=0):
    return datetime.datetime(DAY.year, DAY.month, DAY.day, h, m, s, tzinfo=IST)


def candle(h, m, o, hi, lo, c):
    return dict(date=at(h, m), open=o, high=hi, low=lo, close=c, volume=1)


def flat_open(until_minute_exclusive=35, hi=24010.0, lo=23990.0):
    """09:15 .. 09:(until-1) candles, range lo..hi."""
    return [candle(9, m, 24000, hi if m == 20 else 24005, lo if m == 25 else 23995, 24000)
            for m in range(15, until_minute_exclusive)]


def engine(records, now, direction='BOTH'):
    broker = Mock()
    broker.get_historical_data.return_value = records
    cfg = TradingConfig()
    state = BotState(app_mode='PAPER')
    state.trade_direction = direction
    eng = TradingEngine(cfg, state, broker, user_id=None)
    clock = patch('execution.trading_engine._now', return_value=now)
    clock.start()
    return eng, clock


class StrategyTieBreak(unittest.TestCase):
    def strat(self):
        cfg = TradingConfig()
        st = BotState(app_mode='BACKTEST')
        st.or_high, st.or_low = 24010.0, 23990.0
        return ORBStrategy(cfg, st), st

    def test_wide_bar_picks_the_level_nearest_the_open(self):
        s, st = self.strat()
        sig = s._look_for_entry(1_700_000_000, datetime.time(9, 36), 24008, 24020, 23980)
        self.assertEqual(sig['type'], 'CALL')
        s, st = self.strat()
        sig = s._look_for_entry(1_700_000_000, datetime.time(9, 36), 23992, 24020, 23980)
        self.assertEqual(sig['type'], 'PUT')

    def test_restricted_direction_still_trades_its_side(self):
        s, st = self.strat()
        st.trade_direction = 'PUT'
        sig = s._look_for_entry(1_700_000_000, datetime.time(9, 36), 24008, 24020, 23980)
        self.assertEqual(sig['type'], 'PUT')


class LateStart(unittest.TestCase):
    def test_breakout_before_start_is_missed_not_traded_late(self):
        records = flat_open() + [candle(9, 40, 24009, 24030, 24005, 24025)] + \
            [candle(9, m, 24025, 24035, 24020, 24030) for m in range(41, 60)]
        eng, clock = engine(records, at(10, 0, 5))
        try:
            eng._backfill_session()
        finally:
            clock.stop()
        self.assertTrue(eng.strategy.has_traded)
        self.assertTrue(eng._or_synced)
        self.assertEqual(eng.state.or_high, 24010.0)
        self.assertEqual(eng.state.or_low, 23990.0)
        # The day's high includes bars AFTER the opening range (trail anchor).
        self.assertEqual(eng.state.current_high, 24035.0)

    def test_no_breakout_yet_keeps_the_day_open(self):
        records = flat_open() + [candle(9, m, 24000, 24008, 23995, 24001) for m in range(35, 60)]
        eng, clock = engine(records, at(10, 0, 5))
        try:
            eng._backfill_session()
        finally:
            clock.stop()
        self.assertFalse(eng.strategy.has_traded)

    def test_other_direction_breakout_does_not_use_up_a_restricted_day(self):
        records = flat_open() + [candle(9, 40, 24009, 24030, 24005, 24025)]
        eng, clock = engine(records, at(9, 50, 5), direction='PUT')
        try:
            eng._backfill_session()
        finally:
            clock.stop()
        self.assertFalse(eng.strategy.has_traded)

    def test_current_forming_minute_is_not_treated_as_history(self):
        records = flat_open() + [candle(9, 59, 24009, 24030, 24005, 24025)]
        eng, clock = engine(records, at(9, 59, 30))
        try:
            eng._backfill_session()
        finally:
            clock.stop()
        self.assertFalse(eng.strategy.has_traded)

    def test_incomplete_opening_range_still_pauses_the_engine(self):
        records = [r for r in flat_open() if r['date'].minute != 22]
        eng, clock = engine(records, at(9, 50, 5))
        try:
            with self.assertRaises(RuntimeError):
                eng._backfill_session()
        finally:
            clock.stop()


class OpeningRangeSync(unittest.TestCase):
    def test_candle_range_replaces_narrower_tick_range(self):
        eng, clock = engine(flat_open(), at(9, 35, 4))
        try:
            eng.state.or_high, eng.state.or_low = 24004.0, 23996.0     # 1-second samples
            self.assertTrue(eng._sync_opening_range(at(9, 35, 4)))
        finally:
            clock.stop()
        self.assertEqual((eng.state.or_low, eng.state.or_high), (23990.0, 24010.0))
        self.assertTrue(eng._or_synced)

    def test_incomplete_candles_hold_entries(self):
        eng, clock = engine(flat_open()[:-1], at(9, 35, 1))
        try:
            self.assertFalse(eng._sync_opening_range(at(9, 35, 1)))
        finally:
            clock.stop()
        self.assertFalse(eng._or_synced)


class BacktestEntryPricing(unittest.TestCase):
    def records(self):
        rows = flat_open()
        rows += [candle(9, 35, 24009, 24030, 24005, 24025)]            # breakout bar
        rows += [candle(9, m, 24025, 24040, 24020, 24035) for m in range(36, 45)]
        return rows

    def test_missing_entry_candle_keeps_the_whole_day_on_black_scholes(self):
        bt = HistoricalBacktester(TradingConfig(), Mock())
        entry_minute = int(at(9, 35).timestamp())
        # Real data exists only from the NEXT minute — using it would peek ahead.
        opt_map = {entry_minute + 60 * k: 120.0 + k for k in range(1, 9)}
        _state, strat = bt._simulate_day(self.records(), 'BOTH', opt_map)
        self.assertTrue(getattr(strat, '_entry_real_missing', False))

    def test_real_entry_candle_is_used(self):
        bt = HistoricalBacktester(TradingConfig(), Mock())
        entry_minute = int(at(9, 35).timestamp())
        opt_map = {entry_minute + 60 * k: 120.0 + k for k in range(0, 9)}
        state, strat = bt._simulate_day(self.records(), 'BOTH', opt_map)
        self.assertFalse(getattr(strat, '_entry_real_missing', False))
        self.assertAlmostEqual(state.entry_prem, round(120.0 * 1.001, 2), places=2)


class LiveLotSize(unittest.TestCase):
    def test_wrong_lot_size_blocks_before_any_order_is_recorded(self):
        broker = Mock()
        broker.get_funds.return_value = dict(available=10_000_000.0)
        broker.find_option_tradingsymbol.return_value = 'NIFTY26DEC24000CE'
        broker.lot_size_for.return_value = 50            # broker lot differs from config (65)
        cfg = TradingConfig()
        state = BotState(app_mode='LIVE')
        state.trades_enabled = True
        eng = TradingEngine(cfg, state, broker, user_id=None)
        eng.strategy.in_position = True
        sig = dict(action='BUY', type='CALL', price=100.0, risk=20.0, target=230.0, strike=24000)
        with patch.object(eng, '_backfill_option_chart'), \
             patch('execution.order_safety.confirmed_order') as order, \
             patch('execution.trading_engine.send_trade_alert'):
            result = eng._execute_signal(sig, real_money=True)
        self.assertIs(result, False)
        order.assert_not_called()
        self.assertFalse(state.trades_enabled)
        self.assertTrue(eng.strategy.has_traded)
        self.assertFalse(eng.strategy.in_position)


class HolidayCalendar(unittest.TestCase):
    def test_expiry_and_trading_day_use_one_holiday_list(self):
        # Republic Day 2027 is a Tuesday: weekly expiry moves to the next Tuesday.
        self.assertEqual(OptionsMath.get_expiry_date(datetime.date(2027, 1, 25)),
                         datetime.date(2027, 2, 2))
        self.assertFalse(OptionsMath.is_trading_day(datetime.date(2027, 1, 26)))
        # The built-in 2026 list is visible to the engines' calendar too.
        from core import market_calendar
        self.assertFalse(market_calendar.is_trading_day(datetime.date(2026, 3, 3)))


if __name__ == '__main__':
    unittest.main()

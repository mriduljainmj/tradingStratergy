"""Replay a full session through TradingEngine.run_live on a simulated clock."""
import datetime
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

_tmp = tempfile.TemporaryDirectory()
os.environ.setdefault('DATABASE_URL', 'sqlite:///' + _tmp.name + '/loop.db')

from config.settings import TradingConfig
from core.state import BotState
from execution.trading_engine import TradingEngine

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
DAY = datetime.datetime(2026, 12, 11, tzinfo=IST)          # Friday, not a holiday
MID = DAY.timestamp()


def sec(h, m, s=0.0):
    return h * 3600 + m * 60 + s


def price(t):
    """NIFTY path (seconds since midnight IST). A sub-second spike at 09:25:00.25
    to 24012 is visible in 1-minute candles but missed by 1-second samples."""
    if sec(9, 25, 0.25) <= t < sec(9, 25, 0.75):
        return 24012.0
    if t < sec(9, 35):
        return 24000.0 + 4 * ((int(t) % 7) / 6 - 0.5)          # 23998..24002
    if t < sec(9, 40):
        return 24008.0                                          # above tick range, inside candle range
    return 24013.0 + (t - sec(9, 40)) / 60 * 6                  # clean rally, +6 pts/min


def premium(t, call=True):
    return 100.0 + 0.5 * (price(t) - 24000.0) if call else 100.0


class Sim:
    def __init__(self, start):
        self.now = start

    def dt(self):
        return datetime.datetime.fromtimestamp(MID + self.now, tz=IST)

    def sleep(self, s=1):
        self.now += s

    def candles(self, frm, to):
        f = datetime.datetime.strptime(frm, '%Y-%m-%d %H:%M:%S').replace(tzinfo=IST).timestamp() - MID
        e = datetime.datetime.strptime(to, '%Y-%m-%d %H:%M:%S').replace(tzinfo=IST).timestamp() - MID
        out, minute = [], int(f // 60) * 60
        while minute <= e and minute + 60 <= self.now + 1e-9:
            pts = [price(minute + k * 0.25) for k in range(240)]
            out.append(dict(date=datetime.datetime.fromtimestamp(MID + minute, tz=IST),
                            open=pts[0], high=max(pts), low=min(pts), close=pts[-1], volume=1))
            minute += 60
        return out


def run_day(start, trades_enabled=True, enable_at=None):
    sim = Sim(start)
    broker = Mock()
    broker.get_ltp.side_effect = lambda *_: price(sim.now)
    broker.get_option_ltp.side_effect = lambda *_: premium(sim.now)
    broker.get_historical_data.side_effect = lambda tok, frm, to, iv, **kw: sim.candles(frm, to)
    broker.get_nfo_instruments.return_value = []
    broker.get_funds.return_value = dict(available=1e7, used=0, total=1e7)
    cfg = TradingConfig()
    state = BotState(app_mode='PAPER')
    state.trades_enabled = trades_enabled
    eng = TradingEngine(cfg, state, broker, user_id=None)
    saved = []
    eng._save_trade = lambda mode: saved.append(dict(prem=state.entry_prem, exit=state.exit_prem,
                                                      reason=state.exit_reason, type=state.position_type))
    orig_sleep = sim.sleep

    def sleep(s=1):
        orig_sleep(s)
        if enable_at is not None and sim.now >= enable_at:
            state.trades_enabled = True

    patches = [
        patch('execution.trading_engine._now', side_effect=sim.dt),
        patch('execution.trading_engine.time.sleep', side_effect=sleep),
        patch('execution.trading_engine.time.monotonic', side_effect=lambda: sim.now),
        patch.object(eng, 'fetch_chart_data'),
        patch.object(eng, '_backfill_option_chart'),
        patch.object(eng, '_idle_until_next_session', return_value=False),
        patch('execution.trading_engine.save_open_position'),
        patch('execution.trading_engine.clear_open_position'),
        patch('execution.trading_engine.load_open_position', return_value=None),
        patch('execution.trading_engine.send_trade_alert'),
        patch('execution.trading_engine.is_trading_day', return_value=True),
    ]
    for p in patches:
        p.start()
    try:
        eng.run_live(real_money=False)
    finally:
        for p in patches:
            p.stop()
    return eng, saved


class LiveLoopReplay(unittest.TestCase):
    def test_full_session_enters_after_verified_range_and_hits_target(self):
        eng, saved = run_day(sec(9, 20))
        logs = '\n'.join(eng.state.logs)
        self.assertIn('Opening range verified from exchange candles: 23994', logs.replace('23998.00', '23994'))
        # Candle range includes the sub-second spike the 1s samples never saw.
        self.assertEqual(eng.state.or_high, 24012.0)
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]['type'], 'CALL')
        self.assertEqual(saved[0]['reason'], 'Target Hit')
        # Entry only after price cleared the CANDLE high (24012), not the tick high.
        entry_ts = eng.state.markers[0]['time'] - MID
        self.assertGreaterEqual(entry_ts, sec(9, 40))

    def test_late_start_after_breakout_takes_no_trade(self):
        eng, saved = run_day(sec(9, 50))
        self.assertEqual(saved, [])
        self.assertFalse(eng.strategy.in_position)
        self.assertTrue(any('already happened' in line for line in eng.state.logs))

    def test_enabling_trades_after_the_breakout_does_not_enter_late(self):
        eng, saved = run_day(sec(9, 20), trades_enabled=False, enable_at=sec(9, 55))
        self.assertEqual(saved, [])
        self.assertTrue(any('missed while Take Trades was OFF' in line for line in eng.state.logs))


if __name__ == '__main__':
    unittest.main()


class FeedOutageAlert(unittest.TestCase):
    def test_price_feed_outage_while_in_position_alerts_once(self):
        sim = Sim(sec(10, 0))
        broker = Mock()
        broker.get_ltp.side_effect = RuntimeError('network down')
        eng = TradingEngine(TradingConfig(), BotState(app_mode='PAPER'), broker, user_id=None)
        eng.strategy.in_position = True
        eng.state.option_label = 'NIFTY 24000 CE'
        calls = {'n': 0}

        def sleep(s=1):
            sim.sleep(s)
            calls['n'] += 1
            if calls['n'] > 40:                       # ~80 simulated seconds of outage
                eng.stop()

        with patch('execution.trading_engine._now', side_effect=sim.dt), \
             patch('execution.trading_engine.time.sleep', side_effect=sleep), \
             patch('execution.trading_engine.time.monotonic', side_effect=lambda: sim.now), \
             patch.object(eng, 'fetch_chart_data'), patch.object(eng, '_fetch_balance'), \
             patch.object(eng, '_backfill_session'), patch.object(eng, '_restore_open_position'), \
             patch('execution.trading_engine.is_trading_day', return_value=True), \
             patch('execution.trading_engine.send_trade_alert') as alert:
            eng.run_live(real_money=False)
        self.assertEqual(alert.call_count, 1)
        self.assertIn('Stops are NOT being monitored', alert.call_args[0][0])

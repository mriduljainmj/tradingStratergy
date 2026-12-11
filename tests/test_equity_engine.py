import datetime
import unittest
from unittest.mock import Mock, patch

import execution.equity_engine as ee
from execution.equity_engine import EquityEngine


def make(etype="EMA_CROSS", **rules):
    base = dict(qty=10, sl_pct=1, tgt_pct=2, ema_fast=2, ema_slow=4, slippage_pct=0)
    base.update(rules)
    eng = EquityEngine(dict(id=1, name="t", symbol="TEST", engine_type=etype, rules=base), Mock(), 1)
    eng._todays_strategy_pnl = lambda: 0.0
    eng._persist_position = lambda: None   # keep unit tests off the real DB
    return eng


def feed(eng, prices, t=datetime.time(10, 0)):
    """One tick per price, each in its own simulated minute."""
    minute = [0]
    def fake_time():
        return minute[0] * 60
    with patch.object(ee.time, "time", fake_time):
        for p in prices:
            minute[0] += 1
            eng._on_tick(p, t)


class EmaCrossTests(unittest.TestCase):
    def test_no_entry_when_already_above_at_start(self):
        eng = make()
        feed(eng, [100, 101, 102, 103, 104, 105, 106])   # fast stays above slow
        self.assertFalse(eng.in_pos)

    def test_enters_on_true_cross_up(self):
        eng = make()
        feed(eng, [110, 108, 106, 104, 102, 100, 98, 101, 106])
        self.assertTrue(eng.in_pos)

    def test_stop_fills_at_gap_price_not_stop(self):
        eng = make("EQUITY_ORB")
        eng.paper = True
        eng.in_pos, eng.entry_px, eng._stop_px, eng._target_px = True, 100.0, 99.0, 102.0
        eng._exit = Mock()
        feed(eng, [95.0])
        eng._exit.assert_called_once_with(95.0, "Stop Loss Hit")

    def test_short_charges_use_correct_legs(self):
        # long: buy 100, sell 101  vs short: sell 100, buy 99 — STT is on the SELL leg
        long_c = ee.equity_intraday_charges(100 * 10, 101 * 10)
        short_c = ee.equity_intraday_charges(99 * 10, 100 * 10)
        self.assertLess(short_c, long_c)   # smaller sell notional -> smaller STT


if __name__ == "__main__":
    unittest.main()

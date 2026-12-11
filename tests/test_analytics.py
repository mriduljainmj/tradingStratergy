"""Results/analytics regressions: insights crash, drawdown %, import dedupe, Kite-sync duplicates."""
import datetime
import unittest
from unittest.mock import Mock, patch

import test_dashboard as fixtures   # first: points DATABASE_URL at a temp DB before anything imports db

import pandas as pd

from config.settings import TradingConfig
from dashboard import analytics_routes as ar

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


class AnalyticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.DashboardSmokeTests.setUpClass()
        cls.client = fixtures.DashboardSmokeTests.client
        cls.h = fixtures.DashboardSmokeTests.headers[0]

    def _trade(self, day, net, **extra):
        body = dict(date=day, trade_mode='PAPER', position_type='CALL', gross_pnl=net + 5,
                    charges=5, net_pnl=net, quantity=75, entry_prem=100, exit_prem=110, **extra)
        r = self.client.post('/api/trades', json=body, headers=self.h)
        self.assertEqual(r.status_code, 201, r.json)

    def test_insights_does_not_crash_for_a_profitable_year(self):
        for i, net in enumerate((400, 250, -100)):
            self._trade(f'2019-03-0{i + 1}', net)
        r = self.client.get('/api/analytics/insights?mode=PAPER&from=2019-01-01&to=2019-12-31', headers=self.h)
        self.assertEqual(r.status_code, 200, r.json)
        year = r.json['data']['yearly'][0]
        self.assertEqual(year['year'], 2019)
        self.assertGreater(year['bleed_pct'], 0)
        self.assertGreater(r.json['data']['sortino_ratio'], 0)

    def test_drawdown_percent_uses_the_peak_it_fell_from(self):
        for i, net in enumerate((100, 100, -50, 300)):
            self._trade(f'2018-05-0{i + 1}', net)
        r = self.client.get('/api/analytics/summary?mode=PAPER&from=2018-01-01&to=2018-12-31', headers=self.h)
        self.assertEqual(r.json['max_drawdown'], -50)
        self.assertEqual(r.json['max_drawdown_pct'], -25.0)   # 50 off a peak of 200, not of 450

    def test_trade_book_import_does_not_multiply_fills(self):
        raw = pd.DataFrame([
            ['symbol', 'trade_date', 'trade_type', 'quantity', 'price'],
            ['NIFTY24DEC24000PE', '2026-12-10', 'buy', 75, 100],
            ['NIFTY24DEC24000PE', '2026-12-10', 'buy', 75, 110],
            ['NIFTY24DEC24000PE', '2026-12-10', 'sell', 75, 130],
            ['NIFTY24DEC24000PE', '2026-12-10', 'sell', 75, 150],
            ['RELIANCE', '2026-12-10', 'buy', 10, 1000],
            ['RELIANCE', '2026-12-10', 'sell', 10, 1010],
        ])
        out = ar._detect_and_clean(raw)
        self.assertEqual(len(out), 2)                       # one row per symbol, not 4 + 1
        opt = out[out.symbol == 'NIFTY24DEC24000PE'].iloc[0]
        self.assertEqual((opt.quantity, opt.buy_price, opt.sell_price, opt.position_type),
                         (150, 105.0, 140.0, 'PUT'))
        self.assertEqual(out[out.symbol == 'RELIANCE'].iloc[0].position_type, 'EQUITY')

    def test_reimporting_the_same_file_is_idempotent(self):
        df = pd.DataFrame([dict(symbol='IMPTEST', trade_date=datetime.date(2017, 1, 2),
                                exit_date=datetime.date(2017, 1, 2), quantity=10, buy_price=100.0,
                                sell_price=110.0, gross_pnl=100.0, charges=5.0, net_pnl=95.0,
                                position_type='EQUITY')])
        self.assertEqual(ar._insert_imported_trades(df, 424242), 1)
        self.assertEqual(ar._insert_imported_trades(df, 424242), 0)

    def _sync(self, fills):
        broker = Mock()
        broker.kite.trades.return_value = fills
        broker.config = TradingConfig()
        with patch.object(ar, '_get_broker_for_user', return_value=broker):
            return self.client.post('/api/kite/trades/sync', headers=self.h)

    def test_kite_sync_does_not_duplicate_the_engines_own_live_trade(self):
        today = ar._ist_today().isoformat()
        r = self.client.post('/api/trades', headers=self.h, json=dict(
            date=today, trade_mode='LIVE', symbol='NIFTY', position_type='CALL', strike=24000,
            quantity=75, entry_prem=100, exit_prem=110, gross_pnl=750, charges=40, net_pnl=710))
        self.assertEqual(r.status_code, 201)
        fills = [dict(tradingsymbol='NIFTY24DEC24000CE', quantity=75, average_price=100.0,
                      transaction_type='BUY', fill_timestamp=f'{today} 09:40:00', product='MIS'),
                 dict(tradingsymbol='NIFTY24DEC24000CE', quantity=75, average_price=110.0,
                      transaction_type='SELL', fill_timestamp=f'{today} 10:05:00', product='MIS')]
        out = self._sync(fills).json
        self.assertEqual((out['synced'], out['skipped']), (0, 1))

    def test_synced_equity_is_equity_not_call_and_uses_equity_charges(self):
        matched = ar._match_kite_trades([
            dict(tradingsymbol='SYNCEQ', quantity=100, average_price=100.0, transaction_type='BUY',
                 fill_timestamp='2026-12-10 09:30:00', product='MIS'),
            dict(tradingsymbol='SYNCEQ', quantity=100, average_price=101.0, transaction_type='SELL',
                 fill_timestamp='2026-12-10 10:00:00', product='MIS'),
            dict(tradingsymbol='SYNCEQ', quantity=0, average_price=0, transaction_type='SELL',
                 fill_timestamp='2026-12-10 10:00:00', product='MIS')], TradingConfig())
        t = matched[0]
        self.assertEqual(t['option_type'], 'EQUITY')
        from execution.equity_engine import equity_intraday_charges
        self.assertEqual(t['charges'], equity_intraday_charges(100 * 100.0, 100 * 101.0))

    def test_last_sell_is_the_exit_time(self):
        m = ar._match_kite_trades([
            dict(tradingsymbol='NIFTY24DEC24000CE', quantity=150, average_price=100.0, transaction_type='BUY',
                 fill_timestamp='2026-12-10 09:30:00'),
            dict(tradingsymbol='NIFTY24DEC24000CE', quantity=75, average_price=120.0, transaction_type='SELL',
                 fill_timestamp='2026-12-10 10:00:00'),
            dict(tradingsymbol='NIFTY24DEC24000CE', quantity=75, average_price=120.0, transaction_type='SELL',
                 fill_timestamp='2026-12-10 11:00:00')], TradingConfig())[0]
        self.assertTrue(m['exit_time'].endswith('11:00:00'))


if __name__ == '__main__':
    unittest.main()

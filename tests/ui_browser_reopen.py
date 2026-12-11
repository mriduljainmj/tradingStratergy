"""Browser reopen regression using isolated server state; no broker orders.

The worker is an idle fixture, so this checks browser/session lifecycle and
manual-exit queuing, not broker fills or automatic exit execution.
"""
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_dashboard import DashboardSmokeTests
from core.engine_pool import engine_pool
from execution.trading_engine import TradingEngine
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright, expect

DashboardSmokeTests.setUpClass()
ue = engine_pool.get_or_create(1)
ue._engine = TradingEngine(ue.config, ue.state, ue.broker, user_id=1)
strategy = ue._engine.strategy
strategy.in_position = True
ue.state.option_label = 'NIFTY 22400 PE'
ue.state.entry_prem = 100
ue.state.trades_enabled = True
ue.state.option_prices = [dict(time=1791782700, open=100, high=110, low=99, close=105)]
stop = threading.Event()
ue._thread = threading.Thread(target=stop.wait, daemon=True)
ue._thread.start()
server = make_server('127.0.0.1', 0, DashboardSmokeTests.app, threaded=True)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{server.server_port}'


def sign_in(browser):
    page = browser.new_page()
    writes = []
    page.on('request', lambda r: writes.append(r.url) if r.method == 'POST' else None)
    page.goto(base + '/overview')
    page.wait_for_url('**/login')
    page.get_by_label('Email address').fill('user0@example.test')
    page.get_by_label('Password', exact=True).fill('TestPassword123')
    page.locator('form button.btn.primary').click()
    page.wait_for_url('**/overview')
    expect(page.get_by_role('heading', name='Current position', exact=True)).to_be_visible()
    assert all(url.endswith('/auth/login') for url in writes), writes
    return page


try:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = sign_in(browser)
        expect(page.get_by_role('heading', name='NIFTY 22400 PE', level=2)).to_be_visible()
        browser.close()
        assert ue.is_running and strategy.in_position

        # New browser has no sessionStorage: sign in to the same server engine.
        browser = p.chromium.launch()
        page = sign_in(browser)
        expect(page.get_by_role('heading', name='NIFTY 22400 PE', level=2)).to_be_visible()
        expect(page.get_by_role('button', name='Fit option chart data', exact=True)).to_be_enabled()
        assert engine_pool.get(1) is ue and ue._engine.strategy is strategy
        assert ue.state.trades_enabled and ue.state.entry_prem == 100
        page.get_by_role('button', name='Close paper trade', exact=True).click()
        page.get_by_role('alertdialog').get_by_role('button', name='Close paper trade', exact=True).click()
        expect(page.get_by_text('Trading controls updated.', exact=True)).to_be_visible()
        assert ue.state.manual_action == 'EXIT'
        browser.close()

        # Simulate the server recording an exit while the browser is absent.
        strategy.in_position = False
        ue.state.manual_action = ''
        ue.state.exit_prem = 110
        browser = p.chromium.launch()
        page = sign_in(browser)
        expect(page.get_by_text('No open position', exact=True)).to_be_visible()
        expect(page.get_by_text('No active strategy trade', exact=True)).to_be_visible()
        expect(page.get_by_role('heading', name='NIFTY 22400 PE', level=2)).to_have_count(0)
        assert ue.is_running
        browser.close()
        print('PASS: browser reopening preserves open position and exit control; closed position clears the chart.')
finally:
    stop.set()
    ue._thread.join(timeout=2)
    server.shutdown()

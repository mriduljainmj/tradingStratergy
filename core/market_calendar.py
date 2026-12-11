"""Trading-day calendar: weekends + configured NSE holidays (+ env override)."""
import datetime
import json
import os
from functools import lru_cache
from pathlib import Path

_FILE = Path(__file__).resolve().parents[1] / 'config' / 'market_holidays.json'


@lru_cache(maxsize=1)
def holidays() -> frozenset:
    found = set()
    try:
        from core.options_math import _NSE_HOLIDAYS
        found.update(_NSE_HOLIDAYS)
    except Exception:
        pass
    try:
        found.update(datetime.date.fromisoformat(d) for d in json.loads(_FILE.read_text()).get('dates', []))
    except Exception:
        pass
    for d in os.getenv('MARKET_HOLIDAYS', '').split(','):
        try:
            found.add(datetime.date.fromisoformat(d.strip()))
        except ValueError:
            pass
    return frozenset(found)


def is_trading_day(d: datetime.date) -> bool:
    return d.weekday() < 5 and d not in holidays()


def next_trading_day(d: datetime.date) -> datetime.date:
    d += datetime.timedelta(days=1)
    while not is_trading_day(d):
        d += datetime.timedelta(days=1)
    return d

"""Persist/restore an engine's open position across process restarts."""
import datetime
import json
import logging

from db.database import SessionLocal
from db.models import OpenPosition

logger = logging.getLogger(__name__)


def _match(q, user_id, kind, strategy_id, mode):
    q = q.filter(OpenPosition.user_id == user_id, OpenPosition.kind == kind,
                 OpenPosition.mode == mode)
    return q.filter(OpenPosition.strategy_id == strategy_id) if strategy_id is not None \
        else q.filter(OpenPosition.strategy_id.is_(None))


def save_open_position(user_id, kind, strategy_id, mode, symbol, direction, quantity,
                       entry_price, stop_px=None, target_px=None, entry_time=None,
                       trading_day=None, extra=None):
    """Replace any record for this engine slot. Never raises — failure is logged,
    because losing the record only costs restart recovery, not the live trade."""
    try:
        with SessionLocal() as db:
            _match(db.query(OpenPosition), user_id, kind, strategy_id, mode).delete()
            db.add(OpenPosition(
                user_id=user_id, kind=kind, strategy_id=strategy_id, mode=mode,
                symbol=symbol, direction=direction, quantity=int(quantity),
                entry_price=float(entry_price), stop_px=stop_px, target_px=target_px,
                trading_day=trading_day or datetime.date.today(),
                entry_time=entry_time, extra=json.dumps(extra or {}, default=str)))
            db.commit()
    except Exception:
        logger.exception('Could not persist open position — restart recovery unavailable')


def clear_open_position(user_id, kind, strategy_id, mode):
    try:
        with SessionLocal() as db:
            _match(db.query(OpenPosition), user_id, kind, strategy_id, mode).delete()
            db.commit()
    except Exception:
        logger.exception('Could not clear open position record')


def load_open_position(user_id, kind, strategy_id, mode):
    """Return a plain dict (with `extra` decoded) or None."""
    try:
        with SessionLocal() as db:
            row = _match(db.query(OpenPosition), user_id, kind, strategy_id, mode).first()
            if not row:
                return None
            return dict(
                symbol=row.symbol, direction=row.direction, quantity=row.quantity,
                entry_price=row.entry_price, stop_px=row.stop_px, target_px=row.target_px,
                trading_day=row.trading_day, entry_time=row.entry_time,
                extra=json.loads(row.extra or '{}'))
    except Exception:
        logger.exception('Could not load open position record')
        return None

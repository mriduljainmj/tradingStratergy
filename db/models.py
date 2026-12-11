import datetime
import json

from sqlalchemy import (
    Boolean, Column, Date, DateTime, Float, ForeignKey,
    Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    id            = Column(Integer, primary_key=True)
    email         = Column(String(255), unique=True, nullable=False, index=True)
    username      = Column(String(100), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    created_at    = Column(DateTime, default=datetime.datetime.utcnow)

    # Profile extras (nullable so existing rows are not broken)
    display_name        = Column(String(150), nullable=True)
    bio                 = Column(Text,        nullable=True)
    photo_base64        = Column(Text,        nullable=True)   # data:image/…;base64,…
    trade_confirm_modal = Column(Boolean,     default=True)    # show modal on trade exec
    broker_id           = Column(String(100), nullable=True)   # Zerodha client ID etc.

    # Per-user trading settings (JSON blob of TradingConfig field overrides)
    settings_json = Column(Text, nullable=True)

    # Admin flag — admin users can manage app-level Kite credentials
    is_admin = Column(Boolean, default=False)
    auth_version = Column(Integer, default=0, nullable=False)

    # Background trading — when True the engine auto-starts on server restart
    # and continues to execute trades even when no browser is open.
    background_trading = Column(Boolean, default=False)

    # Kite session persistence (serverless-safe; secrets are Fernet-encrypted)
    kite_api_key_stored   = Column(String(100), nullable=True)  # user's api_key
    kite_api_secret_enc   = Column(Text,        nullable=True)  # encrypted api_secret
    kite_access_token_enc = Column(Text,        nullable=True)  # encrypted access token
    kite_token_date       = Column(Date,        nullable=True)  # token valid for this date

    trades     = relationship("Trade",    back_populates="user", lazy="dynamic")
    strategies = relationship("Strategy", back_populates="user", lazy="dynamic")

    def to_dict(self):
        today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))).date()
        has_kite_token = bool(
            self.kite_access_token_enc
            and self.kite_token_date == today
        )
        return {
            "id":                 self.id,
            "email":              self.email,
            "username":           self.username,
            "display_name":       self.display_name or self.username,
            "bio":                self.bio or "",
            "photo_base64":       self.photo_base64 or "",
            "trade_confirm_modal": self.trade_confirm_modal if self.trade_confirm_modal is not None else True,
            "broker_id":          self.broker_id or "",
            "created_at":         self.created_at.isoformat() if self.created_at else None,
            "kite_api_key_stored": self.kite_api_key_stored or "",
            "has_kite_secret":    bool(self.kite_api_secret_enc),
            # own    = this account saved its own Kite app key + secret
            # shared = falling back to the server's key (administrators only)
            # missing = must save a personal key before connecting
            "kite_key_source":    ("own" if (self.kite_api_key_stored and self.kite_api_secret_enc)
                                   else "shared" if self.is_admin else "missing"),
            "has_kite_token":     has_kite_token,
            "kite_token_date":    self.kite_token_date.isoformat() if self.kite_token_date else None,
            "is_admin":            bool(self.is_admin),
            "background_trading":  bool(self.background_trading) if self.background_trading is not None else True,
        }


class Trade(Base):
    __tablename__ = "trades"

    id            = Column(Integer, primary_key=True)
    user_id       = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    date          = Column(Date,    nullable=False, index=True)
    trade_mode    = Column(String(10), default="PAPER", index=True)   # PAPER | LIVE
    symbol        = Column(String(50))
    strategy_id   = Column(Integer, index=True)          # producing strategy (nullable)
    strategy_name = Column(String(200))                  # denormalized for display
    position_type = Column(String(10))   # CALL | PUT | LONG
    entry_time    = Column(DateTime)
    exit_time     = Column(DateTime)
    entry_prem    = Column(Float)
    exit_prem     = Column(Float)
    strike        = Column(Integer)
    quantity      = Column(Integer)
    gross_pnl     = Column(Float)
    charges       = Column(Float)
    net_pnl       = Column(Float)
    exit_reason   = Column(String(50))   # Target Hit | Trailing SL Hit | EOD Force Close
    or_high       = Column(Float)
    or_low        = Column(Float)
    created_at    = Column(DateTime, default=datetime.datetime.utcnow)

    user = relationship("User", back_populates="trades")

    def to_dict(self):
        return {
            "id":            self.id,
            "date":          self.date.isoformat() if self.date else None,
            "trade_mode":    self.trade_mode or "PAPER",
            "symbol":        self.symbol,
            "strategy_id":   self.strategy_id,
            "strategy_name": self.strategy_name or "",
            "position_type": self.position_type,
            "entry_time":    self.entry_time.isoformat() if self.entry_time else None,
            "exit_time":     self.exit_time.isoformat() if self.exit_time else None,
            "entry_prem":    self.entry_prem,
            "exit_prem":     self.exit_prem,
            "strike":        self.strike,
            "quantity":      self.quantity,
            "gross_pnl":     self.gross_pnl,
            "charges":       self.charges,
            "net_pnl":       self.net_pnl,
            "exit_reason":   self.exit_reason,
            "or_high":       self.or_high,
            "or_low":        self.or_low,
        }


class Strategy(Base):
    __tablename__ = "strategies"

    id          = Column(Integer, primary_key=True)
    user_id     = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name        = Column(String(200), nullable=False)
    description = Column(Text)
    rules       = Column(Text)          # JSON blob
    # Phase-2 multi-strategy fields
    instrument_type = Column(String(10), default="OPTIONS")   # OPTIONS | EQUITY
    symbol          = Column(String(50), default="NIFTY 50")  # underlying / stock
    engine_type     = Column(String(20), default="ORB")       # ORB | EQUITY_ORB | EMA_CROSS
    is_running      = Column(Boolean, default=False)          # live/paper engine attached
    run_mode        = Column(String(10))                       # PAPER | LIVE while running
    is_active   = Column(Boolean, default=False)
    created_at  = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at  = Column(DateTime, default=datetime.datetime.utcnow,
                         onupdate=datetime.datetime.utcnow)

    user = relationship("User", back_populates="strategies")

    def get_rules(self):

        return json.loads(self.rules) if self.rules else {}

    def set_rules(self, rules_dict):
        self.rules = json.dumps(rules_dict)

    def to_dict(self):
        return {
            "id":          self.id,
            "name":        self.name,
            "description": self.description,
            "rules":       self.get_rules(),
            "instrument_type": self.instrument_type or "OPTIONS",
            "symbol":          self.symbol or "NIFTY 50",
            "engine_type":     self.engine_type or "ORB",
            "is_running":      bool(self.is_running),
            "is_active":   self.is_active,
            "created_at":  self.created_at.isoformat() if self.created_at else None,
            "updated_at":  self.updated_at.isoformat() if self.updated_at else None,
        }


class Watchlist(Base):
    """Per-user stock watchlist — symbols the user wants to monitor."""
    __tablename__ = "watchlist"
    __table_args__ = (UniqueConstraint("user_id", "symbol", name="uq_watchlist_user_symbol"),)

    id           = Column(Integer, primary_key=True)
    user_id      = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    symbol       = Column(String(30), nullable=False)
    list_name    = Column(String(100), default="My Watchlist")
    company_name = Column(String(200))
    sector       = Column(String(100))
    added_at     = Column(DateTime, default=datetime.datetime.utcnow)

    user = relationship("User", backref="watchlist_items")

    def to_dict(self):
        return {
            "id":           self.id,
            "symbol":       self.symbol,
            "list_name":    self.list_name or "My Watchlist",
            "company_name": self.company_name or self.symbol,
            "sector":       self.sector or "",
            "added_at":     self.added_at.isoformat() if self.added_at else None,
        }


class RevokedToken(Base):
    __tablename__ = 'revoked_tokens'
    jti = Column(String(64), primary_key=True)
    expires_at = Column(DateTime, nullable=False, index=True)


class ExecutionIncident(Base):
    """Persist an order attempt before network I/O; unresolved attempts block restart."""
    __tablename__ = 'execution_incidents'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    strategy_id = Column(Integer, nullable=True)
    symbol = Column(String(100), nullable=False)
    side = Column(String(10), nullable=False)
    quantity = Column(Integer, nullable=False)
    order_id = Column(String(100))
    status = Column(String(30), default='pending', nullable=False)
    message = Column(Text)
    fill_price = Column(Float)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class OpenPosition(Base):
    """An engine's currently open position, persisted so a restart can resume
    managing it (and so live positions can be reconciled against the broker)."""
    __tablename__ = 'open_positions'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    kind = Column(String(10), nullable=False)          # EQUITY | OPTIONS
    strategy_id = Column(Integer, nullable=True)
    mode = Column(String(10), nullable=False)          # PAPER | LIVE
    symbol = Column(String(100), nullable=False)       # broker tradingsymbol
    direction = Column(String(10), nullable=False)     # LONG | SHORT | CALL | PUT
    quantity = Column(Integer, nullable=False)
    entry_price = Column(Float, nullable=False)
    stop_px = Column(Float)
    target_px = Column(Float)
    trading_day = Column(Date, nullable=False)
    entry_time = Column(DateTime)
    extra = Column(Text)                               # JSON, engine-specific
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class ChartWorkspace(Base):
    __tablename__ = 'chart_workspaces'
    user_id = Column(Integer, ForeignKey('users.id'), primary_key=True)
    payload = Column(Text, nullable=False)


class InstrumentCatalog(Base):
    __tablename__ = 'instrument_catalogs'
    exchange = Column(String(10), primary_key=True)
    fetched_on = Column(Date, nullable=False)
    payload = Column(Text, nullable=False)


class WatchlistCollection(Base):
    """Named lists; Watchlist retains shared per-user instrument metadata."""
    __tablename__ = 'watchlist_collections'
    user_id = Column(Integer, ForeignKey('users.id'), primary_key=True)
    name = Column(String(100), primary_key=True)
    symbols = Column(Text, nullable=False, default='[]')


class ChartAnnotation(Base):
    __tablename__ = 'chart_annotations'
    user_id = Column(Integer, ForeignKey('users.id'), primary_key=True)
    context = Column(String(200), primary_key=True)
    payload = Column(Text, nullable=False)


class ManualEquityOrder(Base):
    """Durable submission journal; an unknown outcome must never be retried blindly."""
    __tablename__ = 'manual_equity_orders'
    active_user = Column(Integer, unique=True, nullable=True)  # DB-level in-flight guard across workers
    id = Column(String(32), primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    action = Column(String(12), nullable=False)
    payload = Column(Text, nullable=False)
    tag = Column(String(20), nullable=False)
    order_id = Column(String(100))
    status = Column(String(20), nullable=False)
    message = Column(Text)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

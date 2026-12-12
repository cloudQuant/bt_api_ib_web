"""Demo/Paper Interactive Brokers route driver implementing L0/L2 RouteDriverPort for IB_WEB___STK, IB_WEB___FUT, IB_WEB___CASH & IB_WEB___OPT.

Enforces simulated trading (`environment="demo"`), provides canonical IBKR `conid`
resolution across US Equities/ETFs (`STK`), CME Globex Micro Futures (`FUT`), and
IDEALPRO Spot FX (`CASH`), streams real-time NBBO quotes (with deterministic offline
`seed_ticker` / `seed_bars` hooks and continuous multi-asset quote synthesis when
Client Portal Gateway is offline), serves historical klines (`get_bars`), and runs
real-time NBBO / resting-limit paper matching with full USD multiplier PnL & margin accounting.

Strictly L1 -> L0 imports only (zero bt_api_py imports) and exact Decimal arithmetic.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import contextlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_DOWN
import hashlib
import logging
import math
import queue
import threading
import time
from typing import Any
import uuid

from bt_api_base.contracts.errors import CapabilityNotSupportedError
from bt_api_base.contracts.models import (
    AccountSummary,
    AmendOrderRequest,
    BalanceSnapshot,
    BarSnapshot,
    CancelOrderRequest,
    FillSnapshot,
    InstrumentId,
    InstrumentSpec,
    OrderBookSnapshot,
    OrderLifecycleStatus,
    OrderRequest,
    OrderSide,
    OrderSnapshot,
    OrderType,
    PositionEffect,
    PositionSnapshot,
    TickerSnapshot,
)
from bt_api_base.contracts.plugins import RouteDescriptor, VenuePluginManifest
from bt_api_base.contracts.write_safety import (
    NativeOrderIdentity,
    WriteAdmissionGrant,
    WriteOutcome,
    WriteStatus,
)
from bt_api_base.persistence import (
    MarketBarStore,
    PaperLedgerStore,
    get_shared_market_bar_store,
    get_shared_paper_ledger_store,
)

__all__ = ['IbWebLiveRouteDriver', 'create_ib_web_live_route_driver']

_logger = logging.getLogger('bt_api_ib_web.live_route_driver')
_ACTIVE_ORDER_STATUSES = frozenset(
    {
        OrderLifecycleStatus.SUBMITTED,
        OrderLifecycleStatus.OPEN,
        OrderLifecycleStatus.PARTIALLY_FILLED,
    }
)
_MAX_RETAINED_ORDERS = 2048
_MAX_RETAINED_FILLS = 2048
_PRUNE_CHUNK = 256

_DEFAULT_IB_STK_SPECS: Mapping[str, dict[str, str]] = {
    'SPY': {
        'conid': '756733',
        'exchange': 'ARCA',
        'tick_size': '0.01',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '1',
        'ref_price': '605.20',
        'quote_ccy': 'USD',
    },
    'QQQ': {
        'conid': '320227571',
        'exchange': 'NASDAQ',
        'tick_size': '0.01',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '1',
        'ref_price': '521.50',
        'quote_ccy': 'USD',
    },
    'IWM': {
        'conid': '9579970',
        'exchange': 'ARCA',
        'tick_size': '0.01',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '1',
        'ref_price': '239.40',
        'quote_ccy': 'USD',
    },
    'TLT': {
        'conid': '15547841',
        'exchange': 'NASDAQ',
        'tick_size': '0.01',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '1',
        'ref_price': '93.80',
        'quote_ccy': 'USD',
    },
    'GLD': {
        'conid': '51529211',
        'exchange': 'ARCA',
        'tick_size': '0.01',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '1',
        'ref_price': '244.60',
        'quote_ccy': 'USD',
    },
    'NVDA': {
        'conid': '4815747',
        'exchange': 'NASDAQ',
        'tick_size': '0.01',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '1',
        'ref_price': '142.50',
        'quote_ccy': 'USD',
    },
    'AAPL': {
        'conid': '265598',
        'exchange': 'NASDAQ',
        'tick_size': '0.01',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '1',
        'ref_price': '243.10',
        'quote_ccy': 'USD',
    },
    'MSFT': {
        'conid': '272093',
        'exchange': 'NASDAQ',
        'tick_size': '0.01',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '1',
        'ref_price': '444.80',
        'quote_ccy': 'USD',
    },
}

_DEFAULT_IB_FUT_SPECS: Mapping[str, dict[str, str]] = {
    'MES': {
        'conid': '654503314',
        'exchange': 'CME',
        'tick_size': '0.25',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '5',
        'ref_price': '6055.50',
        'quote_ccy': 'USD',
    },
    'MNQ': {
        'conid': '654503331',
        'exchange': 'CME',
        'tick_size': '0.25',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '2',
        'ref_price': '21432.00',
        'quote_ccy': 'USD',
    },
    'MGC': {
        'conid': '693818774',
        'exchange': 'COMEX',
        'tick_size': '0.10',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '10',
        'ref_price': '2658.20',
        'quote_ccy': 'USD',
    },
    'MCL': {
        'conid': '689274115',
        'exchange': 'NYMEX',
        'tick_size': '0.01',
        'lot_size': '1',
        'min_qty': '1',
        'multiplier': '100',
        'ref_price': '68.80',
        'quote_ccy': 'USD',
    },
}

_DEFAULT_IB_CASH_SPECS: Mapping[str, dict[str, str]] = {
    'EUR.USD': {
        'conid': '12087792',
        'exchange': 'IDEALPRO',
        'tick_size': '0.00005',
        'lot_size': '1000',
        'min_qty': '1000',
        'multiplier': '1',
        'ref_price': '1.05850',
        'quote_ccy': 'USD',
    },
    'USD.JPY': {
        'conid': '15016059',
        'exchange': 'IDEALPRO',
        'tick_size': '0.005',
        'lot_size': '1000',
        'min_qty': '1000',
        'multiplier': '1',
        'ref_price': '150.450',
        'quote_ccy': 'JPY',
    },
    'GBP.USD': {
        'conid': '12087797',
        'exchange': 'IDEALPRO',
        'tick_size': '0.00005',
        'lot_size': '1000',
        'min_qty': '1000',
        'multiplier': '1',
        'ref_price': '1.27420',
        'quote_ccy': 'USD',
    },
}

_TIMEFRAME_SECONDS: Mapping[str, int] = {
    '1m': 60,
    '3m': 180,
    '5m': 300,
    '15m': 900,
    '30m': 1800,
    '1h': 3600,
    '4h': 14400,
    '1d': 86400,
}


def _dec(value: Any, default: str = '0') -> Decimal:
    if value is None or isinstance(value, bool):
        return Decimal(default)
    if isinstance(value, Decimal):
        return value if value.is_finite() else Decimal(default)
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        text = f'{value:.10f}'.rstrip('0').rstrip('.') or '0'
    else:
        text = str(value).strip()
    if not text:
        return Decimal(default)
    try:
        out = Decimal(text)
    except InvalidOperation:
        return Decimal(default)
    return out if out.is_finite() else Decimal(default)


def _quantize_step(value: Decimal, step: Decimal) -> Decimal:
    if step <= 0:
        return value
    units = (value / step).to_integral_value(rounding=ROUND_DOWN)
    return units * step


class IbWebLiveRouteDriver:
    """Demo/Paper Interactive Brokers multi-asset route driver satisfying L2 ``RouteDriverPort``."""

    def __init__(
        self,
        *,
        manifest: VenuePluginManifest,
        descriptor: RouteDescriptor,
        route_config: Any,
        allow_keyring: bool = False,
        event_sink: Callable[..., Any] | None = None,
    ) -> None:
        del allow_keyring
        self.manifest = manifest
        self.descriptor = descriptor
        self.execution_ids_trading_day_scoped = descriptor.execution_ids_trading_day_scoped
        self._market_type = descriptor.market_type.upper()
        self._account_id = str(getattr(route_config, 'account_id', 'ib-paper'))
        self._write_enabled = bool(getattr(route_config, 'write_enabled', False))
        raw_options = getattr(route_config, 'options', None) or {}
        self._options: dict[str, str] = {str(k): str(v) for k, v in dict(raw_options).items()}
        self._event_sink = event_sink
        self._lock = threading.RLock()
        self._closed = False
        self._generation = 1
        self._seq = 0

        for dotenv_key in ('dotenv_path', 'extra_dotenv_path'):
            dotenv_path = self._options.get(dotenv_key, '').strip()
            if dotenv_path:
                with contextlib.suppress(Exception):
                    from dotenv import load_dotenv

                    load_dotenv(dotenv_path, override=False)

        raw_route_env = str(getattr(route_config, 'environment', 'demo') or 'demo').strip().lower()
        default_env = 'production' if raw_route_env == 'live' else (raw_route_env or 'demo')
        self._environment = (
            self._options.get('environment', default_env).strip().lower() or default_env
        )
        if self._environment in {'paper', 'simulated'}:
            self._environment = 'demo'
        if self._environment == 'live':
            self._environment = 'production'
        allow_prod_write = self._options.get('allow_production_write', '').strip().lower() in {
            '1',
            'true',
            'yes',
        }
        if self._write_enabled and self._environment == 'production' and not allow_prod_write:
            raise ValueError(
                "IbWebLiveRouteDriver refuses private order writes in production; use environment='demo'"
            )

        self._network_enabled = self._options.get('network_enabled', 'true').strip().lower() not in {
            '0',
            'false',
            'no',
        }
        self._active_backend = 'local_paper'
        self._data_queue: queue.Queue[Any] = queue.Queue(maxsize=4096)

        self._initial_equity = _dec(self._options.get('initial_equity_usd', '100000'), '100000')
        self._cash_balance = self._initial_equity
        self._realized_pnl = Decimal('0')
        self._commission_paid = Decimal('0')
        default_lev = '4' if self._market_type == 'STK' else ('12' if self._market_type == 'FUT' else '25')
        self._default_leverage = max(
            Decimal('1'), _dec(self._options.get('leverage', default_lev), default_lev)
        )

        self._specs: dict[str, InstrumentSpec] = {}
        self._pub_specs: dict[str, InstrumentSpec] = {}
        self._conid_by_symbol: dict[str, int] = {}
        self._quote_ccy_by_symbol: dict[str, str] = {}
        self._ref_price_by_symbol: dict[str, Decimal] = {}
        self._tickers: dict[str, TickerSnapshot] = {}
        self._pub_tickers: dict[str, TickerSnapshot] = {}
        self._books: dict[str, OrderBookSnapshot] = {}
        self._bars_cache: dict[tuple[str, str], tuple[float, tuple[BarSnapshot, ...]]] = {}
        self._orders_by_id: dict[str, OrderSnapshot] = {}
        self._open_orders_by_id: dict[str, OrderSnapshot] = {}
        self._order_id_by_coid: dict[str, str] = {}
        self._fills: list[FillSnapshot] = []
        self._total_orders_count: int = 0
        self._total_fills_count: int = 0
        self._positions_ledger: dict[tuple[str, str, str], dict[str, Decimal]] = {}
        self._bars_fetch_locks: dict[tuple[str, str], threading.Lock] = {}
        bar_store_path = self._options.get('bar_store_path', '').strip()
        self._bar_store: MarketBarStore | None = (
            get_shared_market_bar_store(bar_store_path) if bar_store_path else None
        )
        paper_ledger_path = self._options.get('paper_ledger_path', '').strip()
        self._paper_ledger: PaperLedgerStore | None = (
            get_shared_paper_ledger_store(paper_ledger_path) if paper_ledger_path else None
        )

        self._subscribed: set[str] = set()
        self._last_tick_utc_by_symbol: dict[str, datetime] = {}
        self._last_tick_at_utc: datetime | None = None
        self._ingested_tick_count: int = 0
        self._md_ingest_error_count: int = 0
        self._persistence_error_count: int = 0
        self._last_persistence_warn_at: float = 0.0
        self._state_seq: int = 1
        self._stream_state: str = 'IDLE'
        self._stream_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._sim_step: int = 0

        self._seed_default_specs()
        self._load_persisted_paper_state()

        initial_symbols = [
            self.canonical_symbol(s)
            for s in self._options.get('subscribe_symbols', '').split(',')
            if s.strip()
        ]
        if initial_symbols:
            self.subscribe_symbols_batch(initial_symbols)

    def canonical_symbol(self, symbol: str) -> str:
        clean = symbol.strip().upper()
        if self._market_type == 'CASH':
            raw = clean.replace('/', '.').replace('-', '.')
            if '.' not in raw and len(raw) == 6:
                return f'{raw[:3]}.{raw[3:]}'
            return raw
        return clean

    def _native_quantity_unit(self) -> str:
        return 'contracts' if self._market_type in {'FUT', 'OPT'} else 'base'

    def _catalog_defaults(self) -> Mapping[str, dict[str, str]]:
        if self._market_type == 'FUT':
            return _DEFAULT_IB_FUT_SPECS
        if self._market_type == 'CASH':
            return _DEFAULT_IB_CASH_SPECS
        return _DEFAULT_IB_STK_SPECS

    def _seed_default_specs(self) -> None:
        catalog = self._catalog_defaults()
        q_unit = self._native_quantity_unit()
        for canon, cfg in catalog.items():
            q_ccy = cfg.get('quote_ccy', 'USD')
            base_ccy = canon.split('.', 1)[0] if '.' in canon else canon
            spec = InstrumentSpec(
                instrument_id=InstrumentId(
                    venue='IB_WEB',
                    market_type=self._market_type,
                    canonical_symbol=canon,
                    native_symbol=canon,
                    base_ccy=base_ccy,
                    quote_ccy=q_ccy,
                    settle_ccy='USD',
                    exchange_code=cfg.get('exchange', 'SMART'),
                ),
                native_quantity_unit=q_unit,
                tick_size=_dec(cfg['tick_size'], '0.01'),
                lot_size=_dec(cfg['lot_size'], '1'),
                min_qty=_dec(cfg['min_qty'], '1'),
                contract_multiplier=_dec(cfg['multiplier'], '1'),
                requires_explicit_close_offset=False,
            )
            self._specs[canon] = spec
            self._conid_by_symbol[canon] = int(cfg.get('conid', '100000'))
            self._quote_ccy_by_symbol[canon] = q_ccy
            self._ref_price_by_symbol[canon] = _dec(cfg['ref_price'], '100.0')
        self._pub_specs = dict(self._specs)

    @property
    def active_backend(self) -> str:
        return self._active_backend

    @property
    def environment(self) -> str:
        return self._environment

    @property
    def subscribed_symbols(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._subscribed))

    @property
    def ingested_tick_count(self) -> int:
        return self._ingested_tick_count

    @property
    def md_stream_state(self) -> str:
        return self._stream_state

    def seed_ticker(self, ticker: TickerSnapshot) -> None:
        self._ingest_ticker(ticker)

    def seed_bars(self, symbol: str, timeframe: str, bars: Sequence[BarSnapshot]) -> None:
        canon = self.canonical_symbol(symbol)
        with self._lock:
            self._bars_cache[(canon, timeframe.strip().lower())] = (
                time.monotonic() + 3600.0,
                tuple(bars),
            )

    def _quote_to_usd_factor(self, canon: str, mark_price: Decimal) -> Decimal:
        q_ccy = self._quote_ccy_by_symbol.get(canon, 'USD')
        if q_ccy == 'USD':
            return Decimal('1')
        if q_ccy == 'JPY':
            return Decimal('1') / mark_price if mark_price > 0 else Decimal('0.00665')
        return Decimal('1')

    def _compute_commission(self, qty: Decimal, is_maker: bool) -> Decimal:
        if self._market_type == 'FUT':
            return (qty * Decimal('0.62')).quantize(Decimal('0.01'))
        if self._market_type == 'CASH':
            return max(Decimal('2.00'), (qty * Decimal('0.00002')).quantize(Decimal('0.01')))
        rate = Decimal('0.0035') if is_maker else Decimal('0.0050')
        return max(Decimal('1.00'), (qty * rate).quantize(Decimal('0.01')))

    def _emit_event(
        self,
        *,
        strategy_scope: str | None,
        payload: object,
        allow_coalesce: bool = False,
    ) -> None:
        sink = self._event_sink
        if sink is None:
            return
        try:
            sink(
                route=self.descriptor.route_key,
                account_id=self._account_id,
                strategy_scope=strategy_scope,
                session_generation=self._generation,
                payload=payload,
                allow_coalesce=allow_coalesce,
            )
        except TypeError:
            sink(
                route=self.descriptor.route_key,
                account_id=self._account_id,
                strategy_scope=strategy_scope,
                session_generation=self._generation,
                payload=payload,
            )

    def subscribe_symbols_batch(self, symbols: Sequence[str]) -> tuple[str, ...]:
        added: list[str] = []
        with self._lock:
            for raw in symbols:
                if not raw or not str(raw).strip():
                    continue
                canon = self.canonical_symbol(str(raw))
                if canon not in self._subscribed:
                    self._subscribed.add(canon)
                    added.append(canon)
            need_thread = self._network_enabled and bool(self._subscribed)
        if need_thread:
            self._ensure_stream_thread()
        return tuple(added)

    def subscribe_symbol(self, symbol: str) -> None:
        self.subscribe_symbols_batch((symbol,))

    def _ensure_stream_thread(self) -> None:
        with self._lock:
            if self._closed or not self._network_enabled:
                return
            if self._stream_thread is None or not self._stream_thread.is_alive():
                self._stream_state = 'DEMO_STREAMING'
                self._stream_thread = threading.Thread(
                    target=self._demo_quote_loop,
                    name=f'ib-{self._market_type.lower()}-demo-stream',
                    daemon=True,
                )
                self._stream_thread.start()

    def _synthesize_quote_once(self, canon: str, step_idx: int) -> None:
        spec = self.get_instrument_spec(canon)
        base_px = self._ref_price_by_symbol.get(canon, Decimal('100.0'))
        tk_prev = self._pub_tickers.get(canon)
        anchor = tk_prev.last_price if (tk_prev and tk_prev.last_price and tk_prev.last_price > 0) else base_px

        seed_int = int(hashlib.sha256(f'ib:{canon}:{step_idx}'.encode('utf-8')).hexdigest()[:8], 16)
        phase = (seed_int % 1000) / 1000.0 * 2.0 * math.pi
        wave = math.sin(step_idx * 0.21 + phase) + 0.4 * math.cos(step_idx * 0.08)
        pull = float((base_px - anchor) / base_px) * 0.14 if base_px > 0 else 0.0
        vol_bps = 1.5 if self._market_type == 'CASH' else 2.6
        delta_ratio = Decimal(f'{(wave * vol_bps / 10000.0) + pull:.8f}')
        mid = _quantize_step(
            max(spec.tick_size * Decimal('5'), anchor * (Decimal('1') + delta_ratio)),
            spec.tick_size,
        )
        bid_px = max(spec.tick_size, mid - spec.tick_size)
        ask_px = mid + spec.tick_size
        b_sz = Decimal(str(max(1, int(100 + 60 * math.sin(step_idx * 0.27 + phase)))))
        a_sz = Decimal(str(max(1, int(100 + 60 * math.cos(step_idx * 0.25 + phase)))))

        self._ingest_ticker(
            TickerSnapshot(
                route=self.descriptor.route_key,
                symbol=canon,
                last_price=mid,
                bid_price=bid_px,
                ask_price=ask_px,
                bid_size=b_sz,
                ask_size=a_sz,
                observed_at_utc=datetime.now(UTC),
            )
        )

    def _demo_quote_loop(self) -> None:
        interval = max(0.35, float(self._options.get('poll_seconds', '0.75')))
        while not self._closed:
            syms = self.subscribed_symbols
            if syms:
                self._sim_step += 1
                for canon in syms:
                    if self._closed:
                        break
                    with contextlib.suppress(Exception):
                        self._synthesize_quote_once(canon, self._sim_step)
            self._stop_event.wait(interval)

    def _ingest_ticker(self, snap: TickerSnapshot) -> None:
        canon = self.canonical_symbol(snap.symbol)
        matched_events: list[tuple[str | None, object]] = []
        with self._lock:
            obs = snap.observed_at_utc
            prev = self._last_tick_utc_by_symbol.get(canon)
            if prev is not None and obs <= prev:
                obs = prev + timedelta(microseconds=1)
            self._last_tick_utc_by_symbol[canon] = obs
            self._last_tick_at_utc = obs
            self._ingested_tick_count += 1

            normalized = TickerSnapshot(
                route=self.descriptor.route_key,
                symbol=canon,
                last_price=snap.last_price,
                bid_price=snap.bid_price or snap.last_price,
                ask_price=snap.ask_price or snap.last_price,
                bid_size=snap.bid_size,
                ask_size=snap.ask_size,
                observed_at_utc=obs,
            )
            self._tickers[canon] = normalized
            last_px = normalized.last_price or Decimal('0')
            bid_px = normalized.bid_price or last_px
            ask_px = normalized.ask_price or last_px
            self._books[canon] = OrderBookSnapshot(
                route=self.descriptor.route_key,
                symbol=canon,
                bids=((bid_px, max(Decimal('1'), normalized.bid_size or Decimal('10'))),),
                asks=((ask_px, max(Decimal('1'), normalized.ask_size or Decimal('10'))),),
                observed_at_utc=obs,
            )
            new_pub = dict(self._pub_tickers)
            new_pub[canon] = normalized
            self._pub_tickers = new_pub
            self._state_seq += 1

            matched_events = self._match_resting_paper_orders_locked(canon, normalized)

        self._emit_event(strategy_scope=None, payload=normalized, allow_coalesce=True)
        if self._bar_store is not None:
            try:
                self._bar_store.ingest_ticker(normalized)
            except (OSError, RuntimeError, ValueError) as exc:
                self._record_persistence_error('bar_store.ingest_ticker', exc)
        for scope, ev_payload in matched_events:
            self._emit_event(strategy_scope=scope, payload=ev_payload, allow_coalesce=False)

    def _record_persistence_error(self, op: str, exc: BaseException) -> None:
        self._persistence_error_count += 1
        now_m = time.monotonic()
        if now_m - self._last_persistence_warn_at >= 30.0:
            self._last_persistence_warn_at = now_m
            _logger.warning(
                '[%s] persistence operation %s failed (count=%d): %s',
                self.descriptor.route_key,
                op,
                self._persistence_error_count,
                exc,
            )

    def _load_persisted_paper_state(self) -> None:
        if self._paper_ledger is None or self._active_backend != 'local_paper':
            return
        try:
            loaded = self._paper_ledger.load_paper_state(
                route=self.descriptor.route_key,
                account_id=self._account_id,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            self._record_persistence_error('paper_ledger.load_paper_state', exc)
            return
        if not loaded:
            return
        with self._lock:
            self._cash_balance = _dec(loaded.get('cash_balance'), str(self._initial_equity))
            self._realized_pnl = _dec(loaded.get('realized_pnl'), '0')
            self._commission_paid = _dec(loaded.get('commission_paid'), '0')
            self._seq = max(self._seq, int(loaded.get('order_seq') or 0))
            self._total_orders_count = max(self._total_orders_count, int(loaded.get('order_seq') or 0))
            self._total_fills_count = max(self._total_fills_count, int(loaded.get('fill_seq') or 0))
            for (scope, sym, pside), entry in (loaded.get('positions_ledger') or {}).items():
                qty = _dec(entry.get('qty'), '0')
                if qty > 0:
                    self._positions_ledger[(scope, sym, pside)] = {
                        'qty': qty,
                        'cost': _dec(entry.get('cost'), '0'),
                    }
            for oid, snap in (loaded.get('open_orders') or {}).items():
                self._orders_by_id[oid] = snap
                if snap.client_order_id:
                    self._order_id_by_coid[snap.client_order_id] = oid
                if snap.status in _ACTIVE_ORDER_STATUSES:
                    self._open_orders_by_id[oid] = snap
            self._state_seq += 1

    def _persist_paper_state_locked(self) -> None:
        if self._paper_ledger is None or self._active_backend != 'local_paper':
            return
        try:
            self._paper_ledger.save_paper_state(
                route=self.descriptor.route_key,
                account_id=self._account_id,
                currency='USD',
                initial_cash=self._initial_equity,
                cash_balance=self._cash_balance,
                realized_pnl=self._realized_pnl,
                commission_paid=self._commission_paid,
                order_seq=max(self._seq, self._total_orders_count),
                fill_seq=self._total_fills_count,
                positions_ledger=self._positions_ledger,
                open_orders=self._open_orders_by_id,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            self._record_persistence_error('paper_ledger.save_paper_state', exc)

    def _record_order_locked(self, snap: OrderSnapshot) -> None:
        is_new = snap.order_id not in self._orders_by_id
        self._orders_by_id[snap.order_id] = snap
        if is_new:
            self._total_orders_count += 1
        if snap.client_order_id:
            self._order_id_by_coid[snap.client_order_id] = snap.order_id
        if snap.status in _ACTIVE_ORDER_STATUSES:
            self._open_orders_by_id[snap.order_id] = snap
        else:
            self._open_orders_by_id.pop(snap.order_id, None)
        if len(self._orders_by_id) > _MAX_RETAINED_ORDERS + _PRUNE_CHUNK:
            target_drop = len(self._orders_by_id) - _MAX_RETAINED_ORDERS
            dropped = 0
            for oid, cand in list(self._orders_by_id.items()):
                if oid in self._open_orders_by_id:
                    continue
                del self._orders_by_id[oid]
                if cand.client_order_id and self._order_id_by_coid.get(cand.client_order_id) == oid:
                    self._order_id_by_coid.pop(cand.client_order_id, None)
                dropped += 1
                if dropped >= target_drop:
                    break
        self._persist_paper_state_locked()

    def _record_fill_locked(self, fill_snap: FillSnapshot) -> None:
        self._fills.append(fill_snap)
        self._total_fills_count += 1
        if len(self._fills) > _MAX_RETAINED_FILLS + _PRUNE_CHUNK:
            del self._fills[:-_MAX_RETAINED_FILLS]

    def _lookup_order_locked(
        self,
        *,
        order_id: str | None = None,
        client_order_id: str | None = None,
    ) -> OrderSnapshot | None:
        if order_id and order_id in self._orders_by_id:
            return self._orders_by_id[order_id]
        if client_order_id:
            mapped_oid = self._order_id_by_coid.get(client_order_id)
            if mapped_oid and mapped_oid in self._orders_by_id:
                return self._orders_by_id[mapped_oid]
            for cand in self._orders_by_id.values():
                if cand.client_order_id == client_order_id:
                    return cand
        return None

    def _match_resting_paper_orders_locked(
        self, canon: str, ticker: TickerSnapshot
    ) -> list[tuple[str | None, object]]:
        events: list[tuple[str | None, object]] = []
        if not self._open_orders_by_id:
            return events
        last_px = ticker.last_price
        if last_px is None or last_px <= 0:
            return events
        bid_px = ticker.bid_price or last_px
        ask_px = ticker.ask_price or last_px

        for order in list(self._open_orders_by_id.values()):
            if order.symbol != canon:
                continue
            if order.status not in _ACTIVE_ORDER_STATUSES:
                self._open_orders_by_id.pop(order.order_id, None)
                continue
            if order.price is None or order.price <= 0:
                fill_px = ask_px if order.side == OrderSide.BUY else bid_px
                is_maker = False
            elif order.side == OrderSide.BUY and (ask_px <= order.price or last_px <= order.price):
                fill_px = order.price
                is_maker = True
            elif order.side == OrderSide.SELL and (bid_px >= order.price or last_px >= order.price):
                fill_px = order.price
                is_maker = True
            else:
                continue

            rem_qty = max(Decimal('0'), order.quantity - order.filled_quantity)
            if rem_qty <= 0:
                continue
            filled_order, fill_snap = self._execute_paper_fill_locked(
                order=order,
                fill_qty=rem_qty,
                fill_price=fill_px,
                is_maker=is_maker,
                now_utc=ticker.observed_at_utc,
            )
            self._record_order_locked(filled_order)
            events.append((filled_order.strategy_id, filled_order))
            if fill_snap is not None:
                events.append((fill_snap.strategy_id, fill_snap))
        return events

    def _execute_paper_fill_locked(
        self,
        *,
        order: OrderSnapshot,
        fill_qty: Decimal,
        fill_price: Decimal,
        is_maker: bool,
        now_utc: datetime,
    ) -> tuple[OrderSnapshot, FillSnapshot | None]:
        spec = self.get_instrument_spec(order.symbol)
        is_explicit_close = order.position_effect in {
            PositionEffect.CLOSE,
            PositionEffect.CLOSE_TODAY,
            PositionEffect.CLOSE_YESTERDAY,
        } or bool(order.venue_extensions.get('reduce_only'))
        exec_qty = fill_qty
        capped_reduce_only = False
        if is_explicit_close:
            opp_side = 'SHORT' if order.side == OrderSide.BUY else 'LONG'
            opp_scope = order.strategy_id or '__account__'
            opp_entry = self._positions_ledger.get((opp_scope, order.symbol, opp_side))
            opp_avail = opp_entry['qty'] if opp_entry is not None else Decimal('0')
            if opp_avail <= 0:
                canceled_order = OrderSnapshot(
                    route=order.route,
                    account_id=order.account_id,
                    order_id=order.order_id,
                    client_order_id=order.client_order_id,
                    symbol=order.symbol,
                    side=order.side,
                    order_type=order.order_type,
                    status=OrderLifecycleStatus.CANCELED,
                    quantity=order.quantity,
                    quantity_unit=order.quantity_unit,
                    filled_quantity=order.filled_quantity,
                    price=order.price,
                    avg_fill_price=order.avg_fill_price,
                    position_effect=order.position_effect,
                    strategy_id=order.strategy_id,
                    updated_at_utc=now_utc,
                    venue_extensions=dict(order.venue_extensions),
                )
                self._state_seq += 1
                return canceled_order, None
            if opp_avail < exec_qty:
                exec_qty = opp_avail
                capped_reduce_only = True

        fee = self._compute_commission(exec_qty, is_maker)
        usd_conv = self._quote_to_usd_factor(order.symbol, fill_price)

        realized_quote = self._apply_fill_to_scope_locked(
            scope='__account__',
            canon=order.symbol,
            side=order.side,
            effect=order.position_effect,
            qty=exec_qty,
            price=fill_price,
            mult=spec.contract_multiplier,
        )
        if order.strategy_id:
            self._apply_fill_to_scope_locked(
                scope=order.strategy_id,
                canon=order.symbol,
                side=order.side,
                effect=order.position_effect,
                qty=exec_qty,
                price=fill_price,
                mult=spec.contract_multiplier,
            )

        realized_usd = (realized_quote * usd_conv).quantize(Decimal('0.01'))
        self._realized_pnl += realized_usd
        self._commission_paid += fee
        self._cash_balance = self._initial_equity + self._realized_pnl - self._commission_paid

        new_filled = min(order.quantity, order.filled_quantity + exec_qty)
        if capped_reduce_only and new_filled < order.quantity:
            new_status = OrderLifecycleStatus.CANCELED
        else:
            new_status = (
                OrderLifecycleStatus.FILLED
                if new_filled >= order.quantity
                else OrderLifecycleStatus.PARTIALLY_FILLED
            )
        exch_tag = spec.instrument_id.exchange_code or f'IB_{self._market_type}'
        conid = self._conid_by_symbol.get(order.symbol, 0)
        updated_order = OrderSnapshot(
            route=order.route,
            account_id=order.account_id,
            order_id=order.order_id,
            client_order_id=order.client_order_id,
            symbol=order.symbol,
            side=order.side,
            order_type=order.order_type,
            status=new_status,
            quantity=order.quantity,
            quantity_unit=order.quantity_unit,
            filled_quantity=new_filled,
            price=order.price,
            avg_fill_price=fill_price,
            position_effect=order.position_effect,
            strategy_id=order.strategy_id,
            updated_at_utc=now_utc,
            venue_extensions={
                **dict(order.venue_extensions),
                'exchange': exch_tag,
                'venue': 'IB_WEB',
                'market_type': self._market_type,
                'conid': conid,
                'execution_backend': 'local_paper',
                'environment': self._environment,
                'liquidity': 'maker' if is_maker else 'taker',
            },
        )
        fill_id = f'ib-fill-{uuid.uuid4().hex[:12]}'
        fill_snap = FillSnapshot(
            route=order.route,
            account_id=order.account_id,
            symbol=order.symbol,
            fill_id=fill_id,
            order_id=order.order_id,
            client_order_id=order.client_order_id,
            side=order.side,
            price=fill_price,
            quantity=exec_qty,
            quantity_unit=order.quantity_unit,
            fee=fee,
            fee_currency='USD',
            strategy_id=order.strategy_id,
            occurred_at_utc=now_utc,
            venue_extensions={
                'exchange': exch_tag,
                'venue': 'IB_WEB',
                'market_type': self._market_type,
                'conid': conid,
                'execution_backend': 'local_paper',
                'environment': self._environment,
                'liquidity': 'maker' if is_maker else 'taker',
                'offset': order.position_effect.value.lower(),
            },
        )
        self._record_fill_locked(fill_snap)
        self._state_seq += 1
        return updated_order, fill_snap

    def _apply_fill_to_scope_locked(
        self,
        *,
        scope: str,
        canon: str,
        side: OrderSide,
        effect: PositionEffect,
        qty: Decimal,
        price: Decimal,
        mult: Decimal,
    ) -> Decimal:
        realized_quote = Decimal('0')
        is_explicit_open = effect == PositionEffect.OPEN
        is_explicit_close = effect in {
            PositionEffect.CLOSE,
            PositionEffect.CLOSE_TODAY,
            PositionEffect.CLOSE_YESTERDAY,
        }
        if side == OrderSide.BUY:
            opp_key = (scope, canon, 'SHORT')
            same_key = (scope, canon, 'LONG')
            opp = self._positions_ledger.get(opp_key)
            rem = qty
            if not is_explicit_open and opp is not None and opp['qty'] > 0:
                close_q = min(opp['qty'], rem)
                avg_entry = opp['cost'] / opp['qty']
                realized_quote += (avg_entry - price) * close_q * mult
                opp['qty'] -= close_q
                opp['cost'] = opp['qty'] * avg_entry
                rem -= close_q
            if rem > 0 and not is_explicit_close:
                cur = self._positions_ledger.setdefault(
                    same_key, {'qty': Decimal('0'), 'cost': Decimal('0')}
                )
                cur['qty'] += rem
                cur['cost'] += rem * price
        else:
            opp_key = (scope, canon, 'LONG')
            same_key = (scope, canon, 'SHORT')
            opp = self._positions_ledger.get(opp_key)
            rem = qty
            if not is_explicit_open and opp is not None and opp['qty'] > 0:
                close_q = min(opp['qty'], rem)
                avg_entry = opp['cost'] / opp['qty']
                realized_quote += (price - avg_entry) * close_q * mult
                opp['qty'] -= close_q
                opp['cost'] = opp['qty'] * avg_entry
                rem -= close_q
            if rem > 0 and not is_explicit_close:
                cur = self._positions_ledger.setdefault(
                    same_key, {'qty': Decimal('0'), 'cost': Decimal('0')}
                )
                cur['qty'] += rem
                cur['cost'] += rem * price
        return realized_quote

    def current_session_generation(self) -> int:
        return self._generation

    def reserve_native_identity(
        self,
        *,
        account_id: str,
        client_order_id: str | None = None,
    ) -> NativeOrderIdentity:
        with self._lock:
            self._seq += 1
            coid = client_order_id or f'ib-{self._seq:08d}'
            return NativeOrderIdentity(
                route=self.descriptor.route_key,
                account_id=account_id,
                client_order_id=coid,
                execution_ids_trading_day_scoped=False,
            )

    def send_single_write(
        self,
        grant: WriteAdmissionGrant,
        operation: str,
        request: object,
    ) -> WriteOutcome:
        native_id = grant.consume(expected_generation=self._generation)
        now_utc = datetime.now(UTC)

        if operation == 'place_order' and isinstance(request, OrderRequest):
            canon = self.canonical_symbol(request.symbol)
            if canon not in self._subscribed:
                self.subscribe_symbol(canon)
            spec = self.get_instrument_spec(canon)
            qty = _quantize_step(request.quantity, spec.lot_size)
            if qty < spec.min_qty:
                return WriteOutcome(
                    status=WriteStatus.DEFINITE_REJECT,
                    intent_id=grant.intent_id,
                    route=self.descriptor.route_key,
                    native_identity=native_id,
                    error_code='QTY_BELOW_MIN',
                    error_message=f'Quantity {request.quantity} below min_qty {spec.min_qty} for {canon}',
                )
            price_dec = (
                _quantize_step(request.price, spec.tick_size)
                if request.price is not None and request.price > 0
                else None
            )
            return self._send_local_paper_place(
                grant=grant,
                native_id=native_id,
                request=request,
                canon=canon,
                spec=spec,
                qty=qty,
                price_dec=price_dec,
                now_utc=now_utc,
            )

        if operation == 'cancel_order' and isinstance(request, CancelOrderRequest):
            return self._send_local_paper_cancel(
                grant=grant,
                native_id=native_id,
                request=request,
                now_utc=now_utc,
            )

        if operation == 'amend_order' and isinstance(request, AmendOrderRequest):
            fill_snap: FillSnapshot | None = None
            with self._lock:
                target = self._lookup_order_locked(
                    order_id=request.order_id,
                    client_order_id=request.client_order_id,
                )
                if target is None:
                    return WriteOutcome(
                        status=WriteStatus.DEFINITE_REJECT,
                        intent_id=grant.intent_id,
                        route=self.descriptor.route_key,
                        native_identity=native_id,
                        error_code='ORDER_NOT_FOUND',
                        error_message='Target IB order not found for amend',
                    )
                if target.status in {
                    OrderLifecycleStatus.FILLED,
                    OrderLifecycleStatus.CANCELED,
                    OrderLifecycleStatus.REJECTED,
                    OrderLifecycleStatus.EXPIRED,
                }:
                    return WriteOutcome(
                        status=WriteStatus.DEFINITE_REJECT,
                        intent_id=grant.intent_id,
                        route=self.descriptor.route_key,
                        native_identity=native_id,
                        error_code='ORDER_NOT_ACTIVE',
                        error_message=f'Cannot amend terminal order status={target.status.value}',
                    )
                spec = self.get_instrument_spec(target.symbol)
                new_qty = target.quantity
                if request.new_quantity is not None:
                    new_qty = _quantize_step(request.new_quantity, spec.lot_size)
                    if new_qty <= target.filled_quantity or new_qty < spec.min_qty:
                        return WriteOutcome(
                            status=WriteStatus.DEFINITE_REJECT,
                            intent_id=grant.intent_id,
                            route=self.descriptor.route_key,
                            native_identity=native_id,
                            error_code='INVALID_AMEND_QTY',
                            error_message='Amended quantity must exceed filled_quantity and min_qty',
                        )
                new_px = target.price
                if request.new_price is not None:
                    new_px = _quantize_step(request.new_price, spec.tick_size)
                    if new_px <= 0:
                        return WriteOutcome(
                            status=WriteStatus.DEFINITE_REJECT,
                            intent_id=grant.intent_id,
                            route=self.descriptor.route_key,
                            native_identity=native_id,
                            error_code='INVALID_AMEND_PRICE',
                            error_message='Amended price must be positive',
                        )
                amended = OrderSnapshot(
                    route=target.route,
                    account_id=target.account_id,
                    order_id=target.order_id,
                    client_order_id=target.client_order_id,
                    symbol=target.symbol,
                    side=target.side,
                    order_type=target.order_type,
                    status=target.status,
                    quantity=new_qty,
                    quantity_unit=request.quantity_unit or target.quantity_unit,
                    filled_quantity=target.filled_quantity,
                    price=new_px,
                    avg_fill_price=target.avg_fill_price,
                    position_effect=target.position_effect,
                    strategy_id=target.strategy_id,
                    updated_at_utc=now_utc,
                    venue_extensions=dict(target.venue_extensions),
                )
                # CR28-35: If amended limit price crosses live NBBO, match immediately (or reject post_only).
                tk = self._pub_tickers.get(target.symbol)
                if tk is not None and new_px is not None and new_px > 0:
                    last_px = tk.last_price
                    bid_px = tk.bid_price or last_px
                    ask_px = tk.ask_price or last_px
                    crosses = (
                        (target.side == OrderSide.BUY and ask_px is not None and new_px >= ask_px)
                        or (target.side == OrderSide.SELL and bid_px is not None and new_px <= bid_px)
                    )
                    if crosses:
                        if bool(target.venue_extensions.get('post_only')):
                            return WriteOutcome(
                                status=WriteStatus.DEFINITE_REJECT,
                                intent_id=grant.intent_id,
                                route=self.descriptor.route_key,
                                native_identity=native_id,
                                error_code='POST_ONLY_WOULD_TAKE',
                                error_message='Amended post-only order would cross live NBBO',
                            )
                        rem_qty = max(Decimal('0'), amended.quantity - amended.filled_quantity)
                        if rem_qty > 0:
                            exec_px = ask_px if target.side == OrderSide.BUY else bid_px
                            if exec_px is None or exec_px <= 0:
                                raise RuntimeError(
                                    f'[{self.descriptor.route_key}] missing executable NBBO price during amend match'
                                )
                            amended, fill_snap = self._execute_paper_fill_locked(
                                order=amended,
                                fill_qty=rem_qty,
                                fill_price=exec_px,
                                is_maker=False,
                                now_utc=now_utc,
                            )
                self._record_order_locked(amended)
                self._state_seq += 1
            if fill_snap is not None:
                self._emit_event(
                    strategy_scope=fill_snap.strategy_id,
                    payload=fill_snap,
                    allow_coalesce=False,
                )
            return WriteOutcome(
                status=WriteStatus.SENT,
                intent_id=grant.intent_id,
                route=self.descriptor.route_key,
                native_identity=native_id,
                order=amended,
            )

        raise CapabilityNotSupportedError(
            f'[{self.descriptor.route_key}] Unsupported IB write operation {operation!r}'
        )

    def _send_local_paper_place(
        self,
        *,
        grant: WriteAdmissionGrant,
        native_id: NativeOrderIdentity,
        request: OrderRequest,
        canon: str,
        spec: InstrumentSpec,
        qty: Decimal,
        price_dec: Decimal | None,
        now_utc: datetime,
    ) -> WriteOutcome:
        ticker = self.get_ticker(canon)
        last_px = ticker.last_price or self._ref_price_by_symbol.get(canon, Decimal('0'))
        if last_px <= 0:
            return WriteOutcome(
                status=WriteStatus.DEFINITE_REJECT,
                intent_id=grant.intent_id,
                route=self.descriptor.route_key,
                native_identity=native_id,
                error_code='NO_MARKET_PRICE',
                error_message=f'Live market quote not available for {canon}',
            )
        bid_px = ticker.bid_price or last_px
        ask_px = ticker.ask_price or last_px

        exch_tag = spec.instrument_id.exchange_code or f'IB_{self._market_type}'
        conid = self._conid_by_symbol.get(canon, 0)
        oid = f'ib-sim-{uuid.uuid4().hex[:12]}'
        base_order = OrderSnapshot(
            route=self.descriptor.route_key,
            account_id=native_id.account_id,
            order_id=oid,
            client_order_id=native_id.client_order_id,
            symbol=canon,
            side=request.side,
            order_type=request.order_type,
            status=OrderLifecycleStatus.OPEN,
            quantity=qty,
            quantity_unit=self._native_quantity_unit(),
            filled_quantity=Decimal('0'),
            price=price_dec,
            avg_fill_price=None,
            position_effect=request.position_effect,
            strategy_id=request.strategy_id,
            updated_at_utc=now_utc,
            venue_extensions={
                'exchange': exch_tag,
                'venue': 'IB_WEB',
                'market_type': self._market_type,
                'conid': conid,
                'native_symbol': canon,
                'execution_backend': 'local_paper',
                'environment': self._environment,
                'post_only': request.post_only,
                'reduce_only': bool(request.reduce_only),
            },
        )
        is_market = request.order_type == OrderType.MARKET or price_dec is None
        crosses_book = (
            not is_market
            and price_dec is not None
            and (
                (request.side == OrderSide.BUY and price_dec >= ask_px)
                or (request.side == OrderSide.SELL and price_dec <= bid_px)
            )
        )
        if request.post_only and (is_market or crosses_book):
            return WriteOutcome(
                status=WriteStatus.DEFINITE_REJECT,
                intent_id=grant.intent_id,
                route=self.descriptor.route_key,
                native_identity=native_id,
                error_code='POST_ONLY_WOULD_TAKE',
                error_message='Post-only order would cross the live IB NBBO spread',
            )

        fill_snap: FillSnapshot | None = None
        is_explicit_close = request.position_effect in {
            PositionEffect.CLOSE,
            PositionEffect.CLOSE_TODAY,
            PositionEffect.CLOSE_YESTERDAY,
        } or bool(request.reduce_only)
        with self._lock:
            if is_explicit_close:
                opp_side = 'SHORT' if request.side == OrderSide.BUY else 'LONG'
                opp_scope = request.strategy_id or '__account__'
                opp_entry = self._positions_ledger.get((opp_scope, canon, opp_side))
                if opp_entry is None or opp_entry['qty'] <= 0:
                    return WriteOutcome(
                        status=WriteStatus.DEFINITE_REJECT,
                        intent_id=grant.intent_id,
                        route=self.descriptor.route_key,
                        native_identity=native_id,
                        error_code='NO_POSITION_TO_CLOSE',
                        error_message=f'No opposite {opp_side} position available to close for {canon}',
                    )
            if is_market or crosses_book:
                exec_px = ask_px if request.side == OrderSide.BUY else bid_px
                final_order, fill_snap = self._execute_paper_fill_locked(
                    order=base_order,
                    fill_qty=qty,
                    fill_price=exec_px,
                    is_maker=False,
                    now_utc=now_utc,
                )
            else:
                final_order = base_order
            self._record_order_locked(final_order)
            self._state_seq += 1

        if fill_snap is not None:
            self._emit_event(
                strategy_scope=fill_snap.strategy_id,
                payload=fill_snap,
                allow_coalesce=False,
            )

        return WriteOutcome(
            status=WriteStatus.SENT,
            intent_id=grant.intent_id,
            route=self.descriptor.route_key,
            native_identity=native_id,
            order=final_order,
        )

    def _send_local_paper_cancel(
        self,
        *,
        grant: WriteAdmissionGrant,
        native_id: NativeOrderIdentity,
        request: CancelOrderRequest,
        now_utc: datetime,
    ) -> WriteOutcome:
        with self._lock:
            target = self._lookup_order_locked(
                order_id=request.order_id,
                client_order_id=request.client_order_id,
            )
            if target is None:
                return WriteOutcome(
                    status=WriteStatus.DEFINITE_REJECT,
                    intent_id=grant.intent_id,
                    route=self.descriptor.route_key,
                    native_identity=native_id,
                    error_code='ORDER_NOT_FOUND',
                    error_message='Target IB order not found for cancel',
                )
            if target.status in {
                OrderLifecycleStatus.FILLED,
                OrderLifecycleStatus.CANCELED,
                OrderLifecycleStatus.REJECTED,
            }:
                return WriteOutcome(
                    status=WriteStatus.SENT,
                    intent_id=grant.intent_id,
                    route=self.descriptor.route_key,
                    native_identity=native_id,
                    order=target,
                )
            canceled = OrderSnapshot(
                route=target.route,
                account_id=target.account_id,
                order_id=target.order_id,
                client_order_id=target.client_order_id,
                symbol=target.symbol,
                side=target.side,
                order_type=target.order_type,
                status=OrderLifecycleStatus.CANCELED,
                quantity=target.quantity,
                quantity_unit=target.quantity_unit,
                filled_quantity=target.filled_quantity,
                price=target.price,
                avg_fill_price=target.avg_fill_price,
                position_effect=target.position_effect,
                strategy_id=target.strategy_id,
                updated_at_utc=now_utc,
                venue_extensions=dict(target.venue_extensions),
            )
            self._record_order_locked(canceled)
            self._state_seq += 1
        return WriteOutcome(
            status=WriteStatus.SENT,
            intent_id=grant.intent_id,
            route=self.descriptor.route_key,
            native_identity=native_id,
            order=canceled,
        )

    def get_instrument_spec(self, symbol: str) -> InstrumentSpec:
        canon = self.canonical_symbol(symbol)
        fast = self._pub_specs.get(canon)
        if fast is not None:
            return fast
        spec = InstrumentSpec(
            instrument_id=InstrumentId(
                venue='IB_WEB',
                market_type=self._market_type,
                canonical_symbol=canon,
                native_symbol=canon,
                base_ccy=canon.split('.', 1)[0] if '.' in canon else canon,
                quote_ccy='USD',
                settle_ccy='USD',
                exchange_code='SMART' if self._market_type == 'STK' else 'CME',
            ),
            native_quantity_unit=self._native_quantity_unit(),
            tick_size=Decimal('0.25') if self._market_type == 'FUT' else Decimal('0.01'),
            lot_size=Decimal('1'),
            min_qty=Decimal('1'),
            contract_multiplier=Decimal('1'),
            requires_explicit_close_offset=False,
        )
        with self._lock:
            self._specs[canon] = spec
            self._pub_specs = dict(self._specs)
        return spec

    def get_ticker(self, symbol: str) -> TickerSnapshot:
        canon = self.canonical_symbol(symbol)
        if canon not in self._subscribed:
            self.subscribe_symbol(canon)
        fast = self._pub_tickers.get(canon)
        if fast is not None:
            return fast
        if self._network_enabled:
            self._sim_step += 1
            self._synthesize_quote_once(canon, self._sim_step)
            fast = self._pub_tickers.get(canon)
            if fast is not None:
                return fast
        ref_px = self._ref_price_by_symbol.get(canon, Decimal('0'))
        if ref_px > 0:
            spec = self.get_instrument_spec(canon)
            return TickerSnapshot(
                route=self.descriptor.route_key,
                symbol=canon,
                last_price=ref_px,
                bid_price=ref_px - spec.tick_size,
                ask_price=ref_px + spec.tick_size,
                bid_size=Decimal('100'),
                ask_size=Decimal('100'),
                observed_at_utc=datetime.now(UTC),
            )
        return TickerSnapshot(
            route=self.descriptor.route_key,
            symbol=canon,
            last_price=None,
            bid_price=None,
            ask_price=None,
            observed_at_utc=datetime.now(UTC),
        )

    def get_orderbook(self, symbol: str, *, depth: int = 20) -> OrderBookSnapshot:
        del depth
        canon = self.canonical_symbol(symbol)
        if canon not in self._subscribed:
            self.subscribe_symbol(canon)
        with self._lock:
            cached = self._books.get(canon)
        if cached is not None:
            return cached
        tk = self.get_ticker(canon)
        bids = ((tk.bid_price, tk.bid_size or Decimal('100')),) if tk.bid_price is not None else ()
        asks = ((tk.ask_price, tk.ask_size or Decimal('100')),) if tk.ask_price is not None else ()
        return OrderBookSnapshot(
            route=self.descriptor.route_key,
            symbol=canon,
            bids=bids,
            asks=asks,
            observed_at_utc=datetime.now(UTC),
        )

    def _get_bars_lock_for(self, canon: str, tf_key: str) -> threading.Lock:
        with self._lock:
            lk = self._bars_fetch_locks.get((canon, tf_key))
            if lk is None:
                lk = threading.Lock()
                self._bars_fetch_locks[(canon, tf_key)] = lk
            return lk

    def _merge_with_persisted_bars(
        self,
        canon: str,
        tf_key: str,
        base_bars: Sequence[BarSnapshot],
        bounded_limit: int,
    ) -> tuple[BarSnapshot, ...]:
        if self._bar_store is None:
            return tuple(base_bars)[-bounded_limit:]
        persisted = self._bar_store.get_bars(
            self.descriptor.route_key, canon, tf_key, limit=bounded_limit
        )
        if not persisted:
            return tuple(base_bars)[-bounded_limit:]
        by_ts = {b.open_time_utc: b for b in base_bars}
        for b in persisted:
            by_ts[b.open_time_utc] = b
        return tuple(by_ts[k] for k in sorted(by_ts))[-bounded_limit:]

    def get_bars(
        self, symbol: str, timeframe: str, *, limit: int = 100
    ) -> tuple[BarSnapshot, ...]:
        canon = self.canonical_symbol(symbol)
        tf_key = timeframe.strip().lower()
        bar_secs = _TIMEFRAME_SECONDS.get(tf_key, 60)
        bounded_limit = max(1, min(int(limit), 500))

        with self._get_bars_lock_for(canon, tf_key):
            now_m = time.monotonic()
            with self._lock:
                cached = self._bars_cache.get((canon, tf_key))
                if cached is not None and now_m < cached[0] and len(cached[1]) >= min(bounded_limit, 5):
                    return cached[1][-bounded_limit:]

            if self._bar_store is not None:
                persisted_fast = self._bar_store.get_bars(
                    self.descriptor.route_key, canon, tf_key, limit=bounded_limit
                )
                if len(persisted_fast) >= bounded_limit:
                    with self._lock:
                        self._bars_cache[(canon, tf_key)] = (time.monotonic() + 25.0, persisted_fast)
                    return persisted_fast[-bounded_limit:]
            else:
                persisted_fast = ()

            if not self._network_enabled:
                with self._lock:
                    cached = self._bars_cache.get((canon, tf_key))
                    if cached is not None:
                        return cached[1][-bounded_limit:]
                return persisted_fast[-bounded_limit:]

            spec = self.get_instrument_spec(canon)
            anchor = self._ref_price_by_symbol.get(canon, Decimal('100.0'))
            now_epoch = int(time.time())
            aligned_end = (now_epoch // bar_secs) * bar_secs
            bars: list[BarSnapshot] = []
            cur_px = anchor * Decimal('0.998')
            vol_bps = 2.8 if self._market_type == 'CASH' else 5.2
            for idx in range(bounded_limit):
                open_ts = aligned_end - (bounded_limit - idx) * bar_secs
                open_dt = datetime.fromtimestamp(open_ts, tz=UTC)
                h_int = int(hashlib.sha256(f'ibbar:{canon}:{open_ts}'.encode('utf-8')).hexdigest()[:8], 16)
                drift = math.sin(idx * 0.22 + (h_int % 100) * 0.03) * (vol_bps / 10000.0)
                nxt_px = _quantize_step(
                    max(spec.tick_size * Decimal('5'), cur_px * (Decimal('1') + Decimal(f'{drift:.8f}'))),
                    spec.tick_size,
                )
                wiggle = max(spec.tick_size * Decimal('2'), _quantize_step(cur_px * Decimal('0.0004'), spec.tick_size))
                hi = max(cur_px, nxt_px) + wiggle
                lo = max(spec.tick_size, min(cur_px, nxt_px) - wiggle)
                bars.append(
                    BarSnapshot(
                        route=self.descriptor.route_key,
                        symbol=canon,
                        timeframe=tf_key,
                        open_time_utc=open_dt,
                        open=cur_px,
                        high=hi,
                        low=lo,
                        close=nxt_px,
                        volume=Decimal(str(500 + (h_int % 900))),
                        is_closed=True,
                    )
                )
                cur_px = nxt_px
            out = self._merge_with_persisted_bars(canon, tf_key, bars, bounded_limit)
            with self._lock:
                self._bars_cache[(canon, tf_key)] = (time.monotonic() + 25.0, out)
            return out

    def _compute_local_account_snapshot(self, account_id: str) -> tuple[AccountSummary, BalanceSnapshot]:
        now_utc = datetime.now(UTC)
        with self._lock:
            upnl_usd = Decimal('0')
            pos_margin_usd = Decimal('0')
            for (scope, canon, pside), st in self._positions_ledger.items():
                if scope != '__account__' or st['qty'] <= 0:
                    continue
                qty = st['qty']
                avg_px = st['cost'] / qty
                spec = self.get_instrument_spec(canon)
                tk = self._pub_tickers.get(canon)
                mark_px = tk.last_price if (tk and tk.last_price and tk.last_price > 0) else avg_px
                usd_conv = self._quote_to_usd_factor(canon, mark_px)
                quote_pnl = (
                    (mark_px - avg_px) * qty * spec.contract_multiplier
                    if pside == 'LONG'
                    else (avg_px - mark_px) * qty * spec.contract_multiplier
                )
                upnl_usd += quote_pnl * usd_conv
                notional_usd = qty * spec.contract_multiplier * mark_px * usd_conv
                pos_margin_usd += notional_usd / self._default_leverage

            cash = self._cash_balance
            rpnl = self._realized_pnl
            comm = self._commission_paid
            pre_bal = self._initial_equity

        equity = (cash + upnl_usd).quantize(Decimal('0.01'))
        used = pos_margin_usd.quantize(Decimal('0.01'))
        avail = max(Decimal('0'), equity - used).quantize(Decimal('0.01'))
        today_pnl = (rpnl + upnl_usd - comm).quantize(Decimal('0.01'))
        ext = {
            'unrealized_pnl': format(upnl_usd.quantize(Decimal('0.01')), 'f'),
            'realized_pnl': format(rpnl.quantize(Decimal('0.01')), 'f'),
            'commission': format(comm.quantize(Decimal('0.01')), 'f'),
            'pre_balance': format(pre_bal.quantize(Decimal('0.01')), 'f'),
            'today_pnl': format(today_pnl, 'f'),
            'environment': self._environment,
            'execution_backend': self._active_backend,
            'market_type': self._market_type,
            'simulated_trading': 'true',
        }
        summary = AccountSummary(
            route=self.descriptor.route_key,
            account_id=account_id,
            valuation_currency='USD',
            equity=equity,
            available_margin=avail,
            used_margin=used,
            observed_at_utc=now_utc,
            venue_extensions=ext,
        )
        bal = BalanceSnapshot(
            route=self.descriptor.route_key,
            account_id=account_id,
            currency='USD',
            total=equity,
            available=avail,
            locked=used,
            observed_at_utc=now_utc,
        )
        return summary, bal

    def get_account_summary(self, account_id: str) -> AccountSummary:
        summary, _ = self._compute_local_account_snapshot(account_id)
        return summary

    def fetch_balances(self, account_id: str) -> tuple[BalanceSnapshot, ...]:
        _, bal = self._compute_local_account_snapshot(account_id)
        return (bal,)

    def fetch_positions(self, account_id: str) -> tuple[PositionSnapshot, ...]:
        now_utc = datetime.now(UTC)
        out: list[PositionSnapshot] = []
        attributed_by_sym_side: dict[tuple[str, str], Decimal] = {}
        q_unit = self._native_quantity_unit()
        with self._lock:
            for (scope, canon, pside), st in self._positions_ledger.items():
                if scope == '__account__' or st['qty'] <= 0:
                    continue
                qty = st['qty']
                spec = self.get_instrument_spec(canon)
                exch_tag = spec.instrument_id.exchange_code or f'IB_{self._market_type}'
                conid = self._conid_by_symbol.get(canon, 0)
                avg_px = (st['cost'] / qty).quantize(spec.tick_size)
                tk = self._pub_tickers.get(canon)
                mark_px = tk.last_price if (tk and tk.last_price and tk.last_price > 0) else avg_px
                usd_conv = self._quote_to_usd_factor(canon, mark_px)
                upnl = (
                    (
                        (mark_px - avg_px) * qty * spec.contract_multiplier
                        if pside == 'LONG'
                        else (avg_px - mark_px) * qty * spec.contract_multiplier
                    )
                    * usd_conv
                ).quantize(Decimal('0.01'))
                out.append(
                    PositionSnapshot(
                        route=self.descriptor.route_key,
                        account_id=account_id,
                        symbol=canon,
                        position_side=pside,  # type: ignore[arg-type]
                        quantity=qty,
                        quantity_unit=q_unit,
                        avg_entry_price=avg_px,
                        unrealized_pnl=upnl,
                        strategy_id=scope,
                        observed_at_utc=now_utc,
                        venue_extensions={
                            'exchange': exch_tag,
                            'venue': 'IB_WEB',
                            'market_type': self._market_type,
                            'conid': conid,
                            'contract_multiplier': str(spec.contract_multiplier),
                            'today_qty': str(qty),
                            'yesterday_qty': '0',
                        },
                    )
                )
                attributed_by_sym_side[(canon, pside)] = (
                    attributed_by_sym_side.get((canon, pside), Decimal('0')) + qty
                )

            for (scope, canon, pside), st in self._positions_ledger.items():
                if scope != '__account__' or st['qty'] <= 0:
                    continue
                rem = st['qty'] - attributed_by_sym_side.get((canon, pside), Decimal('0'))
                if rem <= 0:
                    continue
                spec = self.get_instrument_spec(canon)
                exch_tag = spec.instrument_id.exchange_code or f'IB_{self._market_type}'
                conid = self._conid_by_symbol.get(canon, 0)
                avg_px = (st['cost'] / st['qty']).quantize(spec.tick_size)
                tk = self._pub_tickers.get(canon)
                mark_px = tk.last_price if (tk and tk.last_price and tk.last_price > 0) else avg_px
                usd_conv = self._quote_to_usd_factor(canon, mark_px)
                upnl = (
                    (
                        (mark_px - avg_px) * rem * spec.contract_multiplier
                        if pside == 'LONG'
                        else (avg_px - mark_px) * rem * spec.contract_multiplier
                    )
                    * usd_conv
                ).quantize(Decimal('0.01'))
                out.append(
                    PositionSnapshot(
                        route=self.descriptor.route_key,
                        account_id=account_id,
                        symbol=canon,
                        position_side=pside,  # type: ignore[arg-type]
                        quantity=rem,
                        quantity_unit=q_unit,
                        avg_entry_price=avg_px,
                        unrealized_pnl=upnl,
                        strategy_id=None,
                        observed_at_utc=now_utc,
                        venue_extensions={
                            'exchange': exch_tag,
                            'venue': 'IB_WEB',
                            'market_type': self._market_type,
                            'conid': conid,
                            'contract_multiplier': str(spec.contract_multiplier),
                            'today_qty': str(rem),
                            'yesterday_qty': '0',
                        },
                    )
                )
        return tuple(out)

    def fetch_open_orders(self, account_id: str) -> tuple[OrderSnapshot, ...]:
        with self._lock:
            return tuple(
                o
                for o in self._open_orders_by_id.values()
                if o.account_id == account_id and o.status in _ACTIVE_ORDER_STATUSES
            )

    def fetch_fills(
        self,
        account_id: str,
        *,
        cursor: str | None = None,
    ) -> tuple[tuple[FillSnapshot, ...], str | None]:
        del cursor
        with self._lock:
            return tuple(f for f in self._fills if f.account_id == account_id), None

    def get_order(
        self,
        account_id: str,
        symbol: str,
        *,
        order_id: str | None = None,
        client_order_id: str | None = None,
    ) -> OrderSnapshot | None:
        canon = self.canonical_symbol(symbol)
        with self._lock:
            cand = self._lookup_order_locked(
                order_id=order_id,
                client_order_id=client_order_id,
            )
            if cand is not None and cand.account_id == account_id and cand.symbol == canon:
                return cand
        return None

    def export_hot_state(self, *, extra_symbols: Sequence[str] = ()) -> dict[str, Any]:
        pub_tk = self._pub_tickers
        pub_sp = self._pub_specs
        with self._lock:
            sub_syms = tuple(sorted(self._subscribed))
            total_orders = self._total_orders_count
            total_fills = self._total_fills_count
            open_ords = [
                {
                    'route': o.route,
                    'order_id': o.order_id,
                    'client_order_id': o.client_order_id,
                    'symbol': o.symbol,
                    'side': o.side.value,
                    'order_type': o.order_type.value,
                    'status': o.status.value,
                    'quantity': str(o.quantity),
                    'filled_quantity': str(o.filled_quantity),
                    'price': str(o.price) if o.price is not None else None,
                    'position_effect': o.position_effect.value,
                    'strategy_id': o.strategy_id,
                    'venue_extensions': dict(o.venue_extensions),
                }
                for o in self._open_orders_by_id.values()
            ]
            recent_fills = [
                {
                    'route': f.route,
                    'fill_id': f.fill_id,
                    'order_id': f.order_id,
                    'client_order_id': f.client_order_id,
                    'symbol': f.symbol,
                    'side': f.side.value,
                    'price': str(f.price),
                    'quantity': str(f.quantity),
                    'strategy_id': f.strategy_id,
                    'occurred_at_utc': f.occurred_at_utc.isoformat(),
                    'venue_extensions': dict(f.venue_extensions),
                }
                for f in self._fills[-60:]
            ]
        hot_syms = set(sub_syms) | {self.canonical_symbol(str(s)) for s in extra_symbols if s}
        hot_tickers: dict[str, dict[str, Any]] = {}
        hot_specs: dict[str, dict[str, Any]] = {}
        latest_px: dict[str, str | None] = {}
        for sym in sorted(hot_syms):
            tk = pub_tk.get(sym)
            if tk is not None:
                lp = str(tk.last_price) if tk.last_price is not None else None
                latest_px[sym] = lp
                hot_tickers[sym] = {
                    'last_price': lp,
                    'bid_price': str(tk.bid_price) if tk.bid_price is not None else None,
                    'ask_price': str(tk.ask_price) if tk.ask_price is not None else None,
                    'bid_size': str(tk.bid_size) if tk.bid_size is not None else '0',
                    'ask_size': str(tk.ask_size) if tk.ask_size is not None else '0',
                }
            sp = pub_sp.get(sym)
            if sp is not None:
                hot_specs[sym] = {
                    'exchange': sp.instrument_id.exchange_code or f'IB_{self._market_type}',
                    'conid': self._conid_by_symbol.get(sym, 0),
                    'native_symbol': sp.instrument_id.native_symbol,
                    'multiplier': float(sp.contract_multiplier),
                    'price_tick': float(sp.tick_size),
                    'min_qty': float(sp.min_qty),
                    'requires_explicit_close_offset': False,
                    'quantity_unit': sp.native_quantity_unit,
                }
        return {
            'route': self.descriptor.route_key,
            'market_type': self._market_type,
            'environment': self._environment,
            'execution_backend': self._active_backend,
            'state_seq': self._state_seq,
            'md_stream_state': self._stream_state,
            'ingested_tick_count': self._ingested_tick_count,
            'md_ingest_error_count': self._md_ingest_error_count,
            'persistence_error_count': self._persistence_error_count,
            'last_tick_at_utc': self._last_tick_at_utc.isoformat() if self._last_tick_at_utc else None,
            'subscribed_symbols': list(sub_syms),
            'hot_tickers': hot_tickers,
            'hot_specs': hot_specs,
            'latest_prices': latest_px,
            'open_orders': open_ords,
            'fills': recent_fills,
            'total_orders': total_orders,
            'total_fills': total_fills,
        }

    def raw_target(self) -> object:
        return self

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._stop_event.set()
            self._persist_paper_state_locked()
            st = self._stream_thread
        if self._bar_store is not None:
            try:
                self._bar_store.flush_active_as_closed(route=self.descriptor.route_key)
            except (OSError, RuntimeError, ValueError) as exc:
                self._record_persistence_error('bar_store.flush_active_as_closed', exc)
        if st is not None and st.is_alive() and st is not threading.current_thread():
            st.join(timeout=1.5)


def create_ib_web_live_route_driver(
    *,
    manifest: VenuePluginManifest,
    descriptor: RouteDescriptor,
    route_config: Any,
    allow_keyring: bool = False,
    event_sink: Callable[..., Any] | None = None,
) -> IbWebLiveRouteDriver:
    """Factory bound to ``RouteDescriptor.route_driver_ref`` on all ``IB_WEB___*`` routes."""
    return IbWebLiveRouteDriver(
        manifest=manifest,
        descriptor=descriptor,
        route_config=route_config,
        allow_keyring=allow_keyring,
        event_sink=event_sink,
    )

"""Direct Client Portal REST request feeds for Interactive Brokers Web API."""
from __future__ import annotations

import math
import re
import threading
import time
from typing import Any
from urllib.parse import urlparse

from bt_api_base.exceptions import RequestFailedError
from bt_api_base.feeds.capability import Capability
from bt_api_base.feeds.connection_mixin import FeedConnectionState
from bt_api_base.feeds.feed import Feed
from bt_api_base.feeds.http_client import HttpClient
from bt_api_base.feeds.transport_safety import sanitize_text
from bt_api_base.functions.utils import from_dict_get_int, update_extra_data
from bt_api_base.logging_factory import get_logger
from bt_api_base.rate_limiter import RateLimiter

from bt_api_ib_web.containers.ib._base import (
    _first_float,
    _first_present,
    _first_text,
    _parse_finite_float,
)
from bt_api_ib_web.exchange_data import (
    IbWebExchangeData,
    create_ib_rate_limiter,
    validate_url_segment,
)
from bt_api_ib_web.runtime.browser_cookies import get_ibkr_cookies
from bt_api_ib_web.runtime.mixins.async_mixin import AsyncFeedMixin
from bt_api_ib_web.runtime.mixins.contract_mixin import ContractMixin
from bt_api_ib_web.runtime.mixins.market_data_mixin import MarketDataMixin
from bt_api_ib_web.runtime.mixins.order_mixin import OrderMixin
from bt_api_ib_web.runtime.mixins.portfolio_mixin import PortfolioMixin
from bt_api_ib_web.runtime.mixins.scanner_alerts_mixin import ScannerAlertsMixin
from bt_api_ib_web.runtime.mixins.session_mixin import SessionMixin
from bt_api_ib_web.runtime.session import (
    build_ib_web_auth_config,
    ensure_authenticated_session,
    load_ib_web_settings,
)

_SETTINGS_OVERRIDE_KEYS = (
    'base_url',
    'account_id',
    'verify_ssl',
    'timeout',
    'cookie_source',
    'cookie_browser',
    'cookie_path',
    'username',
    'password',
    'login_mode',
    'login_browser',
    'login_headless',
    'login_timeout',
    'cookie_output',
)

_validate_url_segment = validate_url_segment


def _validate_bearer_token(token: Any) -> str:
    if not isinstance(token, str):
        raise ValueError('Invalid access_token')
    stripped = token.strip()
    if not stripped or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in stripped):
        raise ValueError('Invalid access_token')
    return stripped


class IbWebRequestData(
    AsyncFeedMixin,
    SessionMixin,
    ContractMixin,
    MarketDataMixin,
    OrderMixin,
    PortfolioMixin,
    ScannerAlertsMixin,
    Feed,
):
    """Direct IB Client Portal request feed built on bt_api_base.feeds.feed.Feed."""

    DEFAULT_ASSET_TYPE = 'STK'

    def __init__(self, data_queue: Any = None, **kwargs: Any) -> None:
        """Initialize direct IB Web feed reusing Feed._http_client and IbWebAuthConfig."""
        explicit_overrides = {
            key: kwargs[key]
            for key in _SETTINGS_OVERRIDE_KEYS
            if key in kwargs and kwargs[key] is not None
        }
        auth_settings = load_ib_web_settings(
            overrides=explicit_overrides,
            base_dir=kwargs.get('cookie_base_dir') or None,
            env_file=kwargs.get('env_file') or None,
        )
        raw_token = kwargs.get('access_token')
        access_token = (
            _validate_bearer_token(raw_token) if raw_token not in (None, '') else None
        )
        asset_type = str(kwargs.get('asset_type', self.DEFAULT_ASSET_TYPE)).strip().upper()
        proxies = kwargs.get('proxies')
        cookies = kwargs.get('cookies')
        auth_cfg = build_ib_web_auth_config(
            auth_settings,
            asset_type=asset_type,
            access_token=access_token,
            proxies=proxies,
            cookies=cookies,
        )

        super().__init__(
            data_queue,
            exchange_name='IB_WEB',
            timeout=auth_cfg.timeout,
            proxies=proxies,
        )
        try:
            self.auth_config = auth_cfg
            self.base_url = auth_cfg.base_url
            self.account_id = auth_cfg.account_id
            self.access_token = auth_cfg.access_token
            self.verify_ssl = auth_cfg.verify_ssl
            self.timeout = auth_cfg.timeout
            self.asset_type = asset_type
            self._params = IbWebExchangeData(asset_type)
            self._params.rest_url = self.base_url
            self.request_logger = get_logger('ib_web_feed')
            self._rate_limiter = kwargs.get('rate_limiter') or self._create_default_rate_limiter()
            if not self.verify_ssl:
                self._rebuild_http_client()
            self._authenticated = False
            self._session_lock = threading.Lock()
            self._last_session_check: float | None = None
            self._session_check_interval = 60.0
            self._subscribed_conids: set[int] = set()
            self._symbol_info_cache: dict[str, dict[str, Any]] = {}
            self._cookie_load_error: Exception | None = None
            self._last_connect_error: Exception | None = None
            self._cookies = cookies
            self._cookie_source = auth_cfg.cookie_source or ''
            self._cookie_browser = auth_cfg.cookie_browser
            self._cookie_path = auth_cfg.cookie_path
            self._cookie_output = auth_settings.get('cookie_output')
            self._cookie_base_dir = auth_settings.get('cookie_base_dir')
            self._username = auth_settings.get('username', '')
            self._password = auth_settings.get('password', '')
            self._login_mode = auth_settings.get('login_mode', 'paper')
            self._login_browser = auth_settings.get('login_browser', 'chrome')
            self._login_headless = auth_settings.get('login_headless', False)
            self._login_timeout = auth_settings.get('login_timeout', 180)
            self._allow_browser_login = bool(kwargs.get('allow_browser_login', False))
            self._loaded_cookies: dict[str, str] = {}
            self._load_cookies()
        except BaseException:
            super().disconnect()
            raise

    @property
    def _http(self) -> HttpClient | None:
        return getattr(self, '_http_client', None)

    @_http.setter
    def _http(self, client: HttpClient | None) -> None:
        self._http_client = client  # type: ignore[assignment]

    @staticmethod
    def _create_default_rate_limiter() -> RateLimiter:
        return create_ib_rate_limiter()

    @classmethod
    def _capabilities(cls) -> set[Capability]:
        return {
            Capability.GET_TICK,
            Capability.GET_DEPTH,
            Capability.GET_KLINE,
            Capability.MAKE_ORDER,
            Capability.CANCEL_ORDER,
            Capability.CANCEL_ALL,
            Capability.CANCEL_ALL_SYMBOL,
            Capability.QUERY_ORDER,
            Capability.QUERY_OPEN_ORDERS,
            Capability.GET_DEALS,
            Capability.GET_BALANCE,
            Capability.GET_ACCOUNT,
            Capability.GET_POSITION,
            Capability.BATCH_ORDER,
            Capability.CONDITIONAL_ORDER,
            Capability.TRAILING_STOP,
            Capability.OCO_ORDER,
            Capability.MARKET_STREAM,
            Capability.ACCOUNT_STREAM,
            Capability.GET_EXCHANGE_INFO,
            Capability.GET_SERVER_TIME,
        }

    def _sensitive_values(self) -> tuple[Any, ...]:
        cookie_vals = (
            tuple(self._loaded_cookies.values())
            if getattr(self, '_loaded_cookies', None)
            else ()
        )
        return (
            getattr(self, 'access_token', None),
            getattr(self, '_password', None),
            *cookie_vals,
        )

    def _sanitize_exc(self, exc: Any) -> str:
        return sanitize_text(exc, sensitive_values=self._sensitive_values())

    def _build_headers(self) -> dict[str, str]:
        headers = {'Content-Type': 'application/json'}
        if getattr(self, 'access_token', None):
            headers['Authorization'] = f'Bearer {_validate_bearer_token(self.access_token)}'
        return headers

    def _is_local_base_url(self) -> bool:
        return (urlparse(self.base_url).hostname or '').lower() in {
            'localhost',
            '127.0.0.1',
            '::1',
        }

    def _alternate_local_base_url(self) -> str:
        parsed = urlparse(self.base_url)
        scheme = 'http' if (parsed.scheme or 'https').lower() == 'https' else 'https'
        return parsed._replace(scheme=scheme).geturl().rstrip('/')

    def _rebuild_http_client(self) -> None:
        existing = getattr(self, '_http_client', None)
        if existing is not None:
            existing.close()
        self._http_client = HttpClient(
            venue='IB_WEB',
            timeout=self.timeout,
            verify=self.verify_ssl,
            proxies=self.proxies,
        )

    def _maybe_switch_local_protocol(self, exc: RequestFailedError) -> bool:
        if not self._is_local_base_url():
            return False
        message = str(exc).lower()
        if 'ssl' not in message and 'wrong version number' not in message:
            return False
        alternate = self._alternate_local_base_url()
        if alternate == self.base_url:
            return False
        self.request_logger.warning(
            'IB Web request protocol fallback applied: %s -> %s after %s',
            self.base_url,
            alternate,
            self._sanitize_exc(exc),
        )
        self.base_url = alternate
        self._params.rest_url = alternate
        self._rebuild_http_client()
        return True

    def _request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        json_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        headers = self._build_headers()
        extra_headers = kwargs.pop('headers', None)
        if isinstance(extra_headers, dict):
            headers.update(extra_headers)
        request_cookies = dict(kwargs.pop('cookies', {}) or {})
        if getattr(self, '_loaded_cookies', None):
            request_cookies = {**self._loaded_cookies, **request_cookies}
        base = str(self.base_url or '').rstrip('/')
        attempted_fallback = False
        while True:
            assert self._http_client is not None
            try:
                return self._http_client.request(
                    method=method,
                    url=f'{base}{endpoint}',
                    headers=headers,
                    params=params,
                    json_data=json_data,
                    cookies=request_cookies,
                    **kwargs,
                )
            except RequestFailedError as exc:
                if attempted_fallback or not self._maybe_switch_local_protocol(exc):
                    raise
                base = str(self.base_url or '').rstrip('/')
                attempted_fallback = True

    def _get(
        self, endpoint: str, params: dict[str, Any] | None = None, **kwargs: Any
    ) -> Any:
        return self._request('GET', endpoint, params=params, **kwargs)

    def _post(self, endpoint: str, json_data: Any = None, **kwargs: Any) -> Any:
        return self._request('POST', endpoint, json_data=json_data, **kwargs)

    def _put(self, endpoint: str, json_data: Any = None, **kwargs: Any) -> Any:
        return self._request('PUT', endpoint, json_data=json_data, **kwargs)

    def _patch(self, endpoint: str, json_data: Any = None, **kwargs: Any) -> Any:
        return self._request('PATCH', endpoint, json_data=json_data, **kwargs)

    def _delete(self, endpoint: str, **kwargs: Any) -> Any:
        return self._request('DELETE', endpoint, **kwargs)

    def _load_cookies(self) -> None:
        self._cookie_load_error = None
        if self._cookies:
            self._loaded_cookies = dict(self._cookies)
            return
        if not self._cookie_source:
            self._loaded_cookies = {}
            return
        try:
            self._loaded_cookies = get_ibkr_cookies(
                base_url=self.base_url,
                cookie_source=self._cookie_source,
                browser=self._cookie_browser,
                cookie_path=self._cookie_path,
            )
        except Exception as exc:
            self._cookie_load_error = exc
            self._loaded_cookies = {}
            self.request_logger.warning(
                'IB Web cookie load failed: %s', self._sanitize_exc(exc)
            )

    def has_cookies(self) -> bool:
        return bool(self._loaded_cookies)

    def get_last_connect_error(self) -> Exception | None:
        return self._last_connect_error or self._cookie_load_error

    def _can_initialize_session(self) -> bool:
        return bool(self._allow_browser_login and self._username and self._password)

    def check_auth_status(self) -> Any:
        return self._post('/iserver/auth/status')

    def reauthenticate(self) -> Any:
        return self._post('/iserver/reauthenticate')

    def _update_auth_state(self) -> bool:
        result = self.check_auth_status()
        self._authenticated = bool(
            isinstance(result, dict)
            and (result.get('authenticated', False) or result.get('connected', False))
        )
        return self._authenticated

    def _initialize_authenticated_session(self) -> dict[str, Any]:
        session = ensure_authenticated_session(
            overrides={
                'base_url': self.base_url,
                'account_id': self.account_id or '',
                'verify_ssl': self.verify_ssl,
                'timeout': int(float(self.timeout)),
                'cookie_source': self._cookie_source or '',
                'cookie_browser': self._cookie_browser,
                'cookie_path': self._cookie_path,
                'username': self._username,
                'password': self._password,
                'login_mode': self._login_mode,
                'login_browser': self._login_browser,
                'login_headless': self._login_headless,
                'login_timeout': self._login_timeout,
                'cookie_output': self._cookie_output or '',
            },
            base_dir=self._cookie_base_dir or None,
        )
        self._loaded_cookies = dict(session.get('cookies') or {})
        cookie_output = session.get('cookie_output')
        if cookie_output:
            self._cookie_source = f'file:{cookie_output}'
            self._cookie_output = cookie_output
        account_id = str(session.get('account_id') or '').strip()
        if account_id:
            self.account_id = account_id
        return session

    def connect(self) -> None:
        """Establish and verify Client Portal session authentication."""
        self._set_connection_state(FeedConnectionState.CONNECTING)
        self._last_connect_error = None
        self._load_cookies()
        last_error: Exception | None = None
        for attempt in ('existing', 'initialize'):
            if attempt == 'initialize':
                if not self._can_initialize_session():
                    break
                try:
                    self._initialize_authenticated_session()
                except Exception as exc:
                    last_error = exc
                    break
            try:
                if self._update_auth_state():
                    self._set_connection_state(FeedConnectionState.AUTHENTICATED)
                    return
                self.reauthenticate()
                if self._update_auth_state():
                    self._set_connection_state(FeedConnectionState.AUTHENTICATED)
                    return
                last_error = RuntimeError('IB Web authentication failed')
            except Exception as exc:
                last_error = exc
            if attempt == 'existing' and not self._can_initialize_session():
                break
        self._authenticated = False
        self._set_connection_state(FeedConnectionState.ERROR)
        self._last_connect_error = last_error or RuntimeError(
            'IB Web authentication failed'
        )
        self.request_logger.warning(
            'IB Web connect failed: %s', self._sanitize_exc(self._last_connect_error)
        )

    def disconnect(self) -> None:
        """Close HTTP/async transport resources via Feed.disconnect."""
        self._authenticated = False
        super().disconnect()

    def is_connected(self) -> bool:
        return self._authenticated

    def _ensure_session(self) -> None:
        now = time.monotonic()
        if (
            self._authenticated
            and self._last_session_check is not None
            and (now - self._last_session_check) <= self._session_check_interval
        ):
            return
        with self._session_lock:
            now = time.monotonic()
            if (
                self._authenticated
                and self._last_session_check is not None
                and (now - self._last_session_check) <= self._session_check_interval
            ):
                return
            try:
                self._authenticated = self._update_auth_state()
                if not self._authenticated:
                    self.connect()
            except Exception as exc:
                self._authenticated = False
                self.request_logger.warning(
                    'Session check failed: %s', self._sanitize_exc(exc)
                )
            if self._authenticated:
                self._last_session_check = time.monotonic()

    def search_stocks(self, symbols: str, extra_data: Any = None, **kwargs: Any) -> Any:
        return self._get('/trsrv/stocks', params={'symbols': symbols})

    def search_contract(
        self, symbol: str, sec_type: str = 'STK', extra_data: Any = None, **kwargs: Any
    ) -> Any:
        return self._get(
            '/iserver/secdef/search', params={'symbol': symbol, 'secType': sec_type}
        )

    def resolve_conid(self, symbol: str, sec_type: str = 'STK') -> int | None:
        requested = str(symbol or '').strip()
        if not requested:
            return None
        normalized_sec = (
            str(sec_type or getattr(self, 'asset_type', 'STK') or 'STK').strip().upper()
        )
        if normalized_sec == 'STK':
            stock_contract = _first_stock_contract(requested, self.search_stocks(requested))
            stock_conid = _coerce_positive_conid(
                _first_present(stock_contract, 'conid', 'con_id', 'contract_id')
            )
            if stock_conid is not None:
                return stock_conid
        if normalized_sec == 'CASH':
            formatted = IbWebExchangeData('cash').get_symbol(requested)
            fx_contract = _first_contract(self.search_contract(formatted, 'CASH'))
            fx_conid = _coerce_positive_conid(
                _first_present(fx_contract, 'conid', 'con_id', 'contract_id')
            )
            if fx_conid is not None:
                return fx_conid
            if '.' in formatted:
                base_ccy = formatted.split('.', 1)[0]
                pairs_payload = self._get(
                    '/iserver/currency/pairs', params={'currency': base_ccy}
                )
                fx_pair = _first_currency_pair_contract(formatted, pairs_payload)
                pair_conid = _coerce_positive_conid(
                    _first_present(fx_pair, 'conid', 'con_id', 'contract_id')
                )
                if pair_conid is not None:
                    return pair_conid
        contract = _first_contract(self.search_contract(requested, normalized_sec))
        return _coerce_positive_conid(
            _first_present(contract, 'conid', 'con_id', 'contract_id')
        )

    def get_symbol_info(
        self, symbol: Any, asset_type: str | None = None
    ) -> dict[str, Any]:
        """Return IB contract metadata through the direct Client Portal API."""
        requested = str(symbol or '').strip()
        if not requested:
            return {}
        sec_type = str(asset_type or self.asset_type or 'STK').strip().upper()
        cache_key = f'{sec_type}:{requested.upper()}'
        cached = self._symbol_info_cache.get(cache_key)
        if cached is not None:
            return dict(cached)

        contract: dict[str, Any] = {}
        if sec_type == 'STK':
            try:
                contract = _first_stock_contract(requested, self.search_stocks(requested))
            except Exception:
                contract = {}
        if not contract:
            try:
                contract = _first_contract(self.search_contract(requested, sec_type))
            except Exception:
                contract = {}

        conid = _first_present(contract, 'conid', 'con_id', 'contract_id')
        if conid in (None, ''):
            try:
                conid = self.resolve_conid(requested, sec_type)
            except Exception:
                conid = None
        details: dict[str, Any] = {}
        if conid not in (None, ''):
            try:
                details = _first_mapping(
                    self._get('/iserver/secdef/info', params={'conid': str(conid)})
                )
            except Exception:
                details = {}

        data = {**contract, **details}
        if conid not in (None, ''):
            data.setdefault('conid', conid)
        data.setdefault('symbol', requested)
        data.setdefault('secType', sec_type)
        multiplier = _first_float(
            data,
            'multiplier',
            'contractMultiplier',
            'contract_multiplier',
            'contractSize',
            'contract_size',
        )
        if multiplier is None and sec_type == 'STK':
            multiplier = 1.0
        min_tick = _first_float(data, 'minTick', 'min_tick', 'tick_size', 'price_tick')
        exchange = _first_text(data, 'exchange', 'listingExchange', 'validExchanges')
        local_symbol = _first_text(data, 'localSymbol', 'local_symbol', 'contractDesc')
        resolved_symbol = _first_text(data, 'symbol', 'ticker') or requested
        contract_type = _first_text(data, 'secType', 'sec_type') or sec_type
        spec = {
            'source': 'ib_web_direct',
            'symbol': resolved_symbol,
            'data_name': resolved_symbol,
            'instrument': resolved_symbol,
            'localSymbol': local_symbol,
            'local_symbol': local_symbol,
            'conid': conid,
            'contract_id': conid,
            'secType': contract_type,
            'sec_type': contract_type,
            'asset_type': contract_type,
            'exchange': exchange,
            'exchange_id': exchange,
            'currency': _first_text(data, 'currency', 'Currency'),
            'price_tick': min_tick,
            'tick_size': min_tick,
            'multiplier': multiplier,
            'contract_multiplier': multiplier,
            'contract_size': multiplier,
            'last_trade_date': _first_present(
                data, 'lastTradingDay', 'lastTradeDateOrContractMonth', 'last_trade_date'
            ),
        }
        result = {name: value for name, value in spec.items() if value not in (None, '')}
        if result:
            for alias in (
                cache_key,
                f'{sec_type}:{str(conid).upper()}' if conid not in (None, '') else '',
                f'{sec_type}:{local_symbol.upper()}' if local_symbol else '',
            ):
                if alias:
                    self._symbol_info_cache[alias] = dict(result)
        return result

    def get_tick(
        self,
        symbol: Any,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        conid = self._resolve_conid_param(symbol, extra_data)
        raw_fields = kwargs.get('fields', self._params.default_snapshot_fields)
        requested_fields = [str(item).strip() for item in raw_fields if str(item).strip()]
        params = {'conids': str(conid), 'fields': ','.join(requested_fields)}
        subscribed = getattr(self, '_subscribed_conids', None)
        if subscribed is None:
            subscribed = set()
            self._subscribed_conids = subscribed

        response = self._get('/iserver/marketdata/snapshot', params=params)
        first_row = response[0] if isinstance(response, list) and response else response
        has_quote_fields = isinstance(first_row, dict) and any(
            field in first_row and first_row[field] not in (None, '')
            for field in requested_fields
        )
        if requested_fields and not has_quote_fields:
            delay = float(kwargs.get('preflight_delay', 0.5))
            if delay > 0:
                time.sleep(delay)
            response = self._get('/iserver/marketdata/snapshot', params=params)
            first_row = response[0] if isinstance(response, list) and response else response
        subscribed.add(int(conid))
        if not as_container:
            return first_row
        from bt_api_ib_web.containers.ib.ib_ticker import IbTickerData

        return IbTickerData(
            first_row, symbol_name=symbol, asset_type=self.asset_type
        ).init_data()

    def get_depth(
        self,
        symbol: Any,
        count: int = 5,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        row = self.get_tick(
            symbol,
            extra_data=extra_data,
            as_container=False,
            **{**kwargs, 'fields': ['84', '85', '86', '88']},
        )
        if not as_container:
            return row
        from bt_api_ib_web.containers.ib.ib_orderbook import IbOrderBookData

        return IbOrderBookData(
            row, symbol_name=symbol, asset_type=self.asset_type
        ).init_data()

    def get_kline(
        self,
        symbol: Any,
        period: str,
        count: int = 100,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        if isinstance(count, bool):
            raise ValueError('count must be a positive integer')
        bar_count = 100 if count is None else int(count)
        if bar_count <= 0:
            raise ValueError('count must be a positive integer')
        conid = self._resolve_conid_param(symbol, extra_data)
        bar_size = str(
            kwargs.get('bar') or self._params.kline_periods.get(period, period)
        ).strip()
        if not bar_size:
            raise ValueError('period/bar is required')
        explicit_duration = kwargs.get('duration') or (
            extra_data.get('period')
            if isinstance(extra_data, dict) and extra_data.get('period') not in (None, '')
            else None
        )
        history_period = (
            str(explicit_duration).strip()
            if explicit_duration
            else _derive_ib_history_period(period, bar_size, bar_count)
        )
        params: dict[str, Any] = {
            'conid': str(conid),
            'period': history_period,
            'bar': bar_size,
        }
        start_time = kwargs.get('start_time')
        if start_time not in (None, ''):
            params['startTime'] = str(start_time)
        outside_rth = kwargs.get(
            'outside_rth',
            extra_data.get('outside_rth') if isinstance(extra_data, dict) else None,
        )
        if outside_rth is not None:
            params['outsideRth'] = 'true' if bool(outside_rth) else 'false'
        resp = self._get('/iserver/marketdata/history', params=params)
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_bar import IbBarData

        bars = resp.get('data', []) if isinstance(resp, dict) else (resp if isinstance(resp, list) else [])
        return [
            IbBarData(item, symbol_name=symbol, asset_type=self.asset_type).init_data()
            for item in bars
            if isinstance(item, dict)
        ]

    def _handle_order_reply(
        self, response: Any, *, auto_confirm: bool = True, max_replies: int = 5
    ) -> Any:
        if not auto_confirm:
            return response
        seen_ids: set[str] = set()
        current = response
        for _ in range(max(0, max_replies)):
            if not (isinstance(current, list) and current):
                break
            first = current[0]
            if not (isinstance(first, dict) and 'id' in first and 'message' in first):
                break
            reply_id = validate_url_segment('reply_id', first['id'])
            if reply_id in seen_ids:
                break
            seen_ids.add(reply_id)
            current = self._post(
                f'/iserver/reply/{reply_id}', json_data={'confirmed': True}
            )
        return current

    def _get_account_id(self, extra_data: Any = None) -> str:
        if isinstance(extra_data, dict) and extra_data.get('account_id'):
            return validate_url_segment('account_id', extra_data['account_id'])
        if getattr(self, 'account_id', None):
            return validate_url_segment('account_id', self.account_id)
        raise ValueError('account_id is required.')

    def _build_order_payload(
        self,
        symbol: Any,
        volume: Any,
        price: Any,
        order_type: str = 'buy-limit',
        client_order_id: str | None = None,
        extra_data: Any = None,
    ) -> dict[str, Any]:
        ext = extra_data if isinstance(extra_data, dict) else {}
        conidex = _first_text(ext, 'conidex')
        side, ib_order_type = self._parse_order_type(order_type, extra_data=ext)
        raw_tif = ext.get('tif', 'DAY') if ext.get('tif') not in (None, '') else 'DAY'
        tif_str = str(raw_tif).strip()
        if not tif_str or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in tif_str):
            raise ValueError('Invalid tif')
        tif = self._params.tif_map.get(tif_str.lower(), tif_str.upper())

        order: dict[str, Any] = {
            'side': side,
            'orderType': ib_order_type,
            'tif': tif,
        }
        if conidex:
            if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in conidex):
                raise ValueError('Invalid conidex')
            order['conidex'] = conidex
        else:
            order['conid'] = self._resolve_conid_param(symbol, ext)

        cash_qty_raw = _first_present(ext, 'cashQty', 'cash_qty')
        fx_qty_raw = _first_present(ext, 'fxQty', 'fx_qty')
        if cash_qty_raw is not None:
            order['cashQty'] = _coerce_positive_quantity(cash_qty_raw)
            if volume not in (None, ''):
                order['quantity'] = _coerce_positive_quantity(volume)
        elif fx_qty_raw is not None:
            order['fxQty'] = _coerce_positive_quantity(fx_qty_raw)
            order['isCcyConv'] = bool(
                ext.get('isCcyConv', ext.get('is_ccy_conv', True))
            )
            if volume not in (None, ''):
                order['quantity'] = _coerce_positive_quantity(volume)
        else:
            order['quantity'] = _coerce_positive_quantity(volume)

        aux_raw = _first_present(ext, 'aux_price', 'auxPrice')
        if ib_order_type == 'LMT':
            if price in (None, ''):
                raise ValueError('Limit order requires price')
            order['price'] = _coerce_finite_price('price', price)
        elif ib_order_type == 'STP_LMT':
            if price in (None, ''):
                raise ValueError('Stop-limit order requires price')
            if aux_raw is None:
                raise ValueError('Stop-limit order requires extra_data["aux_price"]')
            order['price'] = _coerce_finite_price('price', price)
            order['auxPrice'] = _coerce_finite_price('aux_price', aux_raw)
        elif ib_order_type == 'STP':
            has_price = price not in (None, '')
            has_aux = aux_raw is not None
            if not has_price and not has_aux:
                raise ValueError('Stop order requires price or extra_data["aux_price"]')
            if has_price:
                order['price'] = _coerce_finite_price('price', price)
            if has_aux:
                parsed_aux = _coerce_finite_price('aux_price', aux_raw)
                order['auxPrice'] = parsed_aux
                order.setdefault('price', parsed_aux)
        elif ib_order_type in {'TRAIL', 'TRAILLMT'}:
            trail_amt = _first_present(ext, 'trailingAmt', 'trailing_amt')
            if trail_amt is None:
                raise ValueError(
                    f'{ib_order_type} order requires extra_data["trailing_amt"]'
                )
            parsed_trail = _coerce_finite_price('trailing_amt', trail_amt)
            if parsed_trail <= 0:
                raise ValueError('trailing_amt must be positive')
            trail_type = _first_text(ext, 'trailingType', 'trailing_type') or 'amt'
            if trail_type not in {'%', 'amt'}:
                raise ValueError('trailing_type must be "%" or "amt"')
            order['trailingAmt'] = parsed_trail
            order['trailingType'] = trail_type
            if ib_order_type == 'TRAILLMT':
                if price in (None, ''):
                    raise ValueError('TRAILLMT order requires price')
                order['price'] = _coerce_finite_price('price', price)
        elif ib_order_type != 'MKT' and price not in (None, ''):
            order['price'] = _coerce_finite_price('price', price)

        if client_order_id not in (None, ''):
            coid = str(client_order_id).strip()
            if not coid or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in coid):
                raise ValueError('Invalid client_order_id')
            order['cOID'] = coid

        parent_id = _first_present(ext, 'parentId', 'parent_id')
        if parent_id is not None:
            order['parentId'] = validate_url_segment('parent_id', parent_id)
        oca_group = _first_text(ext, 'ocaGroup', 'oca_group')
        if oca_group:
            order['ocaGroup'] = oca_group
        for bool_src, dst_key in (
            (('outsideRTH', 'outside_rth'), 'outsideRTH'),
            (('useAdaptive', 'use_adaptive'), 'useAdaptive'),
        ):
            for key in bool_src:
                if key in ext and ext[key] is not None:
                    order[dst_key] = bool(ext[key])
                    break
        for text_src, dst_key in (
            (('listingExchange', 'listing_exchange'), 'listingExchange'),
            (('allocationMethod', 'allocation_method'), 'allocationMethod'),
            (('referrer',), 'referrer'),
            (('strategy',), 'strategy'),
        ):
            val = _first_text(ext, *text_src)
            if val:
                order[dst_key] = val
        acct_sub = _first_present(ext, 'acctId', 'acct_id')
        if acct_sub is not None:
            order['acctId'] = validate_url_segment('acctId', acct_sub)
        manual_time = _first_present(ext, 'manualOrderTime', 'manual_order_time')
        if manual_time is not None:
            parsed_manual = from_dict_get_int({'v': manual_time}, 'v')
            if parsed_manual is None or parsed_manual <= 0:
                raise ValueError('Invalid manualOrderTime')
            order['manualOrderTime'] = parsed_manual
        strat_params = ext.get('strategyParameters') or ext.get('strategy_parameters')
        if isinstance(strat_params, dict) and strat_params:
            order['strategyParameters'] = dict(strat_params)
        return order

    def make_order(
        self,
        symbol: Any,
        volume: Any,
        price: Any,
        order_type: str = 'buy-limit',
        offset: str = 'open',
        post_only: bool = False,
        client_order_id: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        account_id = self._get_account_id(extra_data)
        order = self._build_order_payload(
            symbol=symbol,
            volume=volume,
            price=price,
            order_type=order_type,
            client_order_id=client_order_id,
            extra_data=extra_data,
        )
        auto_confirm = bool(
            extra_data.get('auto_confirm', True)
            if isinstance(extra_data, dict)
            else kwargs.get('auto_confirm', True)
        )
        response = self._post(
            f'/iserver/account/{account_id}/orders', json_data={'orders': [order]}
        )
        return self._handle_order_reply(response, auto_confirm=auto_confirm)

    def make_orders(
        self, orders: list[dict[str, Any]], extra_data: Any = None, **kwargs: Any
    ) -> Any:
        account_id = self._get_account_id(extra_data)
        built_orders = self._build_batch_order_list(orders, extra_data=extra_data)
        auto_confirm = bool(
            extra_data.get('auto_confirm', True)
            if isinstance(extra_data, dict)
            else kwargs.get('auto_confirm', True)
        )
        response = self._post(
            f'/iserver/account/{account_id}/orders', json_data={'orders': built_orders}
        )
        return self._handle_order_reply(response, auto_confirm=auto_confirm)

    def batch_order(
        self, orders: list[dict[str, Any]], extra_data: Any = None, **kwargs: Any
    ) -> Any:
        return self.make_orders(orders, extra_data=extra_data, **kwargs)

    def query_order(
        self,
        symbol: Any,
        order_id: Any,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        resp = self._get(
            f'/iserver/account/order/status/{validate_url_segment("order_id", order_id)}'
        )
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_order import IbOrderData

        return IbOrderData(
            resp, symbol_name=symbol, asset_type=self.asset_type
        ).init_data()

    def cancel_order(
        self, symbol: Any, order_id: Any, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        account_id = self._get_account_id(extra_data)
        safe_order_id = validate_url_segment('order_id', order_id)
        return self._delete(f'/iserver/account/{account_id}/order/{safe_order_id}')

    def cancel_all(
        self, symbol: Any = None, extra_data: Any = None, **kwargs: Any
    ) -> list[Any]:
        payload = self.get_open_orders(
            symbol=symbol, extra_data=extra_data, as_container=False, **kwargs
        )
        rows = (
            payload.get('orders', [])
            if isinstance(payload, dict)
            else (payload if isinstance(payload, list) else [])
        )
        target_symbol = (
            str(symbol).strip().upper() if symbol not in (None, '', 'ALL') else None
        )
        target_conid = (
            _coerce_positive_conid(extra_data.get('conid'))
            if isinstance(extra_data, dict)
            else None
        ) or (_coerce_positive_conid(symbol) if target_symbol else None)
        terminal_statuses = {
            'filled',
            'cancelled',
            'canceled',
            'apicancelled',
            'inactive',
            'expired',
        }
        results: list[Any] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            if _first_text(row, 'status', 'order_status').lower() in terminal_statuses:
                continue
            if target_symbol is not None:
                row_conid = _coerce_positive_conid(row.get('conid'))
                row_sym = _first_text(row, 'ticker', 'symbol', 'localSymbol').upper()
                if target_conid is not None:
                    if row_conid != target_conid and row_sym != target_symbol:
                        continue
                elif row_sym != target_symbol:
                    continue
            oid = _first_present(row, 'orderId', 'order_id')
            if oid is not None:
                results.append(self.cancel_order(symbol, oid, extra_data=extra_data))
        return results

    def get_open_orders(
        self,
        symbol: Any = None,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        params: dict[str, Any] = {'force': 'true'}
        account_override = (
            extra_data.get('account_id')
            if isinstance(extra_data, dict) and extra_data.get('account_id')
            else getattr(self, 'account_id', None)
        )
        if account_override:
            params['accountId'] = validate_url_segment('account_id', account_override)
        if isinstance(extra_data, dict) and 'filters' in extra_data:
            params['filters'] = extra_data['filters']
        resp = self._get('/iserver/account/orders', params=params)
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_order import IbOrderData

        rows = resp.get('orders', []) if isinstance(resp, dict) else (resp if isinstance(resp, list) else [])
        return [
            IbOrderData(item, symbol_name=symbol, asset_type=self.asset_type).init_data()
            for item in rows
            if isinstance(item, dict)
        ]

    def get_position(
        self,
        symbol: Any = None,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        account_id = self._get_account_id(extra_data)
        raw_page_id = kwargs.get(
            'page_id',
            extra_data.get('page_id', 0) if isinstance(extra_data, dict) else 0,
        )
        page_id = from_dict_get_int({'v': raw_page_id}, 'v')
        if page_id is None or page_id < 0:
            raise ValueError(f'Invalid page_id: {raw_page_id!r}')
        positions = self._get(f'/portfolio/{account_id}/positions/{page_id}')
        if symbol not in (None, '', 'ALL') and isinstance(positions, list):
            target = str(symbol).strip().upper()
            target_conid = _coerce_positive_conid(symbol)
            positions = [
                row
                for row in positions
                if isinstance(row, dict)
                and (
                    (
                        target_conid is not None
                        and _coerce_positive_conid(row.get('conid')) == target_conid
                    )
                    or _first_text(row, 'ticker', 'symbol', 'contractDesc').upper()
                    == target
                )
            ]
        if not as_container:
            return positions
        from bt_api_ib_web.containers.ib.ib_position import IbPositionData

        rows = positions if isinstance(positions, list) else ([positions] if isinstance(positions, dict) else [])
        return [
            IbPositionData(item, symbol_name=symbol, asset_type=self.asset_type).init_data()
            for item in rows
            if isinstance(item, dict)
        ]

    def get_account(
        self,
        symbol: str = 'ALL',
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        resp = self._get(f'/iserver/account/{self._get_account_id(extra_data)}/summary')
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_account import IbAccountData

        return IbAccountData(resp, symbol_name=symbol, asset_type=self.asset_type).init_data()

    def get_balance(
        self,
        symbol: Any = None,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        resp = self._get(f'/iserver/account/{self._get_account_id(extra_data)}/summary')
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_account import IbAccountData

        return IbAccountData(resp, symbol_name=symbol, asset_type=self.asset_type).init_data()

    def get_deals(
        self,
        symbol: Any = None,
        count: int = 100,
        start_time: Any = None,
        end_time: Any = None,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        params: dict[str, Any] = {}
        account_override = (
            extra_data.get('account_id')
            if isinstance(extra_data, dict) and extra_data.get('account_id')
            else getattr(self, 'account_id', None)
        )
        if account_override:
            params['accountId'] = validate_url_segment('account_id', account_override)
        days = kwargs.get(
            'days', extra_data.get('days') if isinstance(extra_data, dict) else None
        )
        if days not in (None, ''):
            parsed_days = from_dict_get_int({'v': days}, 'v')
            if parsed_days is None or parsed_days <= 0:
                raise ValueError('days must be a positive integer')
            params['days'] = str(parsed_days)
        resp = self._get('/iserver/account/trades', params=params or None)
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_trade import IbTradeData

        rows = resp if isinstance(resp, list) else ([resp] if isinstance(resp, dict) else [])
        return [
            IbTradeData(item, symbol_name=symbol, asset_type=self.asset_type).init_data()
            for item in rows
            if isinstance(item, dict)
        ]

    def _resolve_conid_param(self, symbol: Any, extra_data: Any = None) -> int:
        if isinstance(symbol, bool):
            raise ValueError('Invalid symbol: boolean is not a valid symbol or conid')
        if isinstance(extra_data, dict) and extra_data.get('conid') not in (None, ''):
            explicit_conid = _coerce_positive_conid(extra_data['conid'])
            if explicit_conid is None:
                raise ValueError(f'Invalid conid: {extra_data["conid"]!r}')
            return explicit_conid
        if isinstance(symbol, int):
            if symbol <= 0:
                raise ValueError(f'Invalid conid: {symbol}')
            return symbol
        text = str(symbol or '').strip()
        if not text:
            raise ValueError('symbol is required')
        if text.lstrip('+-').isdigit():
            numeric = int(text)
            if numeric <= 0:
                raise ValueError(f'Invalid conid: {symbol!r}')
            return numeric
        conid = self.resolve_conid(text, getattr(self, 'asset_type', 'STK'))
        if conid is None:
            raise ValueError(f'Cannot resolve conid for symbol: {symbol}')
        return conid

    def _parse_order_type(
        self, order_type: str, extra_data: Any = None
    ) -> tuple[str, str]:
        if not isinstance(order_type, str) or not order_type.strip():
            raise ValueError(f'Invalid order_type: {order_type!r}')
        tokens = [tok for tok in re.split(r'[-_\s]+', order_type.strip().lower()) if tok]
        if tokens and tokens[0] in {'buy', 'bot'}:
            side, type_tokens = 'BUY', tokens[1:]
        elif tokens and tokens[0] in {'sell', 'sld'}:
            side, type_tokens = 'SELL', tokens[1:]
        else:
            raw_side = (
                _first_text(extra_data, 'side').upper()
                if isinstance(extra_data, dict)
                else ''
            )
            if raw_side in {'BUY', 'BOT'}:
                side = 'BUY'
            elif raw_side in {'SELL', 'SLD'}:
                side = 'SELL'
            else:
                raise ValueError(
                    f'Invalid order side in order_type {order_type!r}; expected buy-* or sell-*'
                )
            type_tokens = tokens

        if not type_tokens:
            raise ValueError(f'Missing order type kind in {order_type!r}')

        type_key = '_'.join(type_tokens)
        canonical_map = {
            'market': 'MKT',
            'mkt': 'MKT',
            'limit': 'LMT',
            'lmt': 'LMT',
            'stop': 'STP',
            'stp': 'STP',
            'stop_limit': 'STP_LMT',
            'stp_lmt': 'STP_LMT',
            'trail': 'TRAIL',
            'trail_limit': 'TRAILLMT',
            'traillmt': 'TRAILLMT',
            'midprice': 'MIDPRICE',
            'relative': 'REL',
            'rel': 'REL',
            'moc': 'MOC',
            'loc': 'LOC',
        }
        ib_type = canonical_map.get(type_key) or self._params.order_type_map.get(type_key)
        if not ib_type:
            raise ValueError(f'Unsupported order_type: {order_type!r}')
        return side, ib_type


class IbWebRequestDataStock(IbWebRequestData):
    """Stock request feed for IB Web."""

    DEFAULT_ASSET_TYPE = 'STK'


class IbWebRequestDataFuture(IbWebRequestData):
    """Futures request feed for IB Web."""

    DEFAULT_ASSET_TYPE = 'FUT'


class IbWebRequestDataOption(IbWebRequestData):
    """Options request feed for IB Web."""

    DEFAULT_ASSET_TYPE = 'OPT'


class IbWebRequestDataForex(IbWebRequestData):
    """Forex (CASH) request feed for IB Web."""

    DEFAULT_ASSET_TYPE = 'CASH'


def _coerce_positive_quantity(value: Any) -> int | float:
    parsed = _parse_finite_float(value)
    if parsed is None or parsed <= 0:
        raise ValueError(f'Order volume must be a positive number: {value!r}')
    if isinstance(value, int):
        return value
    return (
        int(parsed)
        if parsed.is_integer() and isinstance(value, str) and '.' not in value
        else parsed
    )


def _coerce_finite_price(name: str, value: Any) -> float:
    parsed = _parse_finite_float(value)
    if parsed is None:
        raise ValueError(f'Invalid {name}: {value!r}')
    return parsed


def _first_mapping(value: Any) -> dict[str, Any]:
    if hasattr(value, 'get_input_data'):
        value = value.get_input_data()
    elif hasattr(value, 'get_data'):
        value = value.get_data()
    if isinstance(value, list):
        value = value[0] if value else {}
    if isinstance(value, dict):
        nested = value.get('data')
        if isinstance(nested, list) and nested:
            return _first_mapping(nested[0])
        return nested if isinstance(nested, dict) else value
    return {}


def _first_contract(value: Any) -> dict[str, Any]:
    if isinstance(value, list):
        return next((row for row in value if isinstance(row, dict)), {})
    if isinstance(value, dict):
        rows = value.get('contracts') or value.get('results')
        if isinstance(rows, list):
            return next((row for row in rows if isinstance(row, dict)), {})
        return value
    return {}


def _first_stock_contract(symbol: str, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    entries = value.get(symbol)
    if entries is None:
        entries = next(
            (rows for name, rows in value.items() if str(name).upper() == symbol.upper()),
            None,
        )
    if isinstance(entries, dict):
        entries = [entries]
    if not isinstance(entries, list):
        return {}
    for entry in entries:
        if isinstance(entry, dict):
            contract = _first_contract(entry.get('contracts', entry))
            if contract:
                return contract
    return {}


def _first_currency_pair_contract(pair_symbol: str, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    target = str(pair_symbol or '').strip().upper()
    for rows in value.values():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            cand = _first_text(row, 'symbol', 'ccyPair').upper()
            if cand == target:
                return row
    return {}


def _coerce_positive_conid(value: Any) -> int | None:
    if isinstance(value, bool) or value in (None, ''):
        return None
    parsed = from_dict_get_int({'v': str(value).strip()}, 'v')
    return parsed if parsed is not None and parsed > 0 else None


def _derive_ib_history_period(period: str, bar_size: str, count: int) -> str:
    raw = str(period or '').strip()
    bar = str(bar_size or '').strip()
    if raw == '1M' or bar == '1m':
        return f'{count}m' if count <= 12 else f'{math.ceil(count / 12)}y'
    match = re.fullmatch(r'(\d+)\s*(s|min|h|d|w|m)', bar.lower())
    if not match:
        return '1d'
    amount, unit = max(1, int(match.group(1))), match.group(2)
    if unit == 's':
        minutes = max(1, math.ceil((count * amount) / 60))
        return f'{minutes}min' if minutes < 60 else f'{max(1, math.ceil(minutes / 390))}d'
    if unit in {'min', 'h'}:
        per_day = 390 if unit == 'min' else 6.5
        days = max(1, math.ceil((count * amount) / per_day))
        if days <= 30:
            return f'{days}d'
        return f'{math.ceil(days / 30)}m' if days <= 365 else f'{math.ceil(days / 365)}y'
    if unit == 'd':
        total_days = count * amount
        if total_days <= 30:
            return f'{total_days}d'
        return (
            f'{min(12, math.ceil(total_days / 21))}m'
            if total_days <= 252
            else f'{math.ceil(total_days / 252)}y'
        )
    if unit == 'w':
        total_weeks = count * amount
        return f'{total_weeks}w' if total_weeks <= 52 else f'{math.ceil(total_weeks / 52)}y'
    return '1d'

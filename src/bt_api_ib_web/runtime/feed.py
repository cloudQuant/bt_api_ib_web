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
from bt_api_base.logging_factory import get_logger

from bt_api_ib_web.exchange_data import IbWebExchangeDataFuture, IbWebExchangeDataStock
from bt_api_ib_web.runtime.browser_cookies import get_ibkr_cookies
from bt_api_ib_web.runtime.session import (
    _normalize_http_base_url,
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


def _validate_url_segment(name: str, value: Any) -> str:
    if value is None or isinstance(value, bool):
        raise ValueError(f'Invalid {name}')
    text = str(value).strip()
    if (
        not text
        or '..' in text
        or any(
            ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in {'/', '\\', '?', '#'}
            for ch in text
        )
    ):
        raise ValueError(f'Invalid {name}')
    return text


def _validate_bearer_token(token: Any) -> str:
    if not isinstance(token, str):
        raise ValueError('Invalid access_token')
    stripped = token.strip()
    if not stripped or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in stripped):
        raise ValueError('Invalid access_token')
    return stripped


class IbWebRequestData(Feed):
    """Direct IB Client Portal request feed."""

    def __init__(self, data_queue: Any = None, **kwargs: Any) -> None:
        """Initialize direct IB Web feed and clean up base resources on failure."""
        super().__init__(data_queue)
        self._http: HttpClient | None = None
        try:
            self.data_queue = data_queue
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
            self.exchange_name = 'IB_WEB'
            self.base_url = _normalize_http_base_url(
                str(auth_settings.get('base_url') or 'https://localhost:5000')
            )
            raw_account_id = kwargs.get('account_id') or auth_settings.get('account_id')
            self.account_id = str(raw_account_id).strip() if raw_account_id else None
            raw_token = kwargs.get('access_token')
            self.access_token = (
                _validate_bearer_token(raw_token)
                if raw_token not in (None, '')
                else None
            )
            self.verify_ssl = bool(auth_settings.get('verify_ssl', True))
            self.proxies = kwargs.get('proxies')
            self.timeout = auth_settings.get('timeout', 10)
            self.asset_type = kwargs.get('asset_type', 'STK')
            self._params = IbWebExchangeDataStock()
            self._params.rest_url = self.base_url
            self.request_logger = get_logger('ib_web_feed')
            self._http = HttpClient(
                venue='IB_WEB',
                timeout=self.timeout,
                verify=self.verify_ssl,
                proxies=self.proxies,
            )
            self._authenticated = False
            self._session_lock = threading.Lock()
            self._last_session_check: float | None = None
            self._session_check_interval = 60.0
            self._subscribed_conids: set[int] = set()
            self._symbol_info_cache: dict[str, dict[str, Any]] = {}
            self._cookie_load_error: Exception | None = None
            self._last_connect_error: Exception | None = None
            self._cookies = kwargs.get('cookies')
            self._cookie_source = auth_settings.get('cookie_source')
            self._cookie_browser = auth_settings.get('cookie_browser', 'chrome')
            self._cookie_path = auth_settings.get('cookie_path', '/sso')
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
            if self._http is not None:
                self._http.close()
            super().disconnect()
            raise

    @classmethod
    def _capabilities(cls) -> set[Capability]:
        return {
            Capability.GET_TICK,
            Capability.GET_DEPTH,
            Capability.GET_KLINE,
            Capability.MAKE_ORDER,
            Capability.CANCEL_ORDER,
            Capability.CANCEL_ALL,
            Capability.QUERY_ORDER,
            Capability.QUERY_OPEN_ORDERS,
            Capability.GET_DEALS,
            Capability.GET_BALANCE,
            Capability.GET_ACCOUNT,
            Capability.GET_POSITION,
            Capability.BATCH_ORDER,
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
            token = _validate_bearer_token(self.access_token)
            headers['Authorization'] = f'Bearer {token}'
        return headers

    def _is_local_base_url(self) -> bool:
        host = (urlparse(self.base_url).hostname or '').lower()
        return host in {'localhost', '127.0.0.1', '::1'}

    def _alternate_local_base_url(self) -> str:
        parsed = urlparse(self.base_url)
        target_scheme = (
            'http' if (parsed.scheme or 'https').lower() == 'https' else 'https'
        )
        return parsed._replace(scheme=target_scheme).geturl().rstrip('/')

    def _rebuild_http_client(self) -> None:
        if self._http is not None:
            self._http.close()
        self._http = HttpClient(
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
        request_cookies = dict(kwargs.pop('cookies', {}) or {})
        if getattr(self, '_loaded_cookies', None):
            request_cookies = {**self._loaded_cookies, **request_cookies}
        base = str(self.base_url or '').rstrip('/')
        attempted_fallback = False
        while True:
            assert self._http is not None
            try:
                return self._http.request(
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
        """Return True when cookies have been loaded into this feed."""
        return bool(self._loaded_cookies)

    def get_last_connect_error(self) -> Exception | None:
        """Return the last connection or cookie-loading error."""
        return self._last_connect_error or self._cookie_load_error

    def _can_initialize_session(self) -> bool:
        return bool(self._allow_browser_login and self._username and self._password)

    def check_auth_status(self) -> Any:
        """Check Client Portal authentication status."""
        return self._post('/iserver/auth/status')

    def reauthenticate(self) -> Any:
        """Trigger Client Portal reauthentication."""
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
        if self._last_connect_error:
            self.request_logger.warning(
                'IB Web connect failed: %s',
                self._sanitize_exc(self._last_connect_error),
            )

    def disconnect(self) -> None:
        """Close both direct and inherited HTTP/async transport resources."""
        self._authenticated = False
        if getattr(self, '_http', None) is not None:
            self._http.close()
        super().disconnect()

    def is_connected(self) -> bool:
        """Return True when authenticated with Client Portal."""
        return self._authenticated

    def _ensure_session(self) -> None:
        now = time.monotonic()
        last_check = self._last_session_check
        if (
            self._authenticated
            and last_check is not None
            and (now - last_check) <= self._session_check_interval
        ):
            return
        with self._session_lock:
            now = time.monotonic()
            last_check = self._last_session_check
            if (
                self._authenticated
                and last_check is not None
                and (now - last_check) <= self._session_check_interval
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
        """Search stock contracts via /trsrv/stocks."""
        return self._get('/trsrv/stocks', params={'symbols': symbols})

    def search_contract(
        self, symbol: str, sec_type: str = 'STK', extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Search security definitions via /iserver/secdef/search."""
        return self._get(
            '/iserver/secdef/search', params={'symbol': symbol, 'secType': sec_type}
        )

    def resolve_conid(self, symbol: str, sec_type: str = 'STK') -> int | None:
        """Resolve IB contract ID case-insensitively with secdef fallback."""
        requested = str(symbol or '').strip()
        if not requested:
            return None
        normalized_sec = str(sec_type or getattr(self, 'asset_type', 'STK') or 'STK').strip().upper()
        if normalized_sec == 'STK':
            stock_contract = _first_stock_contract(requested, self.search_stocks(requested))
            stock_conid = _coerce_positive_conid(
                _first_mapping_value(stock_contract, 'conid', 'con_id', 'contract_id')
            )
            if stock_conid is not None:
                return stock_conid
        contract = _first_contract(self.search_contract(requested, normalized_sec))
        return _coerce_positive_conid(
            _first_mapping_value(contract, 'conid', 'con_id', 'contract_id')
        )

    def get_symbol_info(self, symbol: Any, asset_type: str | None = None) -> dict[str, Any]:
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

        conid = _first_mapping_value(contract, 'conid', 'con_id', 'contract_id')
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

        data = dict(contract)
        data.update(details)
        if conid not in (None, ''):
            data.setdefault('conid', conid)
        data.setdefault('symbol', requested)
        data.setdefault('secType', sec_type)
        multiplier = _coerce_optional_float(
            _first_mapping_value(
                data,
                'multiplier',
                'contractMultiplier',
                'contract_multiplier',
                'contractSize',
                'contract_size',
            )
        )
        if multiplier is None and sec_type == 'STK':
            multiplier = 1.0
        min_tick = _coerce_optional_float(
            _first_mapping_value(data, 'minTick', 'min_tick', 'tick_size', 'price_tick')
        )
        exchange = _first_mapping_text(data, 'exchange', 'listingExchange', 'validExchanges')
        local_symbol = _first_mapping_text(data, 'localSymbol', 'local_symbol', 'contractDesc')
        resolved_symbol = _first_mapping_text(data, 'symbol', 'ticker') or requested
        contract_type = _first_mapping_text(data, 'secType', 'sec_type') or sec_type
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
            'currency': _first_mapping_text(data, 'currency', 'Currency'),
            'price_tick': min_tick,
            'tick_size': min_tick,
            'multiplier': multiplier,
            'contract_multiplier': multiplier,
            'contract_size': multiplier,
            'last_trade_date': _first_mapping_value(
                data, 'lastTradingDay', 'lastTradeDateOrContractMonth', 'last_trade_date'
            ),
        }
        result = {name: value for name, value in spec.items() if value not in (None, '')}
        if result:
            aliases = (
                cache_key,
                f'{sec_type}:{str(conid).upper()}' if conid not in (None, '') else '',
                f'{sec_type}:{local_symbol.upper()}' if local_symbol else '',
            )
            for alias in aliases:
                if alias:
                    self._symbol_info_cache[alias] = dict(result)
        return result

    def get_tick(self, symbol: Any, extra_data: Any = None, **kwargs: Any) -> Any:
        """Fetch market data snapshot, skipping preflight sleep when fields are warm."""
        conid = self._resolve_conid_param(symbol, extra_data)
        raw_fields = kwargs.get('fields')
        if raw_fields is None:
            raw_fields = self._params.default_snapshot_fields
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
        return first_row

    def get_depth(
        self, symbol: Any, count: int = 5, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch top-of-book bid/ask quote snapshot."""
        call_kwargs = dict(kwargs)
        call_kwargs['fields'] = ['84', '85', '86', '88']
        return self.get_tick(symbol, extra_data=extra_data, **call_kwargs)

    def get_kline(
        self,
        symbol: Any,
        period: str,
        count: int = 100,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch historical OHLC bars with IBKR-valid bar width and lookback period."""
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
        return self._get('/iserver/marketdata/history', params=params)

    def _handle_order_reply(
        self,
        response: Any,
        *,
        auto_confirm: bool = True,
        max_replies: int = 5,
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
            reply_id = _validate_url_segment('reply_id', first['id'])
            if reply_id in seen_ids:
                break
            seen_ids.add(reply_id)
            current = self._post(
                f'/iserver/reply/{reply_id}', json_data={'confirmed': True}
            )
        return current

    def _get_account_id(self, extra_data: Any = None) -> str:
        if isinstance(extra_data, dict) and extra_data.get('account_id'):
            return _validate_url_segment('account_id', extra_data['account_id'])
        if getattr(self, 'account_id', None):
            return _validate_url_segment('account_id', self.account_id)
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
        conid = self._resolve_conid_param(symbol, extra_data)
        side, ib_order_type = self._parse_order_type(order_type, extra_data=extra_data)
        quantity = _coerce_positive_quantity(volume)
        raw_tif = (
            extra_data.get('tif', 'DAY')
            if isinstance(extra_data, dict) and extra_data.get('tif') not in (None, '')
            else 'DAY'
        )
        tif_str = str(raw_tif).strip()
        if not tif_str or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in tif_str):
            raise ValueError('Invalid tif')
        tif = self._params.tif_map.get(tif_str.lower(), tif_str.upper())

        order: dict[str, Any] = {
            'conid': conid,
            'side': side,
            'orderType': ib_order_type,
            'quantity': quantity,
            'tif': tif,
        }
        aux_raw = (
            extra_data.get('aux_price')
            if isinstance(extra_data, dict)
            else None
        )
        if ib_order_type == 'LMT':
            if price in (None, ''):
                raise ValueError('Limit order requires price')
            order['price'] = _coerce_finite_price('price', price)
        elif ib_order_type == 'STP_LMT':
            if price in (None, ''):
                raise ValueError('Stop-limit order requires price')
            if aux_raw in (None, ''):
                raise ValueError('Stop-limit order requires extra_data["aux_price"]')
            order['price'] = _coerce_finite_price('price', price)
            order['auxPrice'] = _coerce_finite_price('aux_price', aux_raw)
        elif ib_order_type == 'STP':
            has_price = price not in (None, '')
            has_aux = aux_raw not in (None, '')
            if not has_price and not has_aux:
                raise ValueError('Stop order requires price or extra_data["aux_price"]')
            if has_price:
                order['price'] = _coerce_finite_price('price', price)
            if has_aux:
                parsed_aux = _coerce_finite_price('aux_price', aux_raw)
                order['auxPrice'] = parsed_aux
                order.setdefault('price', parsed_aux)
        elif ib_order_type != 'MKT' and price not in (None, ''):
            order['price'] = _coerce_finite_price('price', price)

        if client_order_id is not None and client_order_id != '':
            coid = str(client_order_id).strip()
            if not coid or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in coid):
                raise ValueError('Invalid client_order_id')
            order['cOID'] = coid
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
        """Submit a validated single order to Client Portal."""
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
            f'/iserver/account/{account_id}/orders',
            json_data={'orders': [order]},
        )
        return self._handle_order_reply(response, auto_confirm=auto_confirm)

    def make_orders(
        self, orders: list[dict[str, Any]], extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Submit a validated batch of orders to Client Portal."""
        if not isinstance(orders, list) or not orders:
            raise ValueError('orders must be a non-empty list')
        account_id = self._get_account_id(extra_data)
        built_orders: list[dict[str, Any]] = []
        for spec in orders:
            if not isinstance(spec, dict):
                raise ValueError('Each batch order item must be a dict')
            item_extra = dict(extra_data) if isinstance(extra_data, dict) else {}
            if isinstance(spec.get('extra_data'), dict):
                item_extra.update(spec['extra_data'])
            for opt_key in ('tif', 'aux_price', 'conid', 'side'):
                if opt_key in spec and opt_key not in item_extra:
                    item_extra[opt_key] = spec[opt_key]
            built_orders.append(
                self._build_order_payload(
                    symbol=spec.get('symbol', spec.get('conid')),
                    volume=spec.get('volume', spec.get('quantity')),
                    price=spec.get('price'),
                    order_type=str(spec.get('order_type', spec.get('orderType', 'buy-limit'))),
                    client_order_id=spec.get('client_order_id', spec.get('cOID')),
                    extra_data=item_extra,
                )
            )
        auto_confirm = bool(
            extra_data.get('auto_confirm', True)
            if isinstance(extra_data, dict)
            else kwargs.get('auto_confirm', True)
        )
        response = self._post(
            f'/iserver/account/{account_id}/orders',
            json_data={'orders': built_orders},
        )
        return self._handle_order_reply(response, auto_confirm=auto_confirm)

    def batch_order(
        self, orders: list[dict[str, Any]], extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Alias for make_orders matching Capability.BATCH_ORDER."""
        return self.make_orders(orders, extra_data=extra_data, **kwargs)

    def query_order(
        self, symbol: Any, order_id: Any, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Query single order status via Client Portal."""
        safe_order_id = _validate_url_segment('order_id', order_id)
        return self._get(f'/iserver/account/order/status/{safe_order_id}')

    def cancel_order(
        self, symbol: Any, order_id: Any, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Cancel an existing order by order_id."""
        account_id = self._get_account_id(extra_data)
        safe_order_id = _validate_url_segment('order_id', order_id)
        return self._delete(f'/iserver/account/{account_id}/order/{safe_order_id}')

    def cancel_all(
        self, symbol: Any = None, extra_data: Any = None, **kwargs: Any
    ) -> list[Any]:
        """Cancel all active open orders (optionally filtered by symbol or conid)."""
        payload = self.get_open_orders(symbol=symbol, extra_data=extra_data, **kwargs)
        if isinstance(payload, dict):
            rows = payload.get('orders', [])
        elif isinstance(payload, list):
            rows = payload
        else:
            rows = []
        target_symbol = (
            str(symbol).strip().upper()
            if symbol not in (None, '', 'ALL')
            else None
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
            status = str(row.get('status', row.get('order_status', ''))).strip().lower()
            if status in terminal_statuses:
                continue
            if target_symbol is not None:
                row_conid = _coerce_positive_conid(row.get('conid'))
                row_sym = str(
                    row.get('ticker', row.get('symbol', row.get('localSymbol', '')))
                ).strip().upper()
                if target_conid is not None:
                    if row_conid != target_conid and row_sym != target_symbol:
                        continue
                elif row_sym != target_symbol:
                    continue
            oid = row.get('orderId', row.get('order_id'))
            if oid in (None, ''):
                continue
            results.append(self.cancel_order(symbol, oid, extra_data=extra_data))
        return results

    def get_open_orders(
        self, symbol: Any = None, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch active orders for the configured account."""
        params: dict[str, Any] = {'force': 'true'}
        account_override = (
            extra_data.get('account_id')
            if isinstance(extra_data, dict) and extra_data.get('account_id')
            else getattr(self, 'account_id', None)
        )
        if account_override:
            params['accountId'] = _validate_url_segment('account_id', account_override)
        if isinstance(extra_data, dict) and 'filters' in extra_data:
            params['filters'] = extra_data['filters']
        return self._get('/iserver/account/orders', params=params)

    def get_position(
        self, symbol: Any = None, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch portfolio positions without masking transport errors."""
        account_id = self._get_account_id(extra_data)
        raw_page_id = kwargs.get(
            'page_id',
            extra_data.get('page_id', 0) if isinstance(extra_data, dict) else 0,
        )
        if isinstance(raw_page_id, bool):
            raise ValueError('Invalid page_id')
        try:
            page_id = int(raw_page_id)
        except (TypeError, ValueError) as exc:
            raise ValueError(f'Invalid page_id: {raw_page_id!r}') from exc
        if page_id < 0:
            raise ValueError('Invalid page_id')
        positions = self._get(f'/portfolio/{account_id}/positions/{page_id}')
        if (
            symbol not in (None, '', 'ALL')
            and isinstance(positions, list)
        ):
            target = str(symbol).strip().upper()
            target_conid = _coerce_positive_conid(symbol)
            return [
                row
                for row in positions
                if isinstance(row, dict)
                and (
                    (target_conid is not None and _coerce_positive_conid(row.get('conid')) == target_conid)
                    or str(
                        row.get('ticker', row.get('symbol', row.get('contractDesc', '')))
                    ).strip().upper()
                    == target
                )
            ]
        return positions

    def get_account(
        self, symbol: str = 'ALL', extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch account summary."""
        return self._get(f'/iserver/account/{self._get_account_id(extra_data)}/summary')

    def get_balance(
        self, symbol: Any = None, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch balance summary."""
        return self._get(f'/iserver/account/{self._get_account_id(extra_data)}/summary')

    def get_deals(
        self,
        symbol: Any = None,
        count: int = 100,
        start_time: Any = None,
        end_time: Any = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch recent trade executions with optional days/accountId filters."""
        params: dict[str, Any] = {}
        account_override = (
            extra_data.get('account_id')
            if isinstance(extra_data, dict) and extra_data.get('account_id')
            else getattr(self, 'account_id', None)
        )
        if account_override:
            params['accountId'] = _validate_url_segment('account_id', account_override)
        days = kwargs.get(
            'days',
            extra_data.get('days') if isinstance(extra_data, dict) else None,
        )
        if days not in (None, ''):
            if isinstance(days, bool) or int(days) <= 0:
                raise ValueError('days must be a positive integer')
            params['days'] = str(int(days))
        return self._get('/iserver/account/trades', params=params or None)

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
        tokens = [
            tok
            for tok in re.split(r'[-_\s]+', order_type.strip().lower())
            if tok
        ]
        side: str | None = None
        if tokens and tokens[0] in {'buy', 'bot'}:
            side = 'BUY'
            type_tokens = tokens[1:]
        elif tokens and tokens[0] in {'sell', 'sld'}:
            side = 'SELL'
            type_tokens = tokens[1:]
        else:
            raw_side = (
                str(extra_data.get('side', '')).strip().upper()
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
            'moc': 'MOC',
            'loc': 'LOC',
        }
        ib_type = canonical_map.get(type_key) or self._params.order_type_map.get(
            type_key
        )
        if not ib_type:
            raise ValueError(f'Unsupported order_type: {order_type!r}')
        return side, ib_type


class IbWebRequestDataStock(IbWebRequestData):
    """Stock request feed for IB Web."""

    def __init__(self, data_queue: Any = None, **kwargs: Any) -> None:
        """Initialize stock feed."""
        super().__init__(data_queue, **kwargs)
        self.asset_type = kwargs.get('asset_type', 'STK')
        self._params = IbWebExchangeDataStock()
        self._params.rest_url = self.base_url


class IbWebRequestDataFuture(IbWebRequestData):
    """Futures request feed for IB Web."""

    def __init__(self, data_queue: Any = None, **kwargs: Any) -> None:
        """Initialize futures feed."""
        super().__init__(data_queue, **kwargs)
        self.asset_type = kwargs.get('asset_type', 'FUT')
        self._params = IbWebExchangeDataFuture()
        self._params.rest_url = self.base_url


def _coerce_positive_quantity(value: Any) -> int | float:
    if isinstance(value, bool) or value in (None, ''):
        raise ValueError('Order volume must be a positive number')
    try:
        parsed = float(str(value).replace(',', '').strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f'Invalid order volume: {value!r}') from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise ValueError('Order volume must be a positive finite number')
    if isinstance(value, int):
        return value
    return (
        int(parsed)
        if parsed.is_integer() and isinstance(value, str) and '.' not in value
        else parsed
    )


def _coerce_finite_price(name: str, value: Any) -> float:
    if isinstance(value, bool) or value in (None, ''):
        raise ValueError(f'Invalid {name}')
    try:
        parsed = float(str(value).replace(',', '').strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f'Invalid {name}: {value!r}') from exc
    if not math.isfinite(parsed):
        raise ValueError(f'{name} must be finite')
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
        if isinstance(nested, dict):
            return nested
        return value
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
        if not isinstance(entry, dict):
            continue
        contract = _first_contract(entry.get('contracts', entry))
        if contract:
            return contract
    return {}


def _first_mapping_value(payload: dict[str, Any], *names: str) -> Any:
    return next(
        (payload[name] for name in names if payload.get(name) not in (None, '')),
        None,
    )


def _first_mapping_text(payload: dict[str, Any], *names: str) -> str:
    value = _first_mapping_value(payload, *names)
    return str(value or '').strip()


def _coerce_optional_float(value: Any) -> float | None:
    if isinstance(value, bool) or value in (None, ''):
        return None
    try:
        parsed = float(str(value).replace(',', '').strip())
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _coerce_positive_conid(value: Any) -> int | None:
    if isinstance(value, bool) or value in (None, ''):
        return None
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _derive_ib_history_period(period: str, bar_size: str, count: int) -> str:
    raw = str(period or '').strip()
    bar = str(bar_size or '').strip()
    if raw == '1M' or bar == '1m':
        return f'{count}m' if count <= 12 else f'{math.ceil(count / 12)}y'
    lower_bar = bar.lower()
    match = re.fullmatch(r'(\d+)\s*(s|min|h|d|w|m)', lower_bar)
    if not match:
        return '1d'
    amount = max(1, int(match.group(1)))
    unit = match.group(2)
    if unit == 's':
        minutes = max(1, math.ceil((count * amount) / 60))
        return f'{minutes}min' if minutes < 60 else f'{max(1, math.ceil(minutes / 390))}d'
    if unit == 'min':
        total_min = count * amount
        days = max(1, math.ceil(total_min / 390))
        if days <= 30:
            return f'{days}d'
        if days <= 365:
            return f'{math.ceil(days / 30)}m'
        return f'{math.ceil(days / 365)}y'
    if unit == 'h':
        total_hours = count * amount
        days = max(1, math.ceil(total_hours / 6.5))
        if days <= 30:
            return f'{days}d'
        if days <= 365:
            return f'{math.ceil(days / 30)}m'
        return f'{math.ceil(days / 365)}y'
    if unit == 'd':
        total_days = count * amount
        if total_days <= 30:
            return f'{total_days}d'
        if total_days <= 252:
            return f'{min(12, math.ceil(total_days / 21))}m'
        return f'{math.ceil(total_days / 252)}y'
    if unit == 'w':
        total_weeks = count * amount
        return f'{total_weeks}w' if total_weeks <= 52 else f'{math.ceil(total_weeks / 52)}y'
    return '1d'

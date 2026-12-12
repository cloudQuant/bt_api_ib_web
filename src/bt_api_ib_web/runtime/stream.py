"""Direct Client Portal WebSocket market and account streams built on bt_api_base."""
from __future__ import annotations

import contextlib
import json
import threading
from abc import abstractmethod
from typing import Any
from urllib.parse import urlparse

from bt_api_base.feeds.http_client import HttpClient
from bt_api_base.feeds.transport_safety import sanitize_text
from bt_api_base.logging_factory import get_logger

from bt_api_ib_web.exchange_data import validate_url_segment
from bt_api_ib_web.runtime.base_stream import BaseDataStream, ConnectionState
from bt_api_ib_web.runtime.feed import (
    _coerce_positive_conid,
    _validate_bearer_token,
)


def _is_local_base_url(base_url: str) -> bool:
    host = (urlparse(str(base_url or '')).hostname or '').lower()
    return host in {'localhost', '127.0.0.1', '::1'}


def _normalize_ws_message(message: Any) -> str:
    if isinstance(message, (bytes, bytearray)):
        return bytes(message).decode('utf-8', errors='replace')
    return str(message)


def _build_ws_endpoint(base_url: str) -> str:
    raw = str(base_url or '').strip().rstrip('/') or 'https://localhost:5000'
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme not in {'http', 'https', 'ws', 'wss'} or not parsed.netloc:
        raise ValueError(f'Invalid WebSocket base_url: {base_url!r}')
    ws_scheme = 'wss' if scheme in {'https', 'wss'} else 'ws'
    normalized = parsed._replace(scheme=ws_scheme).geturl().rstrip('/')
    path = parsed.path.rstrip('/')
    if path.endswith('/ws'):
        return normalized
    if path.endswith('/v1/api'):
        return f'{normalized}/ws'
    return f'{normalized}/v1/api/ws'


def _build_ws_handshake_kwargs(
    cookies: dict[str, str] | None, access_token: str | None
) -> dict[str, Any]:
    ws_kwargs: dict[str, Any] = {}
    if cookies:
        ws_kwargs['cookie'] = HttpClient._build_cookie_header(cookies)
    if access_token not in (None, ''):
        ws_kwargs['header'] = [
            f'Authorization: Bearer {_validate_bearer_token(access_token)}'
        ]
    return ws_kwargs


def _validate_session_id(session_id: Any) -> str:
    text = str(session_id or '').strip()
    if not text or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in text):
        raise ValueError('Invalid session_id')
    return text


def _parse_market_target(conid: Any, exchange: str | None = None) -> tuple[int, str]:
    raw_exch = str(exchange).strip() if exchange not in (None, '') else ''
    if isinstance(conid, str) and '@' in conid:
        left, right = conid.split('@', 1)
        parsed = _coerce_positive_conid(left.strip())
        if parsed is None:
            raise ValueError(f'Invalid conid for market data subscription: {conid!r}')
        exch = validate_url_segment('exchange', raw_exch or right.strip())
        return parsed, f'{parsed}@{exch}'
    parsed = _coerce_positive_conid(conid)
    if parsed is None:
        raise ValueError(f'Invalid conid for market data subscription: {conid!r}')
    if raw_exch:
        exch = validate_url_segment('exchange', raw_exch)
        return parsed, f'{parsed}@{exch}'
    return parsed, str(parsed)


class _IbWebWsStreamBase(BaseDataStream):
    """Shared WebSocket transport, heartbeat, and reconnect lifecycle on BaseDataStream."""

    def __init__(self, data_queue: Any = None, **kwargs: Any) -> None:
        super().__init__(data_queue, **kwargs)
        self.logger = get_logger('ib_web_stream')
        self._stop_event = threading.Event()
        self.base_url = str(kwargs.get('base_url', 'https://localhost:5000')).strip()
        self.verify_ssl = bool(kwargs.get('verify_ssl', True))
        raw_ca = kwargs.get('ca_file')
        self.ca_file: str | None = str(raw_ca).strip() if raw_ca not in (None, '') else None
        self.allow_insecure_remote_tls = bool(
            kwargs.get('allow_insecure_remote_tls', False)
        )
        self.cookies: dict[str, str] | None = kwargs.get('cookies')
        self.access_token: str | None = kwargs.get('access_token')
        raw_session = kwargs.get('session_id')
        self.session_id: str | None = (
            _validate_session_id(raw_session)
            if raw_session not in (None, '')
            else None
        )
        self.topics: list[dict[str, Any]] = list(kwargs.get('topics', []) or [])
        self._ws: Any = None
        self._heartbeat_interval = float(kwargs.get('heartbeat_interval', 30))
        self._heartbeat_thread: threading.Thread | None = None
        self._ws_thread: threading.Thread | None = None
        self._initial_reconnect_delay = float(kwargs.get('reconnect_delay', 5))
        self._reconnect_delay = self._initial_reconnect_delay
        self._max_reconnect_delay = float(kwargs.get('max_reconnect_delay', 60))

    def _build_ws_ssl_options(self) -> dict[str, Any]:
        """Build WebSocket SSL options; never disable cert verification on non-loopback endpoints unless explicitly overridden (CR29-08)."""
        import ssl

        if self.ca_file:
            return {
                'cert_reqs': ssl.CERT_REQUIRED,
                'check_hostname': True,
                'ca_certs': self.ca_file,
            }
        if not self.verify_ssl:
            if _is_local_base_url(self.base_url):
                return {'cert_reqs': ssl.CERT_NONE, 'check_hostname': False}
            if self.allow_insecure_remote_tls:
                self.logger.warning(
                    'Insecure remote TLS explicitly enabled for IB WebSocket: %s',
                    sanitize_text(self.base_url),
                )
                return {'cert_reqs': ssl.CERT_NONE, 'check_hostname': False}
            self.logger.warning(
                'Refusing verify_ssl=False on non-loopback IB WebSocket %s; enforcing CERT_REQUIRED',
                sanitize_text(self.base_url),
            )
            return {'cert_reqs': ssl.CERT_REQUIRED, 'check_hostname': True}
        return {}

    def _build_ws_url(self) -> str:
        return _build_ws_endpoint(self.base_url)

    def _is_stale_ws(self, ws: Any) -> bool:
        return ws is not None and self._ws is not None and ws is not self._ws

    def start(self) -> None:
        self._stop_event.clear()
        super().start()

    def stop(self) -> None:
        self._stop_event.set()
        super().stop()

    def wait_connected(self, timeout: float = 30.0, interval: float = 0.5) -> bool:
        step = (
            float(interval)
            if not isinstance(interval, bool)
            and isinstance(interval, (int, float))
            and interval > 0
            else 0.05
        )
        return super().wait_connected(timeout=timeout, interval=step)

    def connect(self) -> None:
        """Connect to IB Client Portal WebSocket endpoint."""
        try:
            import websocket
        except ImportError:
            raise ImportError(
                'websocket-client required. Install: pip install websocket-client'
            ) from None
        ws_url = self._build_ws_url()
        handshake_kwargs = _build_ws_handshake_kwargs(self.cookies, self.access_token)
        prev_ws = self._ws
        self._stop_event.clear()
        self._running = True
        self.state = ConnectionState.CONNECTING
        ssl_opts = self._build_ws_ssl_options()
        ws_app = websocket.WebSocketApp(
            ws_url,
            on_open=self._on_open,
            on_message=self._on_message,
            on_error=self._on_error,
            on_close=self._on_close,
            **handshake_kwargs,
        )
        self._ws = ws_app
        if prev_ws is not None and prev_ws is not ws_app:
            with contextlib.suppress(Exception):
                prev_ws.close()
        self._ws_thread = threading.Thread(
            target=ws_app.run_forever,
            kwargs={
                **({'sslopt': ssl_opts} if ssl_opts else {}),
                **(
                    {'http_no_proxy': ['localhost', '127.0.0.1', '::1']}
                    if _is_local_base_url(self.base_url)
                    else {}
                ),
            },
            daemon=True,
        )
        self._ws_thread.start()

    def disconnect(self) -> None:
        """Close active WebSocket and stop background loops."""
        self._running = False
        self._stop_event.set()
        ws = self._ws
        self._ws = None
        if ws is not None:
            with contextlib.suppress(Exception):
                ws.close()
        self.state = ConnectionState.DISCONNECTED

    def _send_ws(self, msg: str) -> None:
        ws = self._ws
        if ws is not None and self._running:
            try:
                ws.send(msg)
            except Exception as exc:
                self.logger.warning('WS send failed: %s', sanitize_text(exc))

    @abstractmethod
    def _replay_subscriptions(self) -> None: ...

    @abstractmethod
    def _process_message(self, data: Any) -> None: ...

    def _on_open(self, ws: Any) -> None:
        if self._is_stale_ws(ws):
            return
        self._reconnect_delay = self._initial_reconnect_delay
        self.state = ConnectionState.CONNECTED
        if self.session_id:
            self._send_ws(json.dumps({'session': self.session_id}))
        self._start_heartbeat(ws or self._ws)
        self._replay_subscriptions()

    def _on_message(self, ws: Any, message: Any) -> None:
        if self._is_stale_ws(ws):
            return
        try:
            text = _normalize_ws_message(message).lstrip()
            if text.startswith(('{', '[')):
                self._process_message(json.loads(text))
        except json.JSONDecodeError:
            return
        except Exception as exc:
            self.logger.warning('WS message processing error: %s', sanitize_text(exc))

    def _on_error(self, ws: Any, error: Any) -> None:
        if self._is_stale_ws(ws):
            return
        self.logger.warning('IB WebSocket error: %s', sanitize_text(error))
        self.state = ConnectionState.ERROR

    def _on_close(self, ws: Any, close_status_code: Any, close_msg: Any) -> None:
        if self._is_stale_ws(ws):
            return
        self.state = ConnectionState.DISCONNECTED
        if self._running and not self._stop_event.is_set():
            delay = self._reconnect_delay
            self._reconnect_delay = min(
                self._reconnect_delay * 2, self._max_reconnect_delay
            )
            if self._stop_event.wait(delay) or not self._running:
                return
            try:
                self.connect()
            except Exception as exc:
                self.logger.warning('Reconnect failed: %s', sanitize_text(exc))

    def _start_heartbeat(self, target_ws: Any = None) -> None:
        bound_ws = target_ws if target_ws is not None else self._ws

        def heartbeat_loop() -> None:
            while self._running and bound_ws is not None and self._ws is bound_ws:
                try:
                    bound_ws.send('tic')
                except Exception:
                    break
                if self._stop_event.wait(self._heartbeat_interval):
                    break

        self._heartbeat_thread = threading.Thread(target=heartbeat_loop, daemon=True)
        self._heartbeat_thread.start()

    def _run_loop(self) -> None:
        self.connect()
        while self._running and not self._stop_event.wait(1.0):
            pass


class IbWebDataStream(_IbWebWsStreamBase):
    """Direct market data, book depth, and historical bar WebSocket stream for IBKR."""

    def __init__(self, data_queue: Any = None, **kwargs: Any) -> None:
        super().__init__(data_queue, **kwargs)
        self._subscribed_conids: set[int] = set()
        self._subscribed_fields: dict[str, list[str]] = {}
        self._subscribed_depth: dict[str, tuple[str, int, str | None]] = {}
        self._subscribed_history: dict[str, tuple[int, dict[str, Any]]] = {}

    def subscribe_topics(self, topics: list[dict[str, Any]]) -> None:
        """Subscribe to market_data, book_depth, or historical_bars topics."""
        for topic in topics:
            if not isinstance(topic, dict):
                continue
            kind = str(topic.get('topic', '')).strip()
            if kind == 'market_data' and topic.get('conid') is not None:
                fields = [
                    str(f).strip()
                    for f in (topic.get('fields') or ['31', '84', '85', '86', '88'])
                    if str(f).strip()
                ]
                self._subscribe_market_data(
                    topic['conid'], fields, exchange=topic.get('exchange')
                )
            elif (
                kind == 'book_depth'
                and topic.get('account_id')
                and topic.get('conid') is not None
            ):
                self.subscribe_book_depth(
                    topic['account_id'],
                    topic['conid'],
                    exchange=topic.get('exchange'),
                )
            elif kind == 'historical_bars' and topic.get('conid') is not None:
                self.subscribe_historical_bars(
                    topic['conid'],
                    period=str(topic.get('period', '1d')),
                    bar=str(topic.get('bar', '1min')),
                    exchange=topic.get('exchange'),
                    outside_rth=topic.get('outside_rth'),
                    source=topic.get('source'),
                    bar_format=topic.get('format'),
                )

    def subscribe_market_data(
        self,
        conid: Any,
        fields: list[str] | None = None,
        exchange: str | None = None,
    ) -> None:
        """Public market data subscription helper (`smd+{conid[@EXCH]}+{json}`)."""
        self._subscribe_market_data(conid, fields=fields, exchange=exchange)

    def _subscribe_market_data(
        self,
        conid: Any,
        fields: list[str] | None = None,
        exchange: str | None = None,
    ) -> None:
        parsed_conid, target = _parse_market_target(conid, exchange=exchange)
        clean_fields = [
            str(item).strip()
            for item in (fields or ['31', '84', '85', '86', '88'])
            if str(item).strip()
        ]
        self._subscribed_conids.add(parsed_conid)
        self._subscribed_fields[target] = clean_fields
        self._send_ws(f'smd+{target}+{json.dumps({"fields": clean_fields})}')

    def unsubscribe_market_data(
        self, conid: Any, exchange: str | None = None
    ) -> None:
        """Unsubscribe from streaming market data (`umd+{conid[@EXCH]}+{}`)."""
        parsed_conid, target = _parse_market_target(conid, exchange=exchange)
        self._subscribed_fields.pop(target, None)
        still_present = any(
            key == str(parsed_conid) or key.startswith(f'{parsed_conid}@')
            for key in self._subscribed_fields
        )
        if not still_present:
            self._subscribed_conids.discard(parsed_conid)
        self.topics = [
            t
            for t in self.topics
            if not (
                isinstance(t, dict)
                and t.get('topic') == 'market_data'
                and _parse_market_target(t.get('conid'), t.get('exchange'))[1]
                == target
            )
        ]
        self._send_ws(f'umd+{target}+{{}}')

    def subscribe_book_depth(
        self,
        account_id: str,
        conid: Any,
        exchange: str | None = None,
    ) -> None:
        """Subscribe to Level II / deep book updates (`sbd+{acctId}+{conId}[+{exchange}]`)."""
        safe_acct = validate_url_segment('account_id', account_id)
        parsed_conid = _coerce_positive_conid(conid)
        if parsed_conid is None:
            raise ValueError(f'Invalid conid for book depth subscription: {conid!r}')
        clean_exch = (
            validate_url_segment('exchange', exchange)
            if exchange not in (None, '')
            else None
        )
        self._subscribed_depth[safe_acct] = (safe_acct, parsed_conid, clean_exch)
        if clean_exch:
            self._send_ws(f'sbd+{safe_acct}+{parsed_conid}+{clean_exch}')
        else:
            self._send_ws(f'sbd+{safe_acct}+{parsed_conid}')

    def unsubscribe_book_depth(self, account_id: str) -> None:
        """Unsubscribe from deep book updates (`ubd+{acctId}`)."""
        safe_acct = validate_url_segment('account_id', account_id)
        self._subscribed_depth.pop(safe_acct, None)
        self.topics = [
            t
            for t in self.topics
            if not (
                isinstance(t, dict)
                and t.get('topic') == 'book_depth'
                and str(t.get('account_id', '')).strip() == safe_acct
            )
        ]
        self._send_ws(f'ubd+{safe_acct}')

    def subscribe_historical_bars(
        self,
        conid: Any,
        period: str = '1d',
        bar: str = '1min',
        exchange: str | None = None,
        outside_rth: bool | None = None,
        source: str | None = None,
        bar_format: str | None = None,
    ) -> None:
        """Subscribe to streaming historical bars (`smh+{conId}+{json_params}`)."""
        parsed_conid = _coerce_positive_conid(conid)
        if parsed_conid is None:
            raise ValueError(f'Invalid conid for historical bars: {conid!r}')
        clean_period = str(period or '').strip()
        clean_bar = str(bar or '').strip()
        if not clean_period or not clean_bar:
            raise ValueError('period and bar are required for historical bars')
        params: dict[str, Any] = {'period': clean_period, 'bar': clean_bar}
        if exchange not in (None, ''):
            params['exchange'] = validate_url_segment('exchange', exchange)
        if outside_rth is not None:
            params['outsideRth'] = bool(outside_rth)
        if source not in (None, ''):
            params['source'] = str(source).strip()
        if bar_format not in (None, ''):
            params['format'] = str(bar_format).strip()
        key = f'{parsed_conid}:{clean_period}:{clean_bar}:{params.get("exchange", "")}'
        self._subscribed_history[key] = (parsed_conid, params)
        self._send_ws(f'smh+{parsed_conid}+{json.dumps(params)}')

    def unsubscribe_historical_bars(
        self, server_id: str, conid: Any = None
    ) -> None:
        """Unsubscribe from streaming historical bars (`umh+{serverId}`)."""
        safe_sid = validate_url_segment('server_id', server_id)
        if conid is not None:
            parsed_conid = _coerce_positive_conid(conid)
            if parsed_conid is not None:
                for key in [
                    k
                    for k, (cid, _) in self._subscribed_history.items()
                    if cid == parsed_conid
                ]:
                    self._subscribed_history.pop(key, None)
        self._send_ws(f'umh+{safe_sid}')

    def _replay_subscriptions(self) -> None:
        replayed_md_targets: set[str] = set()
        replayed_depth_accts: set[str] = set()
        replayed_hist_keys: set[str] = set()
        if self.topics:
            for topic in self.topics:
                if not isinstance(topic, dict):
                    continue
                kind = topic.get('topic')
                if kind == 'market_data' and topic.get('conid') is not None:
                    with contextlib.suppress(ValueError):
                        replayed_md_targets.add(
                            _parse_market_target(
                                topic['conid'], topic.get('exchange')
                            )[1]
                        )
                elif kind == 'book_depth' and topic.get('account_id'):
                    with contextlib.suppress(ValueError):
                        replayed_depth_accts.add(
                            validate_url_segment('account_id', topic['account_id'])
                        )
                elif kind == 'historical_bars' and topic.get('conid') is not None:
                    cid = _coerce_positive_conid(topic['conid'])
                    if cid is not None:
                        exch = str(topic.get('exchange') or '').strip()
                        replayed_hist_keys.add(
                            f"{cid}:{topic.get('period', '1d')}:{topic.get('bar', '1min')}:{exch}"
                        )
            self.subscribe_topics(self.topics)
        for target, fields in list(self._subscribed_fields.items()):
            if target not in replayed_md_targets:
                self._subscribe_market_data(target, fields)
        for acct, (_, cid, exch) in list(self._subscribed_depth.items()):
            if acct not in replayed_depth_accts:
                self.subscribe_book_depth(acct, cid, exchange=exch)
        for key, (cid, params) in list(self._subscribed_history.items()):
            if key not in replayed_hist_keys:
                self.subscribe_historical_bars(
                    cid,
                    period=params['period'],
                    bar=params['bar'],
                    exchange=params.get('exchange'),
                    outside_rth=params.get('outsideRth'),
                    source=params.get('source'),
                    bar_format=params.get('format'),
                )

    def _process_message(self, data: Any) -> None:
        if isinstance(data, list):
            for item in data:
                self._process_message(item)
            return
        if not isinstance(data, dict):
            return
        topic = str(data.get('topic', ''))
        if topic.startswith('sbd'):
            payload_type = 'book_depth'
        elif topic.startswith('smh'):
            payload_type = 'historical_bar'
        elif 'conid' in data or 'conidEx' in data or topic.startswith('smd'):
            payload_type = 'market_data'
        elif topic.startswith('sor'):
            payload_type = 'order_update'
        elif topic.startswith('spl'):
            payload_type = 'pnl_update'
        elif topic.startswith('str'):
            payload_type = 'trade_update'
        elif topic.startswith('sacct') or topic == 'act':
            payload_type = 'account_update'
        elif topic == 'sts':
            payload_type = 'auth_status'
        elif topic == 'ntf':
            payload_type = 'notification'
        elif topic == 'blt':
            payload_type = 'bulletin'
        else:
            payload_type = 'system'
        self.push_data({'type': payload_type, 'exchange': 'IB_WEB', 'data': data})


class IbWebAccountStream(_IbWebWsStreamBase):
    """Direct account/orders/PnL/trades WebSocket stream for IB Client Portal."""

    def __init__(self, data_queue: Any = None, **kwargs: Any) -> None:
        super().__init__(data_queue, **kwargs)
        raw_acct = kwargs.get('account_id')
        self.account_id = (
            validate_url_segment('account_id', raw_acct)
            if raw_acct not in (None, '')
            else None
        )
        self._subscribed_topic_names: list[str] = []
        self._topic_options: dict[str, dict[str, Any]] = {}

    def subscribe_topics(self, topics: list[dict[str, Any]]) -> None:
        """Subscribe to account/order/pnl/trade topics and record for reconnects."""
        for topic in topics:
            if not isinstance(topic, dict):
                continue
            topic_type = str(topic.get('topic', '')).strip()
            if topic_type not in {'account', 'order', 'pnl', 'trade'}:
                continue
            opts = self._extract_topic_options(topic_type, topic)
            if opts:
                self._topic_options[topic_type] = opts
            elif topic_type not in self._topic_options:
                self._topic_options[topic_type] = {}
            if topic_type not in self._subscribed_topic_names:
                self._subscribed_topic_names.append(topic_type)
            self._send_topic(topic_type, self._topic_options.get(topic_type))

    @staticmethod
    def _extract_topic_options(
        topic_type: str, topic: dict[str, Any]
    ) -> dict[str, Any]:
        opts: dict[str, Any] = {}
        if topic_type == 'order' and topic.get('filters') is not None:
            opts['filters'] = list(topic['filters'])
        elif topic_type == 'trade':
            if topic.get('realtime_updates_only') is not None:
                opts['realtimeUpdatesOnly'] = bool(topic['realtime_updates_only'])
            elif topic.get('realtimeUpdatesOnly') is not None:
                opts['realtimeUpdatesOnly'] = bool(topic['realtimeUpdatesOnly'])
            if topic.get('days') is not None:
                opts['days'] = int(topic['days'])
        return opts

    def _send_topic(
        self, topic_type: str, options: dict[str, Any] | None = None
    ) -> None:
        opts = options or {}
        if topic_type == 'account':
            self._send_ws('sacct')
        elif topic_type == 'order':
            if opts:
                self._send_ws(f'sor+{json.dumps(opts)}')
            else:
                self._send_ws('sor')
        elif topic_type == 'pnl':
            if self.account_id:
                safe_acct = validate_url_segment('account_id', self.account_id)
                self._send_ws(f'spl+{safe_acct}')
            else:
                self._send_ws('spl')
        elif topic_type == 'trade':
            if opts:
                self._send_ws(f'str+{json.dumps(opts)}')
            else:
                self._send_ws('str')

    def unsubscribe_orders(self) -> None:
        """Unsubscribe from live orders (`uor+{}`)."""
        self._remove_topic_subscription('order')
        self._send_ws('uor+{}')

    def unsubscribe_pnl(self) -> None:
        """Unsubscribe from PnL updates (`upl+{}`)."""
        self._remove_topic_subscription('pnl')
        self._send_ws('upl+{}')

    def unsubscribe_trades(self) -> None:
        """Unsubscribe from execution/trade updates (`utr`)."""
        self._remove_topic_subscription('trade')
        self._send_ws('utr')

    def unsubscribe_topics(self, topic_types: list[str]) -> None:
        """Unsubscribe from one or more account topics (`order`, `pnl`, `trade`)."""
        for raw in topic_types:
            name = str(raw or '').strip().lower()
            if name == 'order':
                self.unsubscribe_orders()
            elif name == 'pnl':
                self.unsubscribe_pnl()
            elif name == 'trade':
                self.unsubscribe_trades()

    def _remove_topic_subscription(self, topic_type: str) -> None:
        if topic_type in self._subscribed_topic_names:
            self._subscribed_topic_names.remove(topic_type)
        self._topic_options.pop(topic_type, None)
        self.topics = [
            t
            for t in self.topics
            if not (isinstance(t, dict) and str(t.get('topic', '')).strip() == topic_type)
        ]

    def _replay_subscriptions(self) -> None:
        initial_names: set[str] = set()
        if self.topics:
            for item in self.topics:
                if isinstance(item, dict) and item.get('topic'):
                    initial_names.add(str(item['topic']).strip())
            self.subscribe_topics(self.topics)
        for topic_name in list(self._subscribed_topic_names):
            if topic_name not in initial_names:
                self._send_topic(topic_name, self._topic_options.get(topic_name))

    def _process_message(self, data: Any) -> None:
        if isinstance(data, list):
            for item in data:
                self._process_message(item)
            return
        if not isinstance(data, dict):
            return
        topic = str(data.get('topic', ''))
        if topic.startswith('spl'):
            payload_type = 'pnl_update'
        elif topic.startswith('sor'):
            payload_type = 'order_update'
        elif topic.startswith('sacct') or topic == 'act' or 'accountId' in data:
            payload_type = 'account_update'
        elif topic.startswith('str'):
            payload_type = 'trade_update'
        elif topic == 'sts':
            payload_type = 'auth_status'
        elif topic == 'ntf':
            payload_type = 'notification'
        elif topic == 'blt':
            payload_type = 'bulletin'
        else:
            payload_type = 'account_system'
        self.push_data({'type': payload_type, 'exchange': 'IB_WEB', 'data': data})

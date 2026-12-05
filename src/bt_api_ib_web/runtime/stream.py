"""Direct Client Portal WebSocket market and account streams."""
from __future__ import annotations

import contextlib
import json
import threading
from typing import Any
from urllib.parse import urlparse

from bt_api_base.feeds.http_client import HttpClient
from bt_api_base.feeds.transport_safety import sanitize_text

from bt_api_ib_web.runtime.base_stream import BaseDataStream, ConnectionState
from bt_api_ib_web.runtime.feed import (
    _coerce_positive_conid,
    _validate_bearer_token,
    _validate_url_segment,
)


def _is_local_base_url(base_url: str) -> bool:
    host = (urlparse(str(base_url or '')).hostname or '').lower()
    return host in {'localhost', '127.0.0.1', '::1'}


def _normalize_ws_message(message: Any) -> str:
    if isinstance(message, (bytes, bytearray)):
        return bytes(message).decode('utf-8', errors='replace')
    return str(message)


def _build_ws_endpoint(base_url: str) -> str:
    raw = str(base_url or '').strip().rstrip('/')
    if not raw:
        raw = 'https://localhost:5000'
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
        token = _validate_bearer_token(access_token)
        ws_kwargs['header'] = [f'Authorization: Bearer {token}']
    return ws_kwargs


class IbWebDataStream(BaseDataStream):
    """Direct market data WebSocket stream for IB Client Portal."""

    def __init__(self, data_queue: Any = None, **kwargs: Any) -> None:
        """Initialize market data WebSocket stream."""
        super().__init__(data_queue, **kwargs)
        self.base_url = str(kwargs.get('base_url', 'https://localhost:5000')).strip()
        self.verify_ssl = bool(kwargs.get('verify_ssl', True))
        self.cookies: dict[str, str] | None = kwargs.get('cookies')
        self.access_token: str | None = kwargs.get('access_token')
        self.topics: list[dict[str, Any]] = list(kwargs.get('topics', []) or [])
        self._ws: Any = None
        self._heartbeat_interval = float(kwargs.get('heartbeat_interval', 30))
        self._heartbeat_thread: threading.Thread | None = None
        self._ws_thread: threading.Thread | None = None
        self._initial_reconnect_delay = float(kwargs.get('reconnect_delay', 5))
        self._reconnect_delay = self._initial_reconnect_delay
        self._max_reconnect_delay = float(kwargs.get('max_reconnect_delay', 60))
        self._subscribed_conids: set[int] = set()
        self._subscribed_fields: dict[int, list[str]] = {}

    def _build_ws_url(self) -> str:
        return _build_ws_endpoint(self.base_url)

    def _is_stale_ws(self, ws: Any) -> bool:
        return ws is not None and self._ws is not None and ws is not self._ws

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
        ssl_opts: dict[str, Any] = {}
        if not self.verify_ssl:
            import ssl

            ssl_opts = {'cert_reqs': ssl.CERT_NONE, 'check_hostname': False}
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

    def subscribe_topics(self, topics: list[dict[str, Any]]) -> None:
        """Subscribe to market_data topics and remember them across reconnects."""
        for topic in topics:
            if not isinstance(topic, dict):
                continue
            if topic.get('topic') == 'market_data' and topic.get('conid') is not None:
                fields = [
                    str(f).strip()
                    for f in (topic.get('fields') or ['31', '84', '85', '86', '88'])
                    if str(f).strip()
                ]
                self._subscribe_market_data(topic['conid'], fields)

    def _subscribe_market_data(
        self, conid: Any, fields: list[str] | None = None
    ) -> None:
        parsed_conid = _coerce_positive_conid(conid)
        if parsed_conid is None:
            raise ValueError(f'Invalid conid for market data subscription: {conid!r}')
        clean_fields = [
            str(item).strip()
            for item in (fields or ['31', '84', '85', '86', '88'])
            if str(item).strip()
        ]
        self._subscribed_conids.add(parsed_conid)
        self._subscribed_fields[parsed_conid] = clean_fields
        payload = json.dumps({'fields': clean_fields})
        msg = f'smd+{parsed_conid}+{payload}'
        ws = self._ws
        if ws is not None and self._running:
            try:
                ws.send(msg)
            except Exception as exc:
                self.logger.warning(
                    'Subscribe failed for conid=%s: %s',
                    parsed_conid,
                    sanitize_text(exc),
                )

    def _on_open(self, ws: Any) -> None:
        if self._is_stale_ws(ws):
            return
        self._reconnect_delay = self._initial_reconnect_delay
        self.state = ConnectionState.CONNECTED
        self._start_heartbeat(ws or self._ws)
        replayed_conids: set[int] = set()
        if self.topics:
            for topic in self.topics:
                if isinstance(topic, dict) and topic.get('topic') == 'market_data':
                    cid = _coerce_positive_conid(topic.get('conid'))
                    if cid is not None:
                        replayed_conids.add(cid)
            self.subscribe_topics(self.topics)
        for conid, fields in list(self._subscribed_fields.items()):
            if conid not in replayed_conids:
                self._subscribe_market_data(conid, fields)

    def _on_message(self, ws: Any, message: Any) -> None:
        if self._is_stale_ws(ws):
            return
        try:
            text = _normalize_ws_message(message).lstrip()
            if text.startswith('{') or text.startswith('['):
                self._process_message(json.loads(text))
        except json.JSONDecodeError:
            return
        except Exception as exc:
            self.logger.warning(
                'WS message processing error: %s', sanitize_text(exc)
            )

    def _process_message(self, data: Any) -> None:
        if isinstance(data, list):
            for item in data:
                self._process_message(item)
            return
        if not isinstance(data, dict):
            return
        topic = str(data.get('topic', ''))
        if 'conid' in data or 'conidEx' in data or topic.startswith('smd'):
            self.push_data({'type': 'market_data', 'exchange': 'IB_WEB', 'data': data})
        elif topic.startswith('sor'):
            self.push_data({'type': 'order_update', 'exchange': 'IB_WEB', 'data': data})
        elif topic.startswith('spl'):
            self.push_data({'type': 'pnl_update', 'exchange': 'IB_WEB', 'data': data})
        elif topic.startswith('str'):
            self.push_data({'type': 'trade_update', 'exchange': 'IB_WEB', 'data': data})
        elif topic.startswith('sacct'):
            self.push_data(
                {'type': 'account_update', 'exchange': 'IB_WEB', 'data': data}
            )
        else:
            self.push_data({'type': 'system', 'exchange': 'IB_WEB', 'data': data})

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


class IbWebAccountStream(BaseDataStream):
    """Direct account/orders/PnL/trades WebSocket stream for IB Client Portal."""

    def __init__(self, data_queue: Any = None, **kwargs: Any) -> None:
        """Initialize account WebSocket stream."""
        super().__init__(data_queue, **kwargs)
        self.base_url = str(kwargs.get('base_url', 'https://localhost:5000')).strip()
        self.verify_ssl = bool(kwargs.get('verify_ssl', True))
        raw_acct = kwargs.get('account_id')
        self.account_id = (
            _validate_url_segment('account_id', raw_acct)
            if raw_acct not in (None, '')
            else None
        )
        self.cookies: dict[str, str] | None = kwargs.get('cookies')
        self.access_token: str | None = kwargs.get('access_token')
        self.topics: list[dict[str, Any]] = list(kwargs.get('topics', []) or [])
        self._subscribed_topic_names: list[str] = []
        self._ws: Any = None
        self._heartbeat_interval = float(kwargs.get('heartbeat_interval', 30))
        self._heartbeat_thread: threading.Thread | None = None
        self._initial_reconnect_delay = float(kwargs.get('reconnect_delay', 5))
        self._reconnect_delay = self._initial_reconnect_delay
        self._max_reconnect_delay = float(kwargs.get('max_reconnect_delay', 60))
        self._ws_thread: threading.Thread | None = None

    def _build_ws_url(self) -> str:
        return _build_ws_endpoint(self.base_url)

    def _is_stale_ws(self, ws: Any) -> bool:
        return ws is not None and self._ws is not None and ws is not self._ws

    def connect(self) -> None:
        """Connect to IB Client Portal account WebSocket endpoint."""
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
        ssl_opts: dict[str, Any] = {}
        if not self.verify_ssl:
            import ssl

            ssl_opts = {'cert_reqs': ssl.CERT_NONE, 'check_hostname': False}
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
        """Close active account WebSocket and stop background loops."""
        self._running = False
        self._stop_event.set()
        ws = self._ws
        self._ws = None
        if ws is not None:
            with contextlib.suppress(Exception):
                ws.close()
        self.state = ConnectionState.DISCONNECTED

    def subscribe_topics(self, topics: list[dict[str, Any]]) -> None:
        """Subscribe to account/order/pnl/trade topics and record for reconnects."""
        for topic in topics:
            if not isinstance(topic, dict):
                continue
            topic_type = str(topic.get('topic', '')).strip()
            if topic_type not in {'account', 'order', 'pnl', 'trade'}:
                continue
            if topic_type not in self._subscribed_topic_names:
                self._subscribed_topic_names.append(topic_type)
            self._send_topic(topic_type)

    def _send_topic(self, topic_type: str) -> None:
        if topic_type == 'account':
            self._send_ws('sacct')
        elif topic_type == 'order':
            self._send_ws('sor')
        elif topic_type == 'pnl':
            if self.account_id:
                safe_acct = _validate_url_segment('account_id', self.account_id)
                self._send_ws(f'spl+{safe_acct}')
            else:
                self._send_ws('spl')
        elif topic_type == 'trade':
            self._send_ws('str')

    def _send_ws(self, msg: str) -> None:
        ws = self._ws
        if ws is not None and self._running:
            try:
                ws.send(msg)
            except Exception as exc:
                self.logger.warning('WS send failed: %s', sanitize_text(exc))

    def _on_open(self, ws: Any) -> None:
        if self._is_stale_ws(ws):
            return
        self._reconnect_delay = self._initial_reconnect_delay
        self.state = ConnectionState.CONNECTED
        self._start_heartbeat(ws or self._ws)
        initial_names: set[str] = set()
        if self.topics:
            for item in self.topics:
                if isinstance(item, dict) and item.get('topic'):
                    initial_names.add(str(item['topic']).strip())
            self.subscribe_topics(self.topics)
        for topic_name in list(self._subscribed_topic_names):
            if topic_name not in initial_names:
                self._send_topic(topic_name)

    def _on_message(self, ws: Any, message: Any) -> None:
        if self._is_stale_ws(ws):
            return
        try:
            text = _normalize_ws_message(message).lstrip()
            if text.startswith('{') or text.startswith('['):
                self._process_message(json.loads(text))
        except json.JSONDecodeError:
            return
        except Exception as exc:
            self.logger.warning(
                'Account WS message error: %s', sanitize_text(exc)
            )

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
        elif topic.startswith('sacct') or 'accountId' in data:
            payload_type = 'account_update'
        elif topic.startswith('str'):
            payload_type = 'trade_update'
        else:
            payload_type = 'account_system'
        self.push_data({'type': payload_type, 'exchange': 'IB_WEB', 'data': data})

    def _on_error(self, ws: Any, error: Any) -> None:
        if self._is_stale_ws(ws):
            return
        self.logger.warning('IB Account WebSocket error: %s', sanitize_text(error))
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
                self.logger.warning(
                    'Account WS reconnect failed: %s', sanitize_text(exc)
                )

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

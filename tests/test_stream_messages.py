"""Unit tests for IB Web streams reusing bt_api_base BaseDataStream."""
from __future__ import annotations

import json
import queue
from typing import Any

import pytest

from bt_api_base.feeds.base_stream import (
    BaseDataStream as CoreBaseDataStream,
    ConnectionState as CoreConnectionState,
)
from bt_api_ib_web.runtime.base_stream import BaseDataStream, ConnectionState
from bt_api_ib_web.runtime.stream import IbWebAccountStream, IbWebDataStream


class _StubSocket:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.closed = False

    def send(self, msg: str) -> None:
        self.sent.append(msg)

    def close(self) -> None:
        self.closed = True


def test_base_stream_reexports_canonical_bt_api_base_classes() -> None:
    assert BaseDataStream is CoreBaseDataStream
    assert ConnectionState is CoreConnectionState
    assert issubclass(IbWebDataStream, CoreBaseDataStream)
    assert issubclass(IbWebAccountStream, CoreBaseDataStream)


def test_stream_defaults_and_batch_array_dispatch() -> None:
    q: queue.Queue[dict[str, Any]] = queue.Queue()
    stream = IbWebDataStream(data_queue=q, heartbeat_interval=60)
    assert isinstance(stream, CoreBaseDataStream)
    assert stream.verify_ssl is True
    assert stream._build_ws_url().endswith('/v1/api/ws')

    sock = _StubSocket()
    stream._ws = sock
    stream._running = True

    with pytest.raises(ValueError, match='Invalid conid'):
        stream._subscribe_market_data(0)
    assert sock.sent == []

    stream._subscribe_market_data(265598, ['31', '84'])
    assert len(sock.sent) == 1

    batch_payload = json.dumps(
        [
            {'topic': 'smd+265598', '31': '150.0'},
            {'topic': 'sor', 'orders': [{'orderId': 1}]},
            {'topic': 'str', 'trades': [{'execId': 'e1'}]},
        ]
    ).encode('utf-8')
    stream._on_message(sock, batch_payload)

    events = [q.get_nowait(), q.get_nowait(), q.get_nowait()]
    assert [e['type'] for e in events] == [
        'market_data',
        'order_update',
        'trade_update',
    ]
    stream.disconnect()


def test_stream_reconnect_resets_backoff_replays_topics_and_ignores_stale_socket() -> None:
    q: queue.Queue[dict[str, Any]] = queue.Queue()
    stream = IbWebDataStream(
        data_queue=q,
        topics=[{'topic': 'market_data', 'conid': 265598, 'fields': ['31']}],
        reconnect_delay=5,
        heartbeat_interval=60,
    )
    old_sock = _StubSocket()
    new_sock = _StubSocket()
    stream._running = True
    stream._ws = old_sock
    stream._subscribe_market_data(756733, ['84', '86'])
    stream._reconnect_delay = 40

    stream._ws = new_sock
    stream._on_open(new_sock)
    assert stream.state == ConnectionState.CONNECTED
    assert stream._reconnect_delay == 5

    stream._on_error(old_sock, RuntimeError('stale'))
    stream._on_close(old_sock, 1006, 'stale')
    assert stream.state == ConnectionState.CONNECTED

    smd_frames = [m for m in new_sock.sent if m.startswith('smd+')]
    assert len(smd_frames) == 2
    stream.stop()


def test_account_stream_replays_topics_and_handles_zero_wait_interval() -> None:
    q: queue.Queue[dict[str, Any]] = queue.Queue()
    acct_stream = IbWebAccountStream(
        data_queue=q,
        account_id='DU123456',
        heartbeat_interval=60,
    )
    assert acct_stream.wait_connected(timeout=0.05, interval=0.0) is False

    sock1 = _StubSocket()
    acct_stream._running = True
    acct_stream._ws = sock1
    acct_stream.subscribe_topics([{'topic': 'pnl'}, {'topic': 'trade'}])
    assert 'spl+DU123456' in sock1.sent
    assert 'str' in sock1.sent

    sock2 = _StubSocket()
    acct_stream._ws = sock2
    acct_stream._on_open(sock2)
    assert acct_stream.wait_connected(timeout=0.05, interval=0.0) is True
    assert 'spl+DU123456' in sock2.sent
    assert 'str' in sock2.sent

    acct_stream._on_message(sock2, json.dumps([{'topic': 'spl', 'upnl': 12.5}]))
    assert q.get_nowait()['type'] == 'pnl_update'
    acct_stream.stop()

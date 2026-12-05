"""Unit tests for API-05: AsyncFeedMixin, OPT/CASH feeds, and WebSocket full channels."""
from __future__ import annotations

import json
import queue
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from bt_api_base.exceptions import QueueNotInitializedError
from bt_api_base.feeds.capability import Capability
from bt_api_ib_web.runtime import (
    IbWebAccountStream,
    IbWebDataStream,
    IbWebRequestData,
    IbWebRequestDataForex,
    IbWebRequestDataFuture,
    IbWebRequestDataOption,
    IbWebRequestDataStock,
)


class _StubSocket:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.closed = False

    def send(self, msg: str) -> None:
        self.sent.append(msg)

    def close(self) -> None:
        self.closed = True


def test_multi_asset_feeds_and_expanded_capabilities() -> None:
    stk = IbWebRequestDataStock(base_url='https://localhost:5000')
    fut = IbWebRequestDataFuture(base_url='https://localhost:5000')
    opt = IbWebRequestDataOption(base_url='https://localhost:5000')
    fx = IbWebRequestDataForex(base_url='https://localhost:5000')
    try:
        assert stk.asset_type == 'STK'
        assert fut.asset_type == 'FUT'
        assert opt.asset_type == 'OPT'
        assert opt._params.exchange_name == 'IB_WEB_OPT'
        assert fx.asset_type == 'CASH'
        assert fx._params.exchange_name == 'IB_WEB_CASH'
        assert fx._params.symbol_format == '{base}.{quote}'

        caps = stk.capabilities
        for expected in (
            Capability.GET_EXCHANGE_INFO,
            Capability.GET_SERVER_TIME,
            Capability.MARKET_STREAM,
            Capability.ACCOUNT_STREAM,
            Capability.CONDITIONAL_ORDER,
            Capability.TRAILING_STOP,
            Capability.OCO_ORDER,
            Capability.CANCEL_ALL_SYMBOL,
        ):
            assert expected in caps
    finally:
        stk.disconnect()
        fut.disconnect()
        opt.disconnect()
        fx.disconnect()


def test_async_feed_methods_enqueue_results_and_handle_order_replies() -> None:
    q: queue.Queue[Any] = queue.Queue()
    feed = IbWebRequestData(
        data_queue=q,
        base_url='https://localhost:5000/v1/api',
        account_id='DU123456',
    )
    mock_http = MagicMock()

    async def fake_async_request(
        method: str,
        url: str,
        headers: Any = None,
        params: Any = None,
        json_data: Any = None,
        cookies: Any = None,
        **kwargs: Any,
    ) -> Any:
        if url.endswith('/tickle'):
            return {'session': 'sess-001', 'iserver': {'authStatus': {'authenticated': True}}}
        if url.endswith('/trsrv/stocks'):
            return {'AAPL': [{'contracts': [{'conid': 265598}]}]}
        if url.endswith('/iserver/marketdata/snapshot'):
            return [{'conid': 265598, '31': '195.50', '84': '195.45', '86': '195.55'}]
        if url.endswith('/iserver/marketdata/history'):
            return {'data': [{'o': 194.0, 'c': 195.5}]}
        if url.endswith('/iserver/account/DU123456/orders'):
            return [{'id': 'rep-1', 'message': ['Confirm price cap?']}]
        if url.endswith('/iserver/reply/rep-1'):
            return [{'order_id': '9001', 'order_status': 'Submitted'}]
        if url.endswith('/iserver/account/DU123456/orders/whatif'):
            return {'amount': {'amount': '1955.0 USD'}, 'equity': {'after': '98000'}}
        if url.endswith('/iserver/account/DU123456/order/9001') and method == 'POST':
            return [{'order_id': '9001', 'order_status': 'PreSubmitted'}]
        if url.endswith('/iserver/account/DU123456/order/9001') and method == 'DELETE':
            return {'order_id': '9001', 'msg': 'Cancelled'}
        if url.endswith('/iserver/account/order/status/9001'):
            return {'order_id': '9001', 'order_status': 'Filled'}
        if url.endswith('/iserver/account/orders'):
            return {'orders': [{'orderId': 9002, 'ticker': 'AAPL', 'status': 'Submitted'}]}
        if url.endswith('/iserver/account/DU123456/order/9002') and method == 'DELETE':
            return {'order_id': '9002', 'msg': 'Cancelled'}
        if url.endswith('/iserver/account/trades'):
            return [{'execution_id': 'ex-1', 'price': '195.50'}]
        if url.endswith('/iserver/account/DU123456/summary'):
            return {'netliquidation': {'amount': 100000.0}}
        if url.endswith('/portfolio/DU123456/positions/0'):
            return [
                {'conid': 265598, 'ticker': 'AAPL', 'position': 10},
                {'conid': 756733, 'ticker': 'SPY', 'position': 5},
            ]
        if url.endswith('/iserver/contract/265598/info-and-rules'):
            return {'con_id': 265598, 'symbol': 'AAPL'}
        return {'url': url, 'method': method}

    mock_http.async_request = AsyncMock(side_effect=fake_async_request)
    feed._http = mock_http
    try:
        feed.async_get_server_time()
        assert q.get(timeout=3.0)['session'] == 'sess-001'

        feed.async_get_tick('AAPL')
        tick = q.get(timeout=3.0)
        assert tick['31'] == '195.50'

        feed.async_get_depth(265598)
        assert q.get(timeout=3.0)['84'] == '195.45'

        feed.async_get_kline(265598, '1m', count=30)
        assert q.get(timeout=3.0)['data'][0]['c'] == 195.5

        feed.async_make_order('AAPL', 10, 195.5, 'buy-limit')
        placed = q.get(timeout=3.0)
        assert placed[0]['order_id'] == '9001'

        feed.async_preview_order(265598, 10, 195.5, 'buy-limit')
        assert 'amount' in q.get(timeout=3.0)

        feed.async_modify_order(265598, '9001', volume=20, price=196.0, order_type='buy-limit')
        assert q.get(timeout=3.0)[0]['order_status'] == 'PreSubmitted'

        feed.async_query_order(265598, '9001')
        assert q.get(timeout=3.0)['order_status'] == 'Filled'

        feed.async_cancel_order(265598, '9001')
        assert q.get(timeout=3.0)['msg'] == 'Cancelled'

        feed.async_cancel_all(symbol='AAPL')
        cancelled_all = q.get(timeout=3.0)
        assert len(cancelled_all) == 1
        assert cancelled_all[0]['order_id'] == '9002'

        feed.async_get_open_orders()
        assert len(q.get(timeout=3.0)['orders']) == 1

        feed.async_get_deals(days=2)
        assert q.get(timeout=3.0)[0]['execution_id'] == 'ex-1'

        feed.async_get_account()
        assert q.get(timeout=3.0)['netliquidation']['amount'] == 100000.0

        feed.async_get_balance()
        assert q.get(timeout=3.0)['netliquidation']['amount'] == 100000.0

        feed.async_get_position(symbol='AAPL')
        pos = q.get(timeout=3.0)
        assert len(pos) == 1 and pos[0]['ticker'] == 'AAPL'

        feed.async_get_exchange_info(265598)
        assert q.get(timeout=3.0)['con_id'] == 265598
    finally:
        feed.disconnect()


def test_push_data_to_queue_raises_when_queue_missing() -> None:
    feed = IbWebRequestData(base_url='https://localhost:5000')
    try:
        with pytest.raises(QueueNotInitializedError):
            feed.push_data_to_queue({'ok': True})
    finally:
        feed.disconnect()


def test_ws_data_stream_depth_history_unsubscribe_and_session_handshake() -> None:
    q: queue.Queue[dict[str, Any]] = queue.Queue()
    stream = IbWebDataStream(
        data_queue=q,
        session_id='sess-xyz-99',
        heartbeat_interval=60,
    )
    sock = _StubSocket()
    stream._running = True
    stream._ws = sock

    stream._on_open(sock)
    assert sock.sent[0] == json.dumps({'session': 'sess-xyz-99'})

    stream.subscribe_market_data('265598@NASDAQ', ['31', '84'])
    assert 'smd+265598@NASDAQ+{"fields": ["31", "84"]}' in sock.sent

    stream.subscribe_book_depth('DU123456', 265598, exchange='ARCA')
    assert 'sbd+DU123456+265598+ARCA' in sock.sent

    stream.subscribe_historical_bars(265598, period='1d', bar='1min', outside_rth=True)
    smh_frames = [m for m in sock.sent if m.startswith('smh+265598+')]
    assert len(smh_frames) == 1
    assert json.loads(smh_frames[0].split('+', 2)[2]) == {
        'period': '1d',
        'bar': '1min',
        'outsideRth': True,
    }

    # Reconnect replays active subscriptions
    sock2 = _StubSocket()
    stream._ws = sock2
    stream._on_open(sock2)
    assert any(m.startswith('smd+265598@NASDAQ+') for m in sock2.sent)
    assert 'sbd+DU123456+265598+ARCA' in sock2.sent
    assert any(m.startswith('smh+265598+') for m in sock2.sent)

    # Unsubscribe frames and cleanup
    stream.unsubscribe_market_data('265598@NASDAQ')
    assert 'umd+265598@NASDAQ+{}' in sock2.sent
    assert 265598 not in stream._subscribed_conids

    stream.unsubscribe_book_depth('DU123456')
    assert 'ubd+DU123456' in sock2.sent
    assert 'DU123456' not in stream._subscribed_depth

    stream.unsubscribe_historical_bars('srv-101', conid=265598)
    assert 'umh+srv-101' in sock2.sent
    assert not stream._subscribed_history

    # Dispatch sbd, smh, act, sts, ntf, blt topics
    stream._on_message(
        sock2,
        json.dumps(
            [
                {'topic': 'sbd', 'data': [{'bid': 195.4}]},
                {'topic': 'smh+265598', 'serverId': 'srv-101', 'data': [{'c': 195.5}]},
                {'topic': 'act', 'accounts': ['DU123456']},
                {'topic': 'sts', 'args': {'authenticated': True}},
                {'topic': 'ntf', 'args': {'id': 'n1'}},
                {'topic': 'blt', 'args': {'message': 'Exchange notice'}},
            ]
        ),
    )
    types = [q.get_nowait()['type'] for _ in range(6)]
    assert types == [
        'book_depth',
        'historical_bar',
        'account_update',
        'auth_status',
        'notification',
        'bulletin',
    ]
    stream.stop()


def test_ws_account_stream_options_unsubscribe_and_system_topics() -> None:
    q: queue.Queue[dict[str, Any]] = queue.Queue()
    acct_stream = IbWebAccountStream(
        data_queue=q,
        account_id='DU123456',
        heartbeat_interval=60,
    )
    sock = _StubSocket()
    acct_stream._running = True
    acct_stream._ws = sock

    acct_stream.subscribe_topics(
        [
            {'topic': 'order', 'filters': ['filled', 'submitted']},
            {'topic': 'trade', 'realtime_updates_only': True, 'days': 3},
            {'topic': 'pnl'},
        ]
    )
    assert 'sor+{"filters": ["filled", "submitted"]}' in sock.sent
    assert 'str+{"realtimeUpdatesOnly": true, "days": 3}' in sock.sent
    assert 'spl+DU123456' in sock.sent

    acct_stream.unsubscribe_topics(['order', 'pnl', 'trade'])
    assert 'uor+{}' in sock.sent
    assert 'upl+{}' in sock.sent
    assert 'utr' in sock.sent
    assert acct_stream._subscribed_topic_names == []

    acct_stream._on_message(
        sock,
        json.dumps(
            [
                {'topic': 'sts', 'args': {'authenticated': True}},
                {'topic': 'ntf', 'args': {'text': 'Alert triggered'}},
                {'topic': 'blt', 'args': {'text': 'Bulletin'}},
            ]
        ),
    )
    assert [q.get_nowait()['type'] for _ in range(3)] == [
        'auth_status',
        'notification',
        'bulletin',
    ]
    acct_stream.stop()

"""Regression tests for IBW-06 declared capabilities, positions, and session checks."""
from __future__ import annotations

import threading
from typing import Any

import pytest

from bt_api_ib_web.exchange_data import IbWebExchangeDataStock
from bt_api_ib_web.runtime.feed import IbWebRequestData


def _stub_feed() -> IbWebRequestData:
    feed = object.__new__(IbWebRequestData)
    feed.asset_type = 'STK'
    feed.account_id = 'DU123456'
    feed._params = IbWebExchangeDataStock()
    feed._authenticated = False
    feed._session_lock = threading.Lock()
    feed._last_session_check = None
    feed._session_check_interval = 60.0
    feed.request_logger = type('StubLogger', (), {'warning': lambda *a, **k: None})()
    return feed


def test_query_order_cancel_all_and_batch_order_fulfill_declared_capabilities() -> None:
    feed = _stub_feed()
    calls: list[tuple[str, str, Any]] = []

    def fake_get(path: str, params: Any = None) -> Any:
        calls.append(('GET', path, params))
        if path.startswith('/iserver/account/order/status/'):
            return {'order_id': '9001', 'order_status': 'Submitted'}
        return {
            'orders': [
                {'orderId': '101', 'ticker': 'AAPL', 'status': 'Submitted'},
                {'orderId': '102', 'ticker': 'MSFT', 'status': 'PreSubmitted'},
                {'orderId': '103', 'ticker': 'AAPL', 'status': 'Filled'},
            ]
        }

    feed._get = fake_get  # type: ignore[method-assign]
    feed._delete = lambda path: calls.append(('DELETE', path, None)) or {'msg': 'ok'}  # type: ignore[method-assign]
    feed._post = lambda path, json_data=None: calls.append(('POST', path, json_data)) or [  # type: ignore[method-assign]
        {'order_id': '301'},
        {'order_id': '302'},
    ]

    queried = feed.query_order('AAPL', '9001')
    assert queried == {'order_id': '9001', 'order_status': 'Submitted'}

    canceled_aapl = feed.cancel_all(symbol='AAPL')
    assert len(canceled_aapl) == 1
    assert ('DELETE', '/iserver/account/DU123456/order/101', None) in calls

    batch = feed.batch_order(
        [
            {'symbol': 265598, 'volume': 5, 'price': 150.0, 'order_type': 'buy-limit'},
            {'symbol': 265598, 'volume': 2, 'order_type': 'sell-market'},
        ]
    )
    assert len(batch) == 2
    assert calls[-1][0] == 'POST'
    assert len(calls[-1][2]['orders']) == 2


def test_get_position_works_without_cookies_and_surfaces_real_errors() -> None:
    feed = _stub_feed()
    feed._loaded_cookies = {}
    feed._get = lambda path, params=None: [  # type: ignore[method-assign]
        {'conid': 265598, 'ticker': 'AAPL', 'position': 10},
        {'conid': 272093, 'ticker': 'MSFT', 'position': -5},
    ]

    all_positions = feed.get_position()
    assert len(all_positions) == 2

    filtered = feed.get_position(symbol='aapl')
    assert filtered == [{'conid': 265598, 'ticker': 'AAPL', 'position': 10}]

    with pytest.raises(ValueError, match='Invalid page_id'):
        feed.get_position(page_id=-1)

    def broken_get(path: str, params: Any = None) -> Any:
        raise RuntimeError('gateway unreachable')

    feed._get = broken_get  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match='gateway unreachable'):
        feed.get_position()


def test_ensure_session_uses_monotonic_clock_and_retries_after_failed_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    feed = _stub_feed()
    clock = [10.0]
    monkeypatch.setattr('bt_api_ib_web.runtime.feed.time.monotonic', lambda: clock[0])

    check_count = 0

    def failing_then_passing() -> bool:
        nonlocal check_count
        check_count += 1
        if check_count == 1:
            raise RuntimeError('temporary failure')
        return True

    feed._update_auth_state = failing_then_passing  # type: ignore[method-assign]
    feed.connect = lambda: None  # type: ignore[method-assign]

    # Even when monotonic clock starts < 60.0 (e.g. 10.0s after boot), first check runs.
    feed._ensure_session()
    assert feed._authenticated is False
    assert feed._last_session_check is None

    # Failed check did not lock out retries for 60s; immediate retry succeeds.
    clock[0] = 11.0
    feed._ensure_session()
    assert feed._authenticated is True
    assert feed._last_session_check == 11.0

    # Subsequent call within 60s window does not re-probe.
    clock[0] = 30.0
    feed._ensure_session()
    assert check_count == 2

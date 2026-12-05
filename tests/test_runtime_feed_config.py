"""Tests for IB Web feed configuration, bt_api_base reuse, and parameter validation."""
from __future__ import annotations

from pathlib import Path

import pytest

from bt_api_base.auth_config import IbWebAuthConfig
from bt_api_base.feeds.connection_mixin import FeedConnectionState
from bt_api_base.rate_limiter import RateLimiter
from bt_api_ib_web.exchange_data import (
    IbWebExchangeData,
    IbWebExchangeDataFuture,
    IbWebExchangeDataStock,
    create_ib_rate_limiter,
)
from bt_api_ib_web.runtime.feed import (
    IbWebRequestData,
    IbWebRequestDataFuture,
    IbWebRequestDataStock,
)


def test_feed_honors_environment_variables_and_reuses_bt_api_base_primitives(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv('IB_WEB_BASE_URL', 'https://localhost:5001/')
    monkeypatch.setenv('IB_WEB_VERIFY_SSL', 'false')
    monkeypatch.setenv('IB_WEB_TIMEOUT', '25')
    monkeypatch.setenv('IB_WEB_ACCOUNT_ID', 'DU123456')

    feed = IbWebRequestData(env_file=tmp_path / 'none.env')
    try:
        assert feed.base_url == 'https://localhost:5001'
        assert feed.verify_ssl is False
        assert feed.timeout == 25
        assert feed.account_id == 'DU123456'
        assert isinstance(feed.auth_config, IbWebAuthConfig)
        assert isinstance(feed._rate_limiter, RateLimiter)
        assert feed._http is feed._http_client
    finally:
        feed.disconnect()


def test_stock_and_future_subclasses_bind_matching_exchange_data_once(
    tmp_path: Path,
) -> None:
    stk_feed = IbWebRequestDataStock(env_file=tmp_path / 'none.env')
    fut_feed = IbWebRequestDataFuture(env_file=tmp_path / 'none.env')
    try:
        assert stk_feed.asset_type == 'STK'
        assert stk_feed._params.exchange_name == 'IB_WEB_STK'
        assert fut_feed.asset_type == 'FUT'
        assert fut_feed._params.exchange_name == 'IB_WEB_FUT'
        assert isinstance(IbWebExchangeDataFuture(), IbWebExchangeData)
        limiter = create_ib_rate_limiter()
        assert 'global_trading' in limiter.get_status()
    finally:
        stk_feed.disconnect()
        fut_feed.disconnect()


def test_feed_disconnect_closes_http_clients_and_event_loop_thread(
    tmp_path: Path,
) -> None:
    feed = IbWebRequestData(env_file=tmp_path / 'none.env')
    assert feed._loop_thread is not None
    assert feed._loop_thread.is_alive()
    assert feed._http is feed._http_client
    assert not feed._http._sync_client.is_closed
    assert not feed._http_client._sync_client.is_closed

    feed.disconnect()

    assert feed._http._sync_client.is_closed
    assert feed._http_client._sync_client.is_closed
    assert feed._loop_thread is None
    assert feed.connection_state == FeedConnectionState.DISCONNECTED


def test_feed_and_exchange_data_validate_required_identifiers(
    tmp_path: Path,
) -> None:
    feed = IbWebRequestData(account_id='U123456', env_file=tmp_path / 'none.env')
    try:
        with pytest.raises(ValueError, match='Invalid account_id'):
            feed.get_account(extra_data={'account_id': True})
        with pytest.raises(ValueError, match='Invalid order_id'):
            feed.cancel_order('AAPL', '   ')
        with pytest.raises(ValueError, match='Invalid reply_id'):
            feed._handle_order_reply([{'id': '', 'message': ['confirm?']}])
    finally:
        feed.disconnect()

    with pytest.raises(ValueError, match='Unsupported IB Web asset_type'):
        IbWebExchangeData('unknown_asset')

    stk = IbWebExchangeDataStock()
    assert stk.get_snapshot_fields_str([]) == ''
    with pytest.raises(ValueError, match='Missing REST path parameter accountId'):
        stk.get_rest_url('get_position')
    with pytest.raises(ValueError, match='Invalid REST path parameter accountId'):
        stk.get_rest_url('get_position', accountId='')

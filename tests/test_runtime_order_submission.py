"""Regression tests for IBW-04 live order side, stop/zero prices, and reply loops."""
from __future__ import annotations

from typing import Any

import pytest

from bt_api_ib_web.exchange_data import IbWebExchangeDataStock
from bt_api_ib_web.runtime.feed import IbWebRequestData


def _make_stub_feed() -> IbWebRequestData:
    feed = object.__new__(IbWebRequestData)
    feed.asset_type = 'STK'
    feed.account_id = 'DU123456'
    feed._params = IbWebExchangeDataStock()
    return feed


def test_parse_order_type_rejects_missing_or_typo_side() -> None:
    feed = _make_stub_feed()
    with pytest.raises(ValueError, match='Invalid order side'):
        feed._parse_order_type('sel-limit')
    with pytest.raises(ValueError, match='Invalid order side'):
        feed._parse_order_type('short-market')
    with pytest.raises(ValueError, match='Invalid order side'):
        feed._parse_order_type('limit')
    with pytest.raises(ValueError, match='Unsupported order_type'):
        feed._parse_order_type('buy-iceberg')

    assert feed._parse_order_type('limit', extra_data={'side': 'SELL'}) == (
        'SELL',
        'LMT',
    )


def test_make_order_handles_stop_zero_aux_price_tif_and_rejects_bad_volume() -> None:
    feed = _make_stub_feed()
    posted: list[tuple[str, Any]] = []
    feed._post = lambda path, json_data=None: posted.append((path, json_data)) or {  # type: ignore[method-assign]
        'order_id': '1001'
    }

    feed.make_order(265598, 10, 145.5, 'sell-stop', extra_data={'tif': 'gtc'})
    assert posted[-1] == (
        '/iserver/account/DU123456/orders',
        {
            'orders': [
                {
                    'conid': 265598,
                    'side': 'SELL',
                    'orderType': 'STP',
                    'quantity': 10,
                    'tif': 'GTC',
                    'price': 145.5,
                }
            ]
        },
    )

    feed.make_order(
        265598,
        5,
        0.0,
        'buy-stop-limit',
        client_order_id='coid-1',
        extra_data={'aux_price': 0.0, 'tif': 'ioc'},
    )
    assert posted[-1][1]['orders'][0] == {
        'conid': 265598,
        'side': 'BUY',
        'orderType': 'STP_LMT',
        'quantity': 5,
        'tif': 'IOC',
        'price': 0.0,
        'auxPrice': 0.0,
        'cOID': 'coid-1',
    }

    feed.make_order(265598, 2, 999.0, 'buy-market')
    assert 'price' not in posted[-1][1]['orders'][0]

    for bad_qty in (0, -1, True, float('nan'), float('inf')):
        with pytest.raises(ValueError, match='volume'):
            feed.make_order(265598, bad_qty, 100.0, 'buy-limit')

    with pytest.raises(ValueError, match='Limit order requires price'):
        feed.make_order(265598, 1, None, 'buy-limit')
    with pytest.raises(ValueError, match='Stop order requires'):
        feed.make_order(265598, 1, None, 'sell-stop')


def test_make_order_confirms_chained_warnings_and_supports_auto_confirm_opt_out() -> None:
    feed = _make_stub_feed()
    calls: list[tuple[str, Any]] = []
    responses: list[Any] = [
        [{'id': 'warn-1', 'message': ['Price cap warning']}],
        [{'id': 'warn-2', 'message': ['Size warning']}],
        [{'order_id': '2002', 'order_status': 'Submitted'}],
    ]

    def fake_post(path: str, json_data: Any = None) -> Any:
        calls.append((path, json_data))
        return responses.pop(0)

    feed._post = fake_post  # type: ignore[method-assign]
    result = feed.make_order(265598, 1, 150.0, 'buy-limit')
    assert result == [{'order_id': '2002', 'order_status': 'Submitted'}]
    assert [c[0] for c in calls] == [
        '/iserver/account/DU123456/orders',
        '/iserver/reply/warn-1',
        '/iserver/reply/warn-2',
    ]

    responses = [[{'id': 'warn-raw', 'message': ['Manual review']}]]
    raw = feed.make_order(
        265598,
        1,
        150.0,
        'buy-limit',
        extra_data={'auto_confirm': False},
    )
    assert raw == [{'id': 'warn-raw', 'message': ['Manual review']}]

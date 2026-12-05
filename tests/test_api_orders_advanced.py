"""Unit tests for API-02 Order Modify, What-If Preview, Suppression, and Advanced Orders."""
from __future__ import annotations

from typing import Any

import pytest

from bt_api_ib_web.exchange_data import IbWebExchangeDataStock
from bt_api_ib_web.runtime.feed import IbWebRequestData


def _make_feed() -> tuple[IbWebRequestData, list[tuple[str, Any]]]:
    feed = object.__new__(IbWebRequestData)
    feed.asset_type = 'STK'
    feed.account_id = 'DU123456'
    feed._params = IbWebExchangeDataStock()
    posted: list[tuple[str, Any]] = []
    feed._post = lambda path, json_data=None, **kw: posted.append((path, json_data)) or {'ok': True}  # type: ignore[method-assign]
    return feed, posted


def test_modify_order_and_amend_order_handle_replies() -> None:
    feed, posted = _make_feed()
    replies: list[Any] = [
        [{'id': 'rep-mod-1', 'message': ['Confirm modification?']}],
        [{'order_id': '8899', 'order_status': 'Submitted'}],
    ]
    feed._post = lambda path, json_data=None, **kw: posted.append((path, json_data)) or replies.pop(0)  # type: ignore[method-assign]

    res = feed.amend_order(265598, '8899', volume=20, price=152.5, order_type='buy-limit', tif='gtc')
    assert res == [{'order_id': '8899', 'order_status': 'Submitted'}]
    assert posted[0] == (
        '/iserver/account/DU123456/order/8899',
        {
            'conid': 265598,
            'side': 'BUY',
            'orderType': 'LMT',
            'quantity': 20,
            'price': 152.5,
            'tif': 'GTC',
        },
    )
    assert posted[1] == ('/iserver/reply/rep-mod-1', {'confirmed': True})


def test_preview_whatif_order_single_and_bracket() -> None:
    feed, posted = _make_feed()

    feed.whatif_order(265598, 10, 150.0, 'buy-limit')
    assert posted[-1][0] == '/iserver/account/DU123456/orders/whatif'
    assert posted[-1][1]['orders'][0]['conid'] == 265598

    feed.preview_order(
        orders=[
            {
                'conid': 265598,
                'volume': 10,
                'price': 150.0,
                'order_type': 'buy-limit',
                'cOID': 'parent-1',
            },
            {
                'conid': 265598,
                'volume': 10,
                'price': 160.0,
                'order_type': 'sell-limit',
                'parentId': 'parent-1',
                'ocaGroup': 'oca-tp-sl',
            },
        ]
    )
    bracket = posted[-1][1]['orders']
    assert len(bracket) == 2
    assert bracket[1]['parentId'] == 'parent-1'
    assert bracket[1]['ocaGroup'] == 'oca-tp-sl'


def test_combo_cash_qty_fx_trailing_and_algo_order_payloads() -> None:
    feed, posted = _make_feed()

    # Combo order via conidex (omits conid per IBKR Web API spec)
    feed.make_order(
        None,
        1,
        2.5,
        'buy-limit',
        extra_data={'conidex': '28812380;;;265598/1,272093/-1'},
    )
    combo_order = posted[-1][1]['orders'][0]
    assert 'conid' not in combo_order
    assert combo_order['conidex'] == '28812380;;;265598/1,272093/-1'

    # Cash quantity order
    feed.make_order(265598, None, 150.0, 'buy-limit', extra_data={'cash_qty': 5000})
    cash_order = posted[-1][1]['orders'][0]
    assert cash_order['cashQty'] == 5000
    assert 'quantity' not in cash_order

    # FX conversion order
    feed.make_order(12087792, None, 1.085, 'buy-limit', extra_data={'fx_qty': 10000})
    fx_order = posted[-1][1]['orders'][0]
    assert fx_order['fxQty'] == 10000
    assert fx_order['isCcyConv'] is True

    # Trailing stop & Trailing stop-limit + IB Algo
    feed.make_order(
        265598,
        5,
        None,
        'sell-trail',
        extra_data={
            'trailing_amt': 1.5,
            'trailing_type': '%',
            'outside_rth': True,
            'strategy': 'Adaptive',
            'strategy_parameters': {'adaptivePriority': 'Normal'},
        },
    )
    trail_order = posted[-1][1]['orders'][0]
    assert trail_order['orderType'] == 'TRAIL'
    assert trail_order['trailingAmt'] == 1.5
    assert trail_order['trailingType'] == '%'
    assert trail_order['outsideRTH'] is True
    assert trail_order['strategy'] == 'Adaptive'
    assert trail_order['strategyParameters'] == {'adaptivePriority': 'Normal'}

    with pytest.raises(ValueError, match='trailing_amt'):
        feed.make_order(265598, 5, None, 'sell-trail')


def test_reply_notification_and_message_suppression_endpoints() -> None:
    feed, posted = _make_feed()

    feed.reply_order_question('q-100', confirmed=False)
    assert posted[-1] == ('/iserver/reply/q-100', {'confirmed': False})

    feed.respond_server_prompt('12345', 'req-9', text='accept')
    assert posted[-1] == (
        '/iserver/notification',
        {'orderId': 12345, 'reqId': 'req-9', 'text': 'accept'},
    )

    feed.suppress_messages(['o163', 'o354'])
    assert posted[-1] == (
        '/iserver/questions/suppress',
        {'messageIds': ['o163', 'o354']},
    )

    feed.reset_suppressed_messages()
    assert posted[-1] == ('/iserver/questions/suppress/reset', {})

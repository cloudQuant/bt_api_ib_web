"""Unit tests for P04-02: IbOrderBookData, IbSymbolData, IbGreeksData, and IbContract."""
from __future__ import annotations

import pytest

from bt_api_base.containers.greeks.greeks import GreeksData
from bt_api_base.containers.orderbooks.orderbook import OrderBookData
from bt_api_base.containers.symbols.symbol import SymbolData
from bt_api_ib_web.containers.ib.ib_contract import IbContract
from bt_api_ib_web.containers.ib.ib_greeks import IbGreeksData
from bt_api_ib_web.containers.ib.ib_orderbook import IbOrderBookData
from bt_api_ib_web.containers.ib.ib_symbol import IbSymbolData


@pytest.mark.orderbook
def test_ib_orderbook_snapshot_regsnapshot_and_ws_sbd() -> None:
    snap_ob = IbOrderBookData(
        {
            'conid': 265598,
            '84': 'C195.40',
            '85': '300',
            '86': '195.50',
            '88': '200',
            '7068': 'NASDAQ',
            '7057': 'ARCA',
            '_updated': 1700000001,
        },
        symbol_name='AAPL',
    ).init_data()
    assert isinstance(snap_ob, OrderBookData)
    assert snap_ob.get_event() == 'OrderBookEvent'
    assert snap_ob.get_bid_price_list() == [195.40]
    assert snap_ob.get_bid_volume_list() == [300.0]
    assert snap_ob.get_ask_price_list() == [195.50]
    assert snap_ob.get_ask_volume_list() == [200.0]
    assert snap_ob.get_spread() == pytest.approx(0.10)
    assert snap_ob.get_mid_price() == pytest.approx(195.45)
    assert snap_ob.get_all_data()['bid_exchange'] == 'NASDAQ'
    assert snap_ob.get_all_data()['ask_exchange'] == 'ARCA'

    sbd_ob = IbOrderBookData(
        {
            'topic': 'sbd',
            'conid': 265598,
            'data': [
                {'bid': '195.35', 'bidSize': 100, 'numOrders': 2},
                {'bid': '195.45', 'bidSize': 250, 'numOrders': 4},
                {'ask': '195.60', 'askSize': 150, 'numOrders': 3},
                {'ask': '195.50', 'askSize': 120, 'numOrders': 1},
            ],
        },
        symbol_name='AAPL',
    ).init_data()
    assert sbd_ob.get_bid_price_list() == [195.45, 195.35]
    assert sbd_ob.get_ask_price_list() == [195.50, 195.60]
    assert sbd_ob.get_bid_trade_nums() == [4, 2]
    assert sbd_ob.get_ask_trade_nums() == [1, 3]


def test_ib_symbol_data_and_contract_from_api_payload() -> None:
    payload = {
        'con_id': 603558814,
        'symbol': 'AAPL',
        'instrument_type': 'OPT',
        'exchange': 'SMART',
        'currency': 'USD',
        'local_symbol': 'AAPL  260618C00200000',
        'multiplier': 100,
        'strike': 200.0,
        'right': 'C',
        'maturityDate': '20260618',
        'rules': {
            'increment': 0.01,
            'sizeIncrement': 1,
            'defaultSize': 1,
            'maxSize': 5000,
            'orderTypes': ['LMT', 'MKT', 'STP'],
            'tifTypes': ['DAY', 'GTC'],
        },
    }
    sym = IbSymbolData(payload).init_data()
    assert isinstance(sym, SymbolData)
    assert sym.get_event() == 'SymbolEvent'
    assert sym.get_conid() == 603558814
    assert sym.get_symbol_name() == 'AAPL'
    assert sym.get_asset_type() == 'OPT'
    assert sym.get_contract_multiplier() == 100.0
    assert sym.get_price_unit() == 0.01
    assert sym.get_price_digital() == 2
    assert sym.get_qty_unit() == 1.0
    assert sym.get_min_qty() == 1.0
    assert sym.get_max_qty() == 5000.0
    assert sym.get_order_types() == ['LMT', 'MKT', 'STP']
    assert sym.get_time_in_force() == ['DAY', 'GTC']
    assert sym.get_fee_currency() == 'USD'
    assert sym.get_strike() == 200.0
    assert sym.get_right() == 'C'
    assert sym.get_expiry() == '20260618'

    contract = IbContract.from_api_payload(payload)
    assert contract.con_id == 603558814
    assert contract.sec_type == 'OPT'
    assert contract.strike == 200.0
    assert contract.right == 'C'
    assert contract.last_trade_date == '20260618'
    assert contract.multiplier == '100'


def test_ib_greeks_data_parses_snapshot_codes_and_percentages() -> None:
    greeks = IbGreeksData(
        {
            'conid': 603558814,
            '7308': '0.542',
            '7309': '0.031',
            '7310': '-0.085',
            '7311': '0.214',
            '7283': '24.51%',
            '7635': '8.45',
            '31': 'C8.50',
            '7638': '12450',
            '_updated': 1700000099,
        },
        symbol_name='AAPL 200C',
    ).init_data()
    assert isinstance(greeks, GreeksData)
    assert greeks.get_event() == 'AccountGreeksEvent'
    assert greeks.get_delta() == pytest.approx(0.542)
    assert greeks.get_gamma() == pytest.approx(0.031)
    assert greeks.get_theta() == pytest.approx(-0.085)
    assert greeks.get_vega() == pytest.approx(0.214)
    assert greeks.get_implied_volatility() == pytest.approx(24.51)
    assert greeks.get_mark_price() == pytest.approx(8.45)
    assert greeks.get_open_interest() == 12450
    assert greeks.get_all_data()['last_price'] == pytest.approx(8.50)

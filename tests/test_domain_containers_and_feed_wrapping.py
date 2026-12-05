"""Unit tests for P04-03: IbWhatIfData, IbPnlData, IbScannerItemData, and as_container=True."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from bt_api_ib_web.containers import (
    IbAccountData,
    IbBarData,
    IbContract,
    IbGreeksData,
    IbOrderBookData,
    IbOrderData,
    IbPnlData,
    IbPositionData,
    IbScannerItemData,
    IbSymbolData,
    IbTickerData,
    IbTradeData,
    IbWhatIfData,
)
from bt_api_ib_web.runtime.feed import IbWebRequestData, IbWebRequestDataOption


def test_package_level_containers_export_all_types() -> None:
    exported = (
        IbAccountData,
        IbBarData,
        IbContract,
        IbGreeksData,
        IbOrderBookData,
        IbOrderData,
        IbPnlData,
        IbPositionData,
        IbScannerItemData,
        IbSymbolData,
        IbTickerData,
        IbTradeData,
        IbWhatIfData,
    )
    assert all(cls is not None for cls in exported)


def test_whatif_pnl_and_scanner_containers_parse_official_payloads() -> None:
    whatif = IbWhatIfData(
        {
            'amount': {
                'amount': '19,550.00 USD',
                'commission': '1.25 USD',
                'total': '19,551.25 USD',
            },
            'equity': {
                'current': '100,000.00 USD',
                'change': '-1.25 USD',
                'after': '99,998.75 USD',
            },
            'initial': {
                'current': '12,000.00',
                'change': '4,887.50',
                'after': '16,887.50',
            },
            'maintenance': {
                'current': '10,000.00',
                'change': '4,887.50',
                'after': '14,887.50',
            },
            'warn': 'Price cap advisory',
        },
        symbol_name='AAPL',
    ).init_data()
    assert whatif.currency == 'USD'
    assert whatif.get_order_amount() == pytest.approx(19550.0)
    assert whatif.get_commission() == pytest.approx(1.25)
    assert whatif.get_total_amount() == pytest.approx(19551.25)
    assert whatif.get_equity_after() == pytest.approx(99998.75)
    assert whatif.get_init_margin_change() == pytest.approx(4887.5)
    assert whatif.get_maint_margin_after() == pytest.approx(14887.5)
    assert whatif.get_warning() == 'Price cap advisory'

    pnl_rows = IbPnlData.from_partitioned_response(
        {
            'upnl': {
                'DU123456.Core': {
                    'rowType': 1,
                    'dpl': 240.5,
                    'upl': 1250.0,
                    'rpl': 80.0,
                    'nl': 102500.0,
                    'el': 88000.0,
                    'mv': 34000.0,
                }
            }
        }
    )
    assert len(pnl_rows) == 1
    p0 = pnl_rows[0]
    assert p0.get_account_id() == 'DU123456'
    assert p0.segment == 'Core'
    assert p0.get_daily_pnl() == pytest.approx(240.5)
    assert p0.get_unrealized_pnl() == pytest.approx(1250.0)
    assert p0.get_realized_pnl() == pytest.approx(80.0)
    assert p0.get_net_liquidation() == pytest.approx(102500.0)

    iserver_items = IbScannerItemData.from_scanner_response(
        {
            'contracts': [
                {
                    'con_id': 265598,
                    'symbol': 'AAPL',
                    'company_name': 'APPLE INC',
                    'listing_exchange': 'NASDAQ.NMS',
                    'sec_type': 'STK',
                    'scan_data': '+5.4%',
                }
            ]
        }
    )
    assert len(iserver_items) == 1
    assert iserver_items[0].get_conid() == 265598
    assert iserver_items[0].get_symbol_name() == 'AAPL'
    assert iserver_items[0].get_company_name() == 'APPLE INC'
    assert iserver_items[0].scan_value == '+5.4%'

    hmds_items = IbScannerItemData.from_scanner_response(
        {
            'Contracts': {
                'Contract': [
                    {
                        'contractID': 756733,
                        'symbol': 'SPY',
                        'exchange': 'ARCA',
                        'secType': 'STK',
                    }
                ]
            }
        }
    )
    assert len(hmds_items) == 1
    assert hmds_items[0].get_conid() == 756733
    assert hmds_items[0].get_exchange_id() == 'ARCA'


def test_feed_methods_support_opt_in_as_container_wrapping() -> None:
    feed = IbWebRequestData(
        base_url='https://localhost:5000/v1/api',
        account_id='DU123456',
    )
    opt_feed = IbWebRequestDataOption(
        base_url='https://localhost:5000/v1/api',
        account_id='DU123456',
    )
    mock_http = MagicMock()

    def fake_request(
        method: str,
        url: str,
        params: object = None,
        json_data: object = None,
        **kwargs: object,
    ) -> object:
        if url.endswith('/iserver/marketdata/snapshot'):
            return [
                {
                    'conid': 265598,
                    '31': '195.50',
                    '84': '195.45',
                    '85': '200',
                    '86': '195.55',
                    '88': '100',
                    '7308': '0.52',
                    '7309': '0.03',
                    '7310': '-0.07',
                    '7311': '0.19',
                    '7283': '22.4%',
                }
            ]
        if url.endswith('/md/regsnapshot'):
            return {'conid': 265598, '84': '195.45', '85': '300', '86': '195.50', '88': '400'}
        if url.endswith('/iserver/marketdata/history') or url.endswith('/hmds/history'):
            return {'data': [{'t': 1700000000000, 'o': 194.0, 'h': 196.0, 'l': 193.5, 'c': 195.5, 'v': 1200}]}
        if url.endswith('/iserver/contract/265598/info-and-rules'):
            return {'con_id': 265598, 'symbol': 'AAPL', 'instrument_type': 'STK', 'rules': {'increment': 0.01}}
        if url.endswith('/iserver/account/DU123456/orders/whatif'):
            return {'amount': {'amount': '1955.00 USD', 'commission': '1.00 USD'}}
        if url.endswith('/iserver/account/order/status/9001'):
            return {'order_id': '9001', 'symbol': 'AAPL', 'order_status': 'Submitted', 'side': 'BUY', 'size': 10}
        if url.endswith('/iserver/account/orders'):
            return {'orders': [{'orderId': 9001, 'ticker': 'AAPL', 'status': 'Submitted', 'side': 'BUY', 'totalSize': 10}]}
        if url.endswith('/iserver/account/trades'):
            return [{'execution_id': 'e1', 'symbol': 'AAPL', 'side': 'B', 'size': 10, 'price': '195.5'}]
        if url.endswith('/iserver/account/DU123456/summary') or url.endswith('/portfolio/DU123456/summary'):
            return {'netliquidation': {'amount': 100000.0, 'currency': 'USD'}, 'availablefunds': {'amount': 80000.0}}
        if url.endswith('/portfolio/DU123456/positions/0') or url.endswith('/portfolio2/DU123456/positions'):
            return [{'conid': 265598, 'ticker': 'AAPL', 'position': 10, 'mktPrice': 195.5}]
        if url.endswith('/iserver/account/pnl/partitioned'):
            return {'upnl': {'DU123456.Core': {'dpl': 150.0, 'upl': 500.0}}}
        if url.endswith('/iserver/scanner/run'):
            return {'contracts': [{'con_id': 265598, 'symbol': 'AAPL'}]}
        return {}

    mock_http.request.side_effect = fake_request
    feed._http = mock_http
    opt_feed._http = mock_http
    try:
        tick = feed.get_tick(265598, as_container=True)
        assert isinstance(tick, IbTickerData)
        assert tick.get_last_price() == pytest.approx(195.50)

        depth = feed.get_depth(265598, as_container=True)
        assert isinstance(depth, IbOrderBookData)
        assert depth.get_bid_price_list() == [195.45]

        reg_depth = feed.get_regulatory_snapshot(265598, as_container=True)
        assert isinstance(reg_depth, IbOrderBookData)

        bars = feed.get_kline(265598, '1m', count=10, as_container=True)
        assert len(bars) == 1 and isinstance(bars[0], IbBarData)
        assert bars[0].get_close_price() == pytest.approx(195.5)

        hmds_bars = feed.get_hmds_history(265598, '1d', bar='1h', as_container=True)
        assert len(hmds_bars) == 1 and isinstance(hmds_bars[0], IbBarData)

        greeks = opt_feed.get_option_greeks(265598, as_container=True)
        assert isinstance(greeks, IbGreeksData)
        assert greeks.get_delta() == pytest.approx(0.52)

        sym = feed.get_contract_info_and_rules(265598, as_container=True)
        assert isinstance(sym, IbSymbolData)
        assert sym.get_price_unit() == pytest.approx(0.01)

        preview = feed.preview_order(265598, 10, 195.5, 'buy-limit', as_container=True)
        assert isinstance(preview, IbWhatIfData)
        assert preview.get_commission() == pytest.approx(1.0)

        ord_obj = feed.query_order(265598, '9001', as_container=True)
        assert isinstance(ord_obj, IbOrderData)

        open_ords = feed.get_open_orders(as_container=True)
        assert len(open_ords) == 1 and isinstance(open_ords[0], IbOrderData)

        deals = feed.get_deals(as_container=True)
        assert len(deals) == 1 and isinstance(deals[0], IbTradeData)

        acct = feed.get_account(as_container=True)
        assert isinstance(acct, IbAccountData)

        pos = feed.get_position(as_container=True)
        assert len(pos) == 1 and isinstance(pos[0], IbPositionData)

        pos_v2 = feed.get_positions_v2(as_container=True)
        assert len(pos_v2) == 1 and isinstance(pos_v2[0], IbPositionData)

        pnls = feed.get_account_pnl_partitioned(as_container=True)
        assert len(pnls) == 1 and isinstance(pnls[0], IbPnlData)

        scanned = feed.run_scanner('STK', 'TOP_PERC_GAIN', 'STK.US.MAJOR', as_container=True)
        assert len(scanned) == 1 and isinstance(scanned[0], IbScannerItemData)
    finally:
        feed.disconnect()
        opt_feed.disconnect()

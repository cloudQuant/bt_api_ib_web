"""Unit tests for API-04: Scanner, Alerts, Watchlists, FYIs, FA Allocation, and GW."""
from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from bt_api_ib_web.runtime.feed import IbWebRequestData


def _make_feed(account_id: str = 'DU123456') -> tuple[IbWebRequestData, MagicMock]:
    feed = IbWebRequestData(
        base_url='https://localhost:5000/v1/api',
        account_id=account_id,
    )
    mock_http = MagicMock()
    mock_http.request.return_value = {'ok': True}
    feed._http = mock_http
    return feed, mock_http


def _last_call(mock_http: MagicMock) -> dict[str, Any]:
    return mock_http.request.call_args.kwargs


def test_scanner_iserver_and_hmds_endpoints() -> None:
    feed, mock_http = _make_feed()
    try:
        feed.get_scanner_params()
        assert _last_call(mock_http)['method'] == 'GET'
        assert _last_call(mock_http)['url'].endswith('/iserver/scanner/params')

        feed.run_scanner(
            instrument='STK',
            scan_type='TOP_PERC_GAIN',
            location='STK.US.MAJOR',
            filter_list=[{'code': 'priceAbove', 'value': 10}],
            size=25,
        )
        call = _last_call(mock_http)
        assert call['method'] == 'POST'
        assert call['url'].endswith('/iserver/scanner/run')
        assert call['json_data'] == {
            'instrument': 'STK',
            'type': 'TOP_PERC_GAIN',
            'location': 'STK.US.MAJOR',
            'filter': [{'code': 'priceAbove', 'value': 10}],
            'size': '25',
        }

        feed.get_hmds_scanner_params()
        assert _last_call(mock_http)['url'].endswith('/hmds/scanner/params')

        feed.run_hmds_scanner(
            instrument='STK',
            scan_type='HIGH_OPT_IMP_VOLAT',
            locations='STK.US.MAJOR',
            filters=[{'code': 'volumeAbove', 'value': 5000}],
            max_items=50,
            delayed_locations='STK.US',
        )
        hmds_call = _last_call(mock_http)
        assert hmds_call['method'] == 'POST'
        assert hmds_call['url'].endswith('/hmds/scanner/run')
        assert hmds_call['json_data'] == {
            'instrument': 'STK',
            'scanCode': 'HIGH_OPT_IMP_VOLAT',
            'locations': 'STK.US.MAJOR',
            'secType': 'STK',
            'filters': [{'code': 'volumeAbove', 'value': 5000}],
            'maxItems': 50,
            'delayedLocations': 'STK.US',
        }

        with pytest.raises(ValueError, match='max_items'):
            feed.run_hmds_scanner('STK', 'HIGH_OPT_IMP_VOLAT', 'STK.US', max_items=0)
    finally:
        feed.disconnect()


def test_alerts_and_watchlists_endpoints() -> None:
    feed, mock_http = _make_feed('DU999999')
    try:
        feed.get_alerts()
        assert _last_call(mock_http)['url'].endswith('/iserver/account/DU999999/alerts')

        feed.create_or_modify_alert({'alertName': 'AAPL>200', 'conditions': []})
        call = _last_call(mock_http)
        assert call['method'] == 'POST'
        assert call['url'].endswith('/iserver/account/DU999999/alert')
        assert call['json_data']['alertName'] == 'AAPL>200'

        feed.get_alert_details(1001, alert_type='Q')
        detail_call = _last_call(mock_http)
        assert detail_call['url'].endswith('/iserver/account/alert/1001')
        assert detail_call['params'] == {'type': 'Q'}

        feed.activate_alert('1001', active=False)
        act_call = _last_call(mock_http)
        assert act_call['method'] == 'POST'
        assert act_call['url'].endswith('/iserver/account/DU999999/alert/activate')
        assert act_call['json_data'] == {'alertId': 1001, 'alertActive': 0}

        feed.delete_alert(0)
        del_call = _last_call(mock_http)
        assert del_call['method'] == 'DELETE'
        assert del_call['url'].endswith('/iserver/account/DU999999/alert/0')

        feed.get_mta_alert()
        assert _last_call(mock_http)['url'].endswith('/iserver/account/mta')

        feed.get_watchlists()
        wl_list = _last_call(mock_http)
        assert wl_list['url'].endswith('/iserver/watchlists')
        assert wl_list['params'] == {'SC': 'SC_USER_WATCHLIST'}

        feed.get_watchlist('WL01')
        wl_get = _last_call(mock_http)
        assert wl_get['url'].endswith('/iserver/watchlist')
        assert wl_get['params'] == {'id': 'WL01'}

        feed.create_watchlist('WL01', 'Tech Core', [{'C': 265598}])
        wl_create = _last_call(mock_http)
        assert wl_create['method'] == 'POST'
        assert wl_create['url'].endswith('/iserver/watchlist')
        assert wl_create['json_data'] == {
            'id': 'WL01',
            'name': 'Tech Core',
            'rows': [{'C': 265598}],
        }

        feed.delete_watchlist('WL01')
        wl_del = _last_call(mock_http)
        assert wl_del['method'] == 'DELETE'
        assert wl_del['params'] == {'id': 'WL01'}
    finally:
        feed.disconnect()


def test_fyi_and_fa_allocation_endpoints() -> None:
    feed, mock_http = _make_feed()
    try:
        feed.get_fyi_unread_number()
        assert _last_call(mock_http)['url'].endswith('/fyi/unreadnumber')

        feed.get_fyi_settings()
        assert _last_call(mock_http)['url'].endswith('/fyi/settings')

        feed.update_fyi_setting('M8', True)
        assert _last_call(mock_http)['url'].endswith('/fyi/settings/M8')
        assert _last_call(mock_http)['json_data'] == {'enabled': True}

        feed.get_fyi_disclaimer('M8')
        assert _last_call(mock_http)['method'] == 'GET'
        assert _last_call(mock_http)['url'].endswith('/fyi/disclaimer/M8')

        feed.mark_fyi_disclaimer_read('M8')
        assert _last_call(mock_http)['method'] == 'PUT'
        assert _last_call(mock_http)['url'].endswith('/fyi/disclaimer/M8')

        feed.get_fyi_delivery_options()
        assert _last_call(mock_http)['url'].endswith('/fyi/deliveryoptions')

        feed.update_fyi_email_option(False)
        email_call = _last_call(mock_http)
        assert email_call['method'] == 'PUT'
        assert email_call['url'].endswith('/fyi/deliveryoptions/email')
        assert email_call['params'] == {'enabled': 'false'}

        feed.update_fyi_device_option('iPhone', 'DEV123', 'Primary Phone', enabled=True)
        dev_call = _last_call(mock_http)
        assert dev_call['method'] == 'POST'
        assert dev_call['json_data'] == {
            'devicename': 'iPhone',
            'deviceId': 'DEV123',
            'uiName': 'Primary Phone',
            'enabled': True,
        }

        feed.delete_fyi_device('DEV123')
        assert _last_call(mock_http)['method'] == 'DELETE'
        assert _last_call(mock_http)['url'].endswith('/fyi/deliveryoptions/DEV123')

        feed.get_fyi_notifications(max_count=20, include='M8')
        notif_call = _last_call(mock_http)
        assert notif_call['url'].endswith('/fyi/notifications')
        assert notif_call['params'] == {'max': '20', 'include': 'M8'}

        feed.get_fyi_notifications_more('NTF99')
        assert _last_call(mock_http)['params'] == {'id': 'NTF99'}

        feed.mark_fyi_notification_read('NTF99')
        assert _last_call(mock_http)['method'] == 'PUT'
        assert _last_call(mock_http)['url'].endswith('/fyi/notifications/NTF99')

        feed.get_allocation_accounts()
        assert _last_call(mock_http)['url'].endswith('/iserver/account/allocation/accounts')

        feed.get_allocation_groups()
        assert _last_call(mock_http)['url'].endswith('/iserver/account/allocation/group')

        feed.get_allocation_group_single('CoreGroup')
        assert _last_call(mock_http)['json_data'] == {'name': 'CoreGroup'}

        feed.create_allocation_group('CoreGroup', ['DU1', 'DU2'], default_method='EqualQuantity')
        assert _last_call(mock_http)['method'] == 'POST'
        assert _last_call(mock_http)['json_data'] == {
            'name': 'CoreGroup',
            'accounts': ['DU1', 'DU2'],
            'default_method': 'EqualQuantity',
        }

        feed.update_allocation_group('CoreGroupV2', ['DU1', 'DU2'], prev_name='CoreGroup')
        assert _last_call(mock_http)['method'] == 'PUT'
        assert _last_call(mock_http)['json_data']['prev_name'] == 'CoreGroup'

        feed.delete_allocation_group('CoreGroupV2')
        assert _last_call(mock_http)['url'].endswith('/iserver/account/allocation/group/delete')

        feed.get_allocation_presets()
        assert _last_call(mock_http)['url'].endswith('/iserver/account/allocation/presets')

        feed.set_allocation_presets({'default_method_for_all': 'AvailableEquity'})
        assert _last_call(mock_http)['method'] == 'POST'
    finally:
        feed.disconnect()


def test_gw_account_management_and_funding_endpoints() -> None:
    feed, mock_http = _make_feed('U777777')
    try:
        feed.gw_get_accounts({'status': 'OPEN'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/accounts')
        assert _last_call(mock_http)['params'] == {'status': 'OPEN'}

        feed.gw_create_account({'customer': {'type': 'INDIVIDUAL'}})
        assert _last_call(mock_http)['method'] == 'POST'
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/accounts')

        feed.gw_update_accounts({'accountId': 'U777777'})
        assert _last_call(mock_http)['method'] == 'PATCH'
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/accounts')

        feed.gw_get_account_details()
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/accounts/U777777/details')

        feed.gw_get_account_status()
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/accounts/U777777/status')

        feed.gw_get_account_tasks()
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/accounts/U777777/tasks')

        feed.gw_get_login_messages(params={'type': 'PENDING'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/accounts/U777777/login-messages')

        feed.gw_close_account('CID1', {'accountId': 'U777777', 'closeReason': 'OTHER'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/accounts/close/CID1')

        feed.gw_create_bank_instruction('CID1', {'instructionType': 'ACH_INSTRUCTION'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/bank-instructions/CID1')

        feed.gw_query_bank_instructions('CID1', {'accountId': 'U777777'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/bank-instructions/query/CID1')

        feed.gw_external_cash_transfer('CID1', {'amount': 1000, 'currency': 'USD'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/external-cash-transfers/CID1')

        feed.gw_query_withdrawable_cash('CID1', {'accountId': 'U777777'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/external-cash-transfers/query/CID1')

        feed.gw_internal_cash_transfer('CID1', {'sourceAccountId': 'U777777'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/internal-cash-transfers/CID1')

        feed.gw_external_asset_transfer('CID1', {'transferType': 'ACATS'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/external-asset-transfers/CID1')

        feed.gw_internal_asset_transfer('CID1', {'sourceAccountId': 'U777777'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/internal-asset-transfers/CID1')

        feed.gw_query_instructions('CID1', {'accountId': 'U777777'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/instructions/query/CID1')

        feed.gw_get_instruction_status('INST88', 'CID1')
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/instructions/INST88/CID1')

        feed.gw_cancel_instruction('CID1', {'instructionId': 'INST88'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/instructions/cancel/CID1')

        feed.gw_get_statements({'accountId': 'U777777', 'startDate': '2026-01-01'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/statements')

        feed.gw_get_enumerations('wire-routing-codes')
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/enumerations/wire-routing-codes')

        feed.gw_get_participating_banks('CID1', params={'type': 'EDDA'})
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/participating-banks/CID1')

        feed.gw_get_request_status('REQ42')
        assert _last_call(mock_http)['url'].endswith('/gw/api/v1/requests/REQ42/status')

        with pytest.raises(ValueError, match='Invalid client_id'):
            feed.gw_close_account('bad/seg', {'accountId': 'U777777'})
    finally:
        feed.disconnect()

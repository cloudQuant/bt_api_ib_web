"""Scanner, Alerts, Watchlists, FYIs, FA Allocation, and /gw/api/v1 endpoints."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from bt_api_base.functions.utils import from_dict_get_int

from bt_api_ib_web.exchange_data import validate_url_segment


def _require_non_empty_str(name: str, value: Any) -> str:
    text = str(value or '').strip()
    if not text:
        raise ValueError(f'{name} is required')
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text):
        raise ValueError(f'Invalid {name}')
    return text


def _require_dict_payload(name: str, payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict) or not payload:
        raise ValueError(f'{name} must be a non-empty dict')
    return dict(payload)


class ScannerAlertsMixin:
    """Official IBKR Web API Scanner, Alerts, Watchlists, FYIs, FA, and GW endpoints."""

    _get: Callable[..., Any]
    _post: Callable[..., Any]
    _put: Callable[..., Any]
    _patch: Callable[..., Any]
    _delete: Callable[..., Any]
    _get_account_id: Callable[..., str]

    def _resolve_acct_path_id(
        self, account_id: str | None = None, extra_data: Any = None
    ) -> str:
        if account_id not in (None, ''):
            return validate_url_segment('account_id', account_id)
        return self._get_account_id(extra_data)

    # ── Market Scanner (IServer & HMDS) ──────────────────────────────────────
    def get_scanner_params(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Fetch IServer market scanner parameters via GET /iserver/scanner/params."""
        return self._get('/iserver/scanner/params')

    def run_scanner(
        self,
        instrument: str,
        scan_type: str,
        location: str,
        filter_list: list[dict[str, Any]] | None = None,
        size: int | str | None = None,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Run an IServer market scanner via POST /iserver/scanner/run."""
        payload: dict[str, Any] = {
            'instrument': _require_non_empty_str('instrument', instrument),
            'type': _require_non_empty_str('scan_type', scan_type),
            'location': _require_non_empty_str('location', location),
            'filter': list(filter_list) if filter_list else [],
        }
        if size not in (None, ''):
            payload['size'] = str(size).strip()
        if isinstance(extra_data, dict):
            for key in ('sec_type', 'secType'):
                if extra_data.get(key) not in (None, ''):
                    payload['sec_type'] = str(extra_data[key]).strip()
        resp = self._post('/iserver/scanner/run', json_data=payload)
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_scanner import IbScannerItemData

        return IbScannerItemData.from_scanner_response(resp)

    def get_hmds_scanner_params(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Fetch HMDS market scanner parameters via GET /hmds/scanner/params."""
        return self._get('/hmds/scanner/params')

    def run_hmds_scanner(
        self,
        instrument: str,
        scan_type: str,
        locations: str,
        sec_type: str | None = None,
        filters: list[dict[str, Any]] | None = None,
        max_items: int | None = None,
        delayed_locations: str | None = None,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Run an HMDS market scanner via POST /hmds/scanner/run."""
        inst = _require_non_empty_str('instrument', instrument)
        payload: dict[str, Any] = {
            'instrument': inst,
            'scanCode': _require_non_empty_str('scan_type', scan_type),
            'locations': _require_non_empty_str('locations', locations),
            'secType': str(sec_type).strip() if sec_type not in (None, '') else inst,
            'filters': list(filters) if filters else [],
        }
        if max_items is not None:
            parsed_max = from_dict_get_int({'v': max_items}, 'v')
            if parsed_max is None or parsed_max <= 0:
                raise ValueError('max_items must be a positive integer')
            payload['maxItems'] = parsed_max
        if delayed_locations not in (None, ''):
            payload['delayedLocations'] = _require_non_empty_str(
                'delayed_locations', delayed_locations
            )
        resp = self._post('/hmds/scanner/run', json_data=payload)
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_scanner import IbScannerItemData

        return IbScannerItemData.from_scanner_response(resp)

    # ── Price & Trading Alerts ───────────────────────────────────────────────
    def get_alerts(
        self, account_id: str | None = None, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """List alerts for an account via GET /iserver/account/{accountId}/alerts."""
        acct = self._resolve_acct_path_id(account_id, extra_data)
        return self._get(f'/iserver/account/{acct}/alerts')

    def create_or_modify_alert(
        self,
        alert_payload: dict[str, Any],
        account_id: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Create or modify an alert via POST /iserver/account/{accountId}/alert."""
        acct = self._resolve_acct_path_id(account_id, extra_data)
        body = _require_dict_payload('alert_payload', alert_payload)
        return self._post(f'/iserver/account/{acct}/alert', json_data=body)

    def get_alert_details(
        self,
        alert_id: int | str,
        alert_type: str = 'Q',
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch details of an alert via GET /iserver/account/alert/{alertId}."""
        safe_id = validate_url_segment('alert_id', alert_id)
        params: dict[str, Any] = {}
        if alert_type not in (None, ''):
            params['type'] = _require_non_empty_str('alert_type', alert_type)
        return self._get(f'/iserver/account/alert/{safe_id}', params=params or None)

    def activate_alert(
        self,
        alert_id: int | str,
        active: bool = True,
        account_id: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Activate or deactivate an alert via POST /iserver/account/{accountId}/alert/activate."""
        acct = self._resolve_acct_path_id(account_id, extra_data)
        safe_id = validate_url_segment('alert_id', alert_id)
        parsed_int = from_dict_get_int({'v': safe_id}, 'v')
        payload = {
            'alertId': parsed_int if parsed_int is not None else safe_id,
            'alertActive': 1 if bool(active) else 0,
        }
        return self._post(f'/iserver/account/{acct}/alert/activate', json_data=payload)

    def delete_alert(
        self,
        alert_id: int | str,
        account_id: str | None = None,
        body: dict[str, Any] | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Delete an alert (or 0 for all alerts) via DELETE /iserver/account/{accountId}/alert/{alertId}."""
        acct = self._resolve_acct_path_id(account_id, extra_data)
        safe_id = validate_url_segment('alert_id', alert_id)
        if body is not None:
            return self._delete(
                f'/iserver/account/{acct}/alert/{safe_id}', json_data=dict(body)
            )
        return self._delete(f'/iserver/account/{acct}/alert/{safe_id}')

    def get_mta_alert(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Retrieve Mobile Trading Assistant alert via GET /iserver/account/mta."""
        return self._get('/iserver/account/mta')

    # ── Watchlists ───────────────────────────────────────────────────────────
    def get_watchlists(
        self,
        scope: str | None = 'SC_USER_WATCHLIST',
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """List all watchlists via GET /iserver/watchlists."""
        params: dict[str, Any] = {}
        if scope not in (None, ''):
            params['SC'] = _require_non_empty_str('scope', scope)
        return self._get('/iserver/watchlists', params=params or None)

    def get_watchlist(
        self, watchlist_id: str | int, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Retrieve a single watchlist via GET /iserver/watchlist?id={id}."""
        safe_id = validate_url_segment('watchlist_id', watchlist_id)
        return self._get('/iserver/watchlist', params={'id': safe_id})

    def create_watchlist(
        self,
        watchlist_id: str | int,
        name: str,
        rows: list[dict[str, Any]],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Create or replace a watchlist via POST /iserver/watchlist."""
        safe_id = validate_url_segment('watchlist_id', watchlist_id)
        clean_name = _require_non_empty_str('name', name)
        if not isinstance(rows, list):
            raise ValueError('rows must be a list of watchlist row dicts')
        payload = {'id': safe_id, 'name': clean_name, 'rows': list(rows)}
        return self._post('/iserver/watchlist', json_data=payload)

    def delete_watchlist(
        self, watchlist_id: str | int, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Delete a watchlist via DELETE /iserver/watchlist?id={id}."""
        safe_id = validate_url_segment('watchlist_id', watchlist_id)
        return self._delete('/iserver/watchlist', params={'id': safe_id})

    # ── FYIs & Notifications ─────────────────────────────────────────────────
    def get_fyi_unread_number(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Fetch unread FYI notification count via GET /fyi/unreadnumber."""
        return self._get('/fyi/unreadnumber')

    def get_fyi_settings(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Fetch FYI subscription settings via GET /fyi/settings."""
        return self._get('/fyi/settings')

    def update_fyi_setting(
        self, typecode: str, enabled: bool, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Enable or disable an FYI typecode via POST /fyi/settings/{typecode}."""
        safe_code = validate_url_segment('typecode', typecode)
        return self._post(
            f'/fyi/settings/{safe_code}', json_data={'enabled': bool(enabled)}
        )

    def get_fyi_disclaimer(
        self, typecode: str, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch disclaimer text for an FYI typecode via GET /fyi/disclaimer/{typecode}."""
        safe_code = validate_url_segment('typecode', typecode)
        return self._get(f'/fyi/disclaimer/{safe_code}')

    def mark_fyi_disclaimer_read(
        self, typecode: str, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Acknowledge an FYI disclaimer via PUT /fyi/disclaimer/{typecode}."""
        safe_code = validate_url_segment('typecode', typecode)
        return self._put(f'/fyi/disclaimer/{safe_code}')

    def get_fyi_delivery_options(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Fetch FYI email/device delivery options via GET /fyi/deliveryoptions."""
        return self._get('/fyi/deliveryoptions')

    def update_fyi_email_option(
        self, enabled: bool, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Toggle FYI email delivery via PUT /fyi/deliveryoptions/email."""
        return self._put(
            '/fyi/deliveryoptions/email',
            params={'enabled': 'true' if bool(enabled) else 'false'},
        )

    def update_fyi_device_option(
        self,
        device_name: str,
        device_id: str,
        ui_name: str,
        enabled: bool = True,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Configure FYI push device option via POST /fyi/deliveryoptions/device."""
        payload = {
            'devicename': _require_non_empty_str('device_name', device_name),
            'deviceId': _require_non_empty_str('device_id', device_id),
            'uiName': _require_non_empty_str('ui_name', ui_name),
            'enabled': bool(enabled),
        }
        return self._post('/fyi/deliveryoptions/device', json_data=payload)

    def delete_fyi_device(
        self, device_id: str, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Delete an FYI push device via DELETE /fyi/deliveryoptions/{deviceId}."""
        safe_device = validate_url_segment('device_id', device_id)
        return self._delete(f'/fyi/deliveryoptions/{safe_device}')

    def get_fyi_notifications(
        self,
        max_count: int = 10,
        exclude: str | None = None,
        include: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch recent FYI notifications via GET /fyi/notifications."""
        parsed_max = from_dict_get_int({'v': max_count}, 'v')
        if parsed_max is None or parsed_max <= 0:
            raise ValueError('max_count must be a positive integer')
        params: dict[str, Any] = {'max': str(parsed_max)}
        if exclude not in (None, ''):
            params['exclude'] = _require_non_empty_str('exclude', exclude)
        if include not in (None, ''):
            params['include'] = _require_non_empty_str('include', include)
        return self._get('/fyi/notifications', params=params)

    def get_fyi_notifications_more(
        self, notification_id: str, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch older FYI notifications via GET /fyi/notifications/more?id={id}."""
        safe_id = validate_url_segment('notification_id', notification_id)
        return self._get('/fyi/notifications/more', params={'id': safe_id})

    def mark_fyi_notification_read(
        self, notification_id: str, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Mark an FYI notification as read via PUT /fyi/notifications/{notificationId}."""
        safe_id = validate_url_segment('notification_id', notification_id)
        return self._put(f'/fyi/notifications/{safe_id}')

    # ── Financial Advisor (FA) Allocation Management ─────────────────────────
    def get_allocation_accounts(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """List FA sub-accounts eligible for allocation via GET /iserver/account/allocation/accounts."""
        return self._get('/iserver/account/allocation/accounts')

    def get_allocation_groups(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """List FA allocation groups via GET /iserver/account/allocation/group."""
        return self._get('/iserver/account/allocation/group')

    def get_allocation_group_single(
        self, name: str, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch details of one FA allocation group via POST /iserver/account/allocation/group/single."""
        return self._post(
            '/iserver/account/allocation/group/single',
            json_data={'name': _require_non_empty_str('name', name)},
        )

    def create_allocation_group(
        self,
        name: str,
        accounts: list[Any],
        default_method: str = 'AvailableEquity',
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Create an FA allocation group via POST /iserver/account/allocation/group."""
        if not isinstance(accounts, list) or not accounts:
            raise ValueError('accounts must be a non-empty list')
        payload = {
            'name': _require_non_empty_str('name', name),
            'accounts': list(accounts),
            'default_method': _require_non_empty_str('default_method', default_method),
        }
        return self._post('/iserver/account/allocation/group', json_data=payload)

    def update_allocation_group(
        self,
        name: str,
        accounts: list[Any],
        default_method: str = 'AvailableEquity',
        prev_name: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Update an FA allocation group via PUT /iserver/account/allocation/group."""
        if not isinstance(accounts, list) or not accounts:
            raise ValueError('accounts must be a non-empty list')
        payload: dict[str, Any] = {
            'name': _require_non_empty_str('name', name),
            'accounts': list(accounts),
            'default_method': _require_non_empty_str('default_method', default_method),
        }
        if prev_name not in (None, ''):
            payload['prev_name'] = _require_non_empty_str('prev_name', prev_name)
        return self._put('/iserver/account/allocation/group', json_data=payload)

    def delete_allocation_group(
        self, name: str, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Delete an FA allocation group via POST /iserver/account/allocation/group/delete."""
        return self._post(
            '/iserver/account/allocation/group/delete',
            json_data={'name': _require_non_empty_str('name', name)},
        )

    def get_allocation_presets(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Retrieve FA allocation presets via GET /iserver/account/allocation/presets."""
        return self._get('/iserver/account/allocation/presets')

    def set_allocation_presets(
        self, presets: dict[str, Any], extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Save FA allocation presets via POST /iserver/account/allocation/presets."""
        return self._post(
            '/iserver/account/allocation/presets',
            json_data=_require_dict_payload('presets', presets),
        )

    # ── Account Management & Funding (/gw/api/v1/*) ──────────────────────────
    def gw_get_accounts(
        self, params: dict[str, Any] | None = None, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """List managed accounts via GET /gw/api/v1/accounts."""
        return self._get(
            '/gw/api/v1/accounts', params=dict(params) if params else None
        )

    def gw_create_account(
        self, payload: dict[str, Any], extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Submit account application via POST /gw/api/v1/accounts."""
        return self._post(
            '/gw/api/v1/accounts', json_data=_require_dict_payload('payload', payload)
        )

    def gw_update_accounts(
        self, payload: dict[str, Any], extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Modify account attributes via PATCH /gw/api/v1/accounts."""
        return self._patch(
            '/gw/api/v1/accounts', json_data=_require_dict_payload('payload', payload)
        )

    def gw_get_account_details(
        self, account_id: str | None = None, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Retrieve account details via GET /gw/api/v1/accounts/{accountId}/details."""
        acct = self._resolve_acct_path_id(account_id, extra_data)
        return self._get(f'/gw/api/v1/accounts/{acct}/details')

    def gw_get_account_status(
        self, account_id: str | None = None, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Retrieve account status via GET /gw/api/v1/accounts/{accountId}/status."""
        acct = self._resolve_acct_path_id(account_id, extra_data)
        return self._get(f'/gw/api/v1/accounts/{acct}/status')

    def gw_get_account_tasks(
        self, account_id: str | None = None, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Retrieve pending account tasks via GET /gw/api/v1/accounts/{accountId}/tasks."""
        acct = self._resolve_acct_path_id(account_id, extra_data)
        return self._get(f'/gw/api/v1/accounts/{acct}/tasks')

    def gw_get_login_messages(
        self,
        account_id: str | None = None,
        params: dict[str, Any] | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Retrieve account login messages via GET /gw/api/v1/accounts/{accountId}/login-messages."""
        acct = self._resolve_acct_path_id(account_id, extra_data)
        return self._get(
            f'/gw/api/v1/accounts/{acct}/login-messages',
            params=dict(params) if params else None,
        )

    def gw_close_account(
        self,
        client_id: str,
        payload: dict[str, Any],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Submit account closure instruction via POST /gw/api/v1/accounts/close/{clientId}."""
        safe_cid = validate_url_segment('client_id', client_id)
        return self._post(
            f'/gw/api/v1/accounts/close/{safe_cid}',
            json_data=_require_dict_payload('payload', payload),
        )

    def gw_create_bank_instruction(
        self,
        client_id: str,
        payload: dict[str, Any],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Create or delete a bank instruction via POST /gw/api/v1/bank-instructions/{clientId}."""
        safe_cid = validate_url_segment('client_id', client_id)
        return self._post(
            f'/gw/api/v1/bank-instructions/{safe_cid}',
            json_data=_require_dict_payload('payload', payload),
        )

    def gw_query_bank_instructions(
        self,
        client_id: str,
        payload: dict[str, Any],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Query bank instructions via POST /gw/api/v1/bank-instructions/query/{clientId}."""
        safe_cid = validate_url_segment('client_id', client_id)
        return self._post(
            f'/gw/api/v1/bank-instructions/query/{safe_cid}',
            json_data=_require_dict_payload('payload', payload),
        )

    def gw_external_cash_transfer(
        self,
        client_id: str,
        payload: dict[str, Any],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Submit deposit/withdrawal instruction via POST /gw/api/v1/external-cash-transfers/{clientId}."""
        safe_cid = validate_url_segment('client_id', client_id)
        return self._post(
            f'/gw/api/v1/external-cash-transfers/{safe_cid}',
            json_data=_require_dict_payload('payload', payload),
        )

    def gw_query_withdrawable_cash(
        self,
        client_id: str,
        payload: dict[str, Any],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Query withdrawable cash balances via POST /gw/api/v1/external-cash-transfers/query/{clientId}."""
        safe_cid = validate_url_segment('client_id', client_id)
        return self._post(
            f'/gw/api/v1/external-cash-transfers/query/{safe_cid}',
            json_data=_require_dict_payload('payload', payload),
        )

    def gw_internal_cash_transfer(
        self,
        client_id: str,
        payload: dict[str, Any],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Transfer cash internally via POST /gw/api/v1/internal-cash-transfers/{clientId}."""
        safe_cid = validate_url_segment('client_id', client_id)
        return self._post(
            f'/gw/api/v1/internal-cash-transfers/{safe_cid}',
            json_data=_require_dict_payload('payload', payload),
        )

    def gw_external_asset_transfer(
        self,
        client_id: str,
        payload: dict[str, Any],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Transfer positions externally via POST /gw/api/v1/external-asset-transfers/{clientId}."""
        safe_cid = validate_url_segment('client_id', client_id)
        return self._post(
            f'/gw/api/v1/external-asset-transfers/{safe_cid}',
            json_data=_require_dict_payload('payload', payload),
        )

    def gw_internal_asset_transfer(
        self,
        client_id: str,
        payload: dict[str, Any],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Transfer positions internally via POST /gw/api/v1/internal-asset-transfers/{clientId}."""
        safe_cid = validate_url_segment('client_id', client_id)
        return self._post(
            f'/gw/api/v1/internal-asset-transfers/{safe_cid}',
            json_data=_require_dict_payload('payload', payload),
        )

    def gw_query_instructions(
        self,
        client_id: str,
        payload: dict[str, Any],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Query funding/account instructions via POST /gw/api/v1/instructions/query/{clientId}."""
        safe_cid = validate_url_segment('client_id', client_id)
        return self._post(
            f'/gw/api/v1/instructions/query/{safe_cid}',
            json_data=_require_dict_payload('payload', payload),
        )

    def gw_get_instruction_status(
        self,
        instruction_id: str | int,
        client_id: str,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch instruction status via GET /gw/api/v1/instructions/{instructionId}/{clientId}."""
        safe_inst = validate_url_segment('instruction_id', instruction_id)
        safe_cid = validate_url_segment('client_id', client_id)
        return self._get(f'/gw/api/v1/instructions/{safe_inst}/{safe_cid}')

    def gw_cancel_instruction(
        self,
        client_id: str,
        payload: dict[str, Any],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Cancel a pending instruction via POST /gw/api/v1/instructions/cancel/{clientId}."""
        safe_cid = validate_url_segment('client_id', client_id)
        return self._post(
            f'/gw/api/v1/instructions/cancel/{safe_cid}',
            json_data=_require_dict_payload('payload', payload),
        )

    def gw_get_statements(
        self, payload: dict[str, Any], extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch account statements via POST /gw/api/v1/statements."""
        return self._post(
            '/gw/api/v1/statements', json_data=_require_dict_payload('payload', payload)
        )

    def gw_get_enumerations(
        self,
        enumeration_type: str,
        params: dict[str, Any] | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch Account Management enumeration values via GET /gw/api/v1/enumerations/{enumerationType}."""
        safe_enum = validate_url_segment('enumeration_type', enumeration_type)
        return self._get(
            f'/gw/api/v1/enumerations/{safe_enum}',
            params=dict(params) if params else None,
        )

    def gw_get_participating_banks(
        self,
        client_id: str,
        params: dict[str, Any] | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """List participating EDDA/ACH banks via GET /gw/api/v1/participating-banks/{clientId}."""
        safe_cid = validate_url_segment('client_id', client_id)
        return self._get(
            f'/gw/api/v1/participating-banks/{safe_cid}',
            params=dict(params) if params else None,
        )

    def gw_get_request_status(
        self,
        request_id: str | int,
        params: dict[str, Any] | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Poll Account Management request status via GET /gw/api/v1/requests/{requestId}/status."""
        safe_req = validate_url_segment('request_id', request_id)
        return self._get(
            f'/gw/api/v1/requests/{safe_req}/status',
            params=dict(params) if params else None,
        )

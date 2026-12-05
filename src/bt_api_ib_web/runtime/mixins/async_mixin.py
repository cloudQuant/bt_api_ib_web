"""Async REST mixin for Interactive Brokers Web API feeds."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

from bt_api_base.exceptions import QueueNotInitializedError, RequestFailedError
from bt_api_base.functions.utils import from_dict_get_int

from bt_api_ib_web.exchange_data import validate_url_segment


class AsyncFeedMixin:
    """Asynchronous request execution and queue callbacks modeled on bt_api_okx & bt_api_binance."""

    asset_type: str
    base_url: str
    account_id: str | None
    data_queue: Any
    request_logger: Any
    _params: Any
    _http_client: Any
    _loaded_cookies: dict[str, str]
    _subscribed_conids: set[int]
    _build_headers: Callable[[], dict[str, str]]
    _maybe_switch_local_protocol: Callable[[RequestFailedError], bool]
    _sanitize_exc: Callable[[Any], str]
    _get_account_id: Callable[..., str]
    _build_order_payload: Callable[..., dict[str, Any]]
    _build_batch_order_list: Callable[..., list[dict[str, Any]]]
    submit: Callable[..., None]

    def push_data_to_queue(self, data: Any) -> None:
        """Push asynchronous response data into data_queue."""
        if self.data_queue is not None:
            self.data_queue.put(data)
        else:
            raise QueueNotInitializedError('data_queue')

    def async_callback(self, future: Any) -> None:
        """Handle completion of background async tasks and enqueue results."""
        try:
            result = future.result()
            self.push_data_to_queue(result)
        except Exception as exc:
            self.request_logger.warning('async_callback::%s', self._sanitize_exc(exc))

    def submit_async(self, coro: Coroutine[Any, Any, Any]) -> None:
        """Schedule a coroutine onto AsyncBase's background event loop with async_callback."""
        self.submit(coro, callback=self.async_callback)

    async def async_request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        json_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Perform an asynchronous HTTP request via Feed._http_client.async_request."""
        headers = self._build_headers()
        extra_headers = kwargs.pop('headers', None)
        if isinstance(extra_headers, dict):
            headers.update(extra_headers)
        request_cookies = dict(kwargs.pop('cookies', {}) or {})
        if getattr(self, '_loaded_cookies', None):
            request_cookies = {**self._loaded_cookies, **request_cookies}
        base = str(self.base_url or '').rstrip('/')
        attempted_fallback = False
        while True:
            assert self._http_client is not None
            try:
                return await self._http_client.async_request(
                    method=method,
                    url=f'{base}{endpoint}',
                    headers=headers,
                    params=params,
                    json_data=json_data,
                    cookies=request_cookies,
                    **kwargs,
                )
            except RequestFailedError as exc:
                if attempted_fallback or not self._maybe_switch_local_protocol(exc):
                    raise
                base = str(self.base_url or '').rstrip('/')
                attempted_fallback = True

    async def _async_resolve_conid_param(
        self, symbol: Any, extra_data: Any = None
    ) -> int:
        from bt_api_ib_web.containers.ib._base import _first_present
        from bt_api_ib_web.runtime.feed import (
            _coerce_positive_conid,
            _first_contract,
            _first_stock_contract,
        )

        if isinstance(symbol, bool):
            raise ValueError('Invalid symbol: boolean is not a valid symbol or conid')
        if isinstance(extra_data, dict) and extra_data.get('conid') not in (None, ''):
            explicit_conid = _coerce_positive_conid(extra_data['conid'])
            if explicit_conid is None:
                raise ValueError(f'Invalid conid: {extra_data["conid"]!r}')
            return explicit_conid
        if isinstance(symbol, int):
            if symbol <= 0:
                raise ValueError(f'Invalid conid: {symbol}')
            return symbol
        text = str(symbol or '').strip()
        if not text:
            raise ValueError('symbol is required')
        if text.lstrip('+-').isdigit():
            numeric = int(text)
            if numeric <= 0:
                raise ValueError(f'Invalid conid: {symbol!r}')
            return numeric

        sec_type = str(getattr(self, 'asset_type', 'STK') or 'STK').strip().upper()
        if sec_type == 'STK':
            stocks_resp = await self.async_request(
                'GET', '/trsrv/stocks', params={'symbols': text}
            )
            stock_contract = _first_stock_contract(text, stocks_resp)
            stock_conid = _coerce_positive_conid(
                _first_present(stock_contract, 'conid', 'con_id', 'contract_id')
            )
            if stock_conid is not None:
                return stock_conid

        secdef_resp = await self.async_request(
            'GET',
            '/iserver/secdef/search',
            params={'symbol': text, 'secType': sec_type},
        )
        contract = _first_contract(secdef_resp)
        resolved = _coerce_positive_conid(
            _first_present(contract, 'conid', 'con_id', 'contract_id')
        )
        if resolved is None:
            raise ValueError(f'Cannot resolve conid for symbol: {symbol}')
        return resolved

    async def _async_handle_order_reply(
        self, response: Any, *, auto_confirm: bool = True, max_replies: int = 5
    ) -> Any:
        if not auto_confirm:
            return response
        seen_ids: set[str] = set()
        current = response
        for _ in range(max(0, max_replies)):
            if not (isinstance(current, list) and current):
                break
            first = current[0]
            if not (isinstance(first, dict) and 'id' in first and 'message' in first):
                break
            reply_id = validate_url_segment('reply_id', first['id'])
            if reply_id in seen_ids:
                break
            seen_ids.add(reply_id)
            current = await self.async_request(
                'POST', f'/iserver/reply/{reply_id}', json_data={'confirmed': True}
            )
        return current

    # ── Async Public Methods (enqueued via AsyncBase.submit) ─────────────────
    def async_get_server_time(self, extra_data: Any = None, **kwargs: Any) -> None:
        """Asynchronously ping /tickle and push server/session info to data_queue."""
        self.submit_async(self.async_request('POST', '/tickle'))

    def async_get_exchange_info(
        self, symbol: Any = None, extra_data: Any = None, **kwargs: Any
    ) -> None:
        """Asynchronously query contract/exchange info and push to data_queue."""

        async def _run() -> Any:
            if symbol in (None, '', 'ALL'):
                exchange = str(
                    kwargs.get('exchange')
                    or (
                        extra_data.get('exchange')
                        if isinstance(extra_data, dict)
                        else ''
                    )
                    or 'NASDAQ'
                ).strip()
                sec_type = str(
                    kwargs.get('asset_class')
                    or getattr(self, 'asset_type', 'STK')
                    or 'STK'
                ).strip().upper()
                return await self.async_request(
                    'GET',
                    '/trsrv/all-conids',
                    params={'exchange': exchange, 'assetClass': sec_type},
                )
            conid = await self._async_resolve_conid_param(symbol, extra_data)
            return await self.async_request(
                'GET', f'/iserver/contract/{conid}/info-and-rules'
            )

        self.submit_async(_run())

    def async_get_tick(
        self, symbol: Any, extra_data: Any = None, **kwargs: Any
    ) -> None:
        """Asynchronously fetch market data snapshot and push to data_queue."""

        async def _run() -> Any:
            conid = await self._async_resolve_conid_param(symbol, extra_data)
            raw_fields = kwargs.get('fields', self._params.default_snapshot_fields)
            requested_fields = [
                str(item).strip() for item in raw_fields if str(item).strip()
            ]
            params = {'conids': str(conid), 'fields': ','.join(requested_fields)}
            response = await self.async_request(
                'GET', '/iserver/marketdata/snapshot', params=params
            )
            first_row = (
                response[0] if isinstance(response, list) and response else response
            )
            has_quote = isinstance(first_row, dict) and any(
                field in first_row and first_row[field] not in (None, '')
                for field in requested_fields
            )
            if requested_fields and not has_quote:
                delay = float(kwargs.get('preflight_delay', 0.5))
                if delay > 0:
                    await asyncio.sleep(delay)
                response = await self.async_request(
                    'GET', '/iserver/marketdata/snapshot', params=params
                )
                first_row = (
                    response[0] if isinstance(response, list) and response else response
                )
            self._subscribed_conids.add(int(conid))
            return first_row

        self.submit_async(_run())

    def async_get_depth(
        self, symbol: Any, count: int = 5, extra_data: Any = None, **kwargs: Any
    ) -> None:
        """Asynchronously fetch top-of-book bid/ask snapshot and push to data_queue."""
        self.async_get_tick(
            symbol,
            extra_data=extra_data,
            **{**kwargs, 'fields': ['84', '85', '86', '88']},
        )

    def async_get_kline(
        self,
        symbol: Any,
        period: Any,
        count: int = 100,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> None:
        """Asynchronously fetch historical bars and push to data_queue."""
        from bt_api_ib_web.runtime.feed import _derive_ib_history_period

        if isinstance(count, bool):
            raise ValueError('count must be a positive integer')
        bar_count = 100 if count is None else int(count)
        if bar_count <= 0:
            raise ValueError('count must be a positive integer')
        bar_size = str(
            kwargs.get('bar') or self._params.kline_periods.get(period, period)
        ).strip()
        if not bar_size:
            raise ValueError('period/bar is required')
        explicit_duration = kwargs.get('duration') or (
            extra_data.get('period')
            if isinstance(extra_data, dict) and extra_data.get('period') not in (None, '')
            else None
        )
        history_period = (
            str(explicit_duration).strip()
            if explicit_duration
            else _derive_ib_history_period(str(period), bar_size, bar_count)
        )

        async def _run() -> Any:
            conid = await self._async_resolve_conid_param(symbol, extra_data)
            params: dict[str, Any] = {
                'conid': str(conid),
                'period': history_period,
                'bar': bar_size,
            }
            start_time = kwargs.get('start_time')
            if start_time not in (None, ''):
                params['startTime'] = str(start_time)
            outside_rth = kwargs.get(
                'outside_rth',
                extra_data.get('outside_rth') if isinstance(extra_data, dict) else None,
            )
            if outside_rth is not None:
                params['outsideRth'] = 'true' if bool(outside_rth) else 'false'
            return await self.async_request(
                'GET', '/iserver/marketdata/history', params=params
            )

        self.submit_async(_run())

    def async_make_order(
        self,
        symbol: Any,
        volume: Any,
        price: Any = None,
        order_type: str = 'buy-limit',
        offset: str = 'open',
        post_only: bool = False,
        client_order_id: Any = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> None:
        """Asynchronously place an order and push response to data_queue."""
        account_id = self._get_account_id(extra_data)
        auto_confirm = bool(
            extra_data.get('auto_confirm', True)
            if isinstance(extra_data, dict)
            else kwargs.get('auto_confirm', True)
        )

        async def _run() -> Any:
            ext = dict(extra_data) if isinstance(extra_data, dict) else {}
            if not ext.get('conidex') and ext.get('conid') in (None, ''):
                ext['conid'] = await self._async_resolve_conid_param(symbol, ext)
            order = self._build_order_payload(
                symbol=symbol,
                volume=volume,
                price=price,
                order_type=order_type,
                client_order_id=client_order_id,
                extra_data=ext,
            )
            resp = await self.async_request(
                'POST',
                f'/iserver/account/{account_id}/orders',
                json_data={'orders': [order]},
            )
            return await self._async_handle_order_reply(resp, auto_confirm=auto_confirm)

        self.submit_async(_run())

    def async_make_orders(
        self, orders: list[dict[str, Any]], extra_data: Any = None, **kwargs: Any
    ) -> None:
        """Asynchronously place a batch/bracket order list and push response to data_queue."""
        account_id = self._get_account_id(extra_data)
        built_orders = self._build_batch_order_list(orders, extra_data=extra_data)
        auto_confirm = bool(
            extra_data.get('auto_confirm', True)
            if isinstance(extra_data, dict)
            else kwargs.get('auto_confirm', True)
        )

        async def _run() -> Any:
            resp = await self.async_request(
                'POST',
                f'/iserver/account/{account_id}/orders',
                json_data={'orders': built_orders},
            )
            return await self._async_handle_order_reply(resp, auto_confirm=auto_confirm)

        self.submit_async(_run())

    def async_modify_order(
        self,
        symbol: Any,
        order_id: Any,
        volume: Any = None,
        price: Any = None,
        order_type: str = 'buy-limit',
        aux_price: Any = None,
        tif: str | None = None,
        client_order_id: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> None:
        """Asynchronously modify an existing order and push response to data_queue."""
        account_id = self._get_account_id(extra_data)
        safe_order_id = validate_url_segment('order_id', order_id)
        auto_confirm = bool(
            extra_data.get('auto_confirm', True)
            if isinstance(extra_data, dict)
            else kwargs.get('auto_confirm', True)
        )

        async def _run() -> Any:
            ext = dict(extra_data) if isinstance(extra_data, dict) else {}
            if aux_price is not None:
                ext['aux_price'] = aux_price
            if tif not in (None, ''):
                ext['tif'] = tif
            if not ext.get('conidex') and ext.get('conid') in (None, ''):
                ext['conid'] = await self._async_resolve_conid_param(symbol, ext)
            payload = self._build_order_payload(
                symbol=symbol,
                volume=volume,
                price=price,
                order_type=order_type,
                client_order_id=client_order_id,
                extra_data=ext,
            )
            resp = await self.async_request(
                'POST',
                f'/iserver/account/{account_id}/order/{safe_order_id}',
                json_data=payload,
            )
            return await self._async_handle_order_reply(resp, auto_confirm=auto_confirm)

        self.submit_async(_run())

    def async_preview_order(
        self,
        symbol: Any = None,
        volume: Any = None,
        price: Any = None,
        order_type: str = 'buy-limit',
        client_order_id: str | None = None,
        orders: list[dict[str, Any]] | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> None:
        """Asynchronously preview order margin/commission via whatif endpoint."""
        account_id = self._get_account_id(extra_data)

        async def _run() -> Any:
            if orders is not None:
                order_list = self._build_batch_order_list(orders, extra_data=extra_data)
            else:
                ext = dict(extra_data) if isinstance(extra_data, dict) else {}
                if not ext.get('conidex') and ext.get('conid') in (None, ''):
                    ext['conid'] = await self._async_resolve_conid_param(symbol, ext)
                order_list = [
                    self._build_order_payload(
                        symbol=symbol,
                        volume=volume,
                        price=price,
                        order_type=order_type,
                        client_order_id=client_order_id,
                        extra_data=ext,
                    )
                ]
            return await self.async_request(
                'POST',
                f'/iserver/account/{account_id}/orders/whatif',
                json_data={'orders': order_list},
            )

        self.submit_async(_run())

    def async_cancel_order(
        self, symbol: Any, order_id: Any, extra_data: Any = None, **kwargs: Any
    ) -> None:
        """Asynchronously cancel an order and push response to data_queue."""
        account_id = self._get_account_id(extra_data)
        safe_order_id = validate_url_segment('order_id', order_id)
        self.submit_async(
            self.async_request('DELETE', f'/iserver/account/{account_id}/order/{safe_order_id}')
        )

    def async_cancel_all(
        self, symbol: Any = None, extra_data: Any = None, **kwargs: Any
    ) -> None:
        """Asynchronously cancel all open orders (optionally filtered by symbol)."""
        from bt_api_ib_web.containers.ib._base import _first_present, _first_text
        from bt_api_ib_web.runtime.feed import _coerce_positive_conid

        account_id = self._get_account_id(extra_data)
        params: dict[str, Any] = {'force': 'true', 'accountId': account_id}
        if isinstance(extra_data, dict) and 'filters' in extra_data:
            params['filters'] = extra_data['filters']
        target_symbol = (
            str(symbol).strip().upper() if symbol not in (None, '', 'ALL') else None
        )
        target_conid = (
            _coerce_positive_conid(extra_data.get('conid'))
            if isinstance(extra_data, dict)
            else None
        ) or (_coerce_positive_conid(symbol) if target_symbol else None)
        terminal_statuses = {
            'filled',
            'cancelled',
            'canceled',
            'apicancelled',
            'inactive',
            'expired',
        }

        async def _run() -> list[Any]:
            payload = await self.async_request(
                'GET', '/iserver/account/orders', params=params
            )
            rows = (
                payload.get('orders', [])
                if isinstance(payload, dict)
                else (payload if isinstance(payload, list) else [])
            )
            results: list[Any] = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                if _first_text(row, 'status', 'order_status').lower() in terminal_statuses:
                    continue
                if target_symbol is not None:
                    row_conid = _coerce_positive_conid(row.get('conid'))
                    row_sym = _first_text(row, 'ticker', 'symbol', 'localSymbol').upper()
                    if target_conid is not None:
                        if row_conid != target_conid and row_sym != target_symbol:
                            continue
                    elif row_sym != target_symbol:
                        continue
                oid = _first_present(row, 'orderId', 'order_id')
                if oid is not None:
                    safe_oid = validate_url_segment('order_id', oid)
                    results.append(
                        await self.async_request(
                            'DELETE', f'/iserver/account/{account_id}/order/{safe_oid}'
                        )
                    )
            return results

        self.submit_async(_run())

    def async_query_order(
        self, symbol: Any, order_id: Any, extra_data: Any = None, **kwargs: Any
    ) -> None:
        """Asynchronously query order status and push response to data_queue."""
        safe_order_id = validate_url_segment('order_id', order_id)
        self.submit_async(
            self.async_request('GET', f'/iserver/account/order/status/{safe_order_id}')
        )

    def async_get_open_orders(
        self, symbol: Any = None, extra_data: Any = None, **kwargs: Any
    ) -> None:
        """Asynchronously query open orders and push response to data_queue."""
        params: dict[str, Any] = {'force': 'true'}
        account_override = (
            extra_data.get('account_id')
            if isinstance(extra_data, dict) and extra_data.get('account_id')
            else getattr(self, 'account_id', None)
        )
        if account_override:
            params['accountId'] = validate_url_segment('account_id', account_override)
        if isinstance(extra_data, dict) and 'filters' in extra_data:
            params['filters'] = extra_data['filters']
        self.submit_async(
            self.async_request('GET', '/iserver/account/orders', params=params)
        )

    def async_get_deals(
        self,
        symbol: Any = None,
        count: int = 100,
        start_time: Any = None,
        end_time: Any = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> None:
        """Asynchronously query recent executions/trades and push response to data_queue."""
        params: dict[str, Any] = {}
        account_override = (
            extra_data.get('account_id')
            if isinstance(extra_data, dict) and extra_data.get('account_id')
            else getattr(self, 'account_id', None)
        )
        if account_override:
            params['accountId'] = validate_url_segment('account_id', account_override)
        days = kwargs.get(
            'days', extra_data.get('days') if isinstance(extra_data, dict) else None
        )
        if days not in (None, ''):
            parsed_days = from_dict_get_int({'v': days}, 'v')
            if parsed_days is None or parsed_days <= 0:
                raise ValueError('days must be a positive integer')
            params['days'] = str(parsed_days)
        self.submit_async(
            self.async_request('GET', '/iserver/account/trades', params=params or None)
        )

    def async_get_account(
        self, symbol: Any = 'ALL', extra_data: Any = None, **kwargs: Any
    ) -> None:
        """Asynchronously query account summary and push response to data_queue."""
        acct = self._get_account_id(extra_data)
        self.submit_async(self.async_request('GET', f'/iserver/account/{acct}/summary'))

    def async_get_balance(
        self, symbol: Any = None, extra_data: Any = None, **kwargs: Any
    ) -> None:
        """Asynchronously query account balance summary and push response to data_queue."""
        acct = self._get_account_id(extra_data)
        self.submit_async(self.async_request('GET', f'/iserver/account/{acct}/summary'))

    def async_get_position(
        self, symbol: str | None = None, extra_data: Any = None, **kwargs: Any
    ) -> None:
        """Asynchronously query portfolio positions and push response to data_queue."""
        from bt_api_ib_web.containers.ib._base import _first_text
        from bt_api_ib_web.runtime.feed import _coerce_positive_conid

        account_id = self._get_account_id(extra_data)
        raw_page_id = kwargs.get(
            'page_id',
            extra_data.get('page_id', 0) if isinstance(extra_data, dict) else 0,
        )
        page_id = from_dict_get_int({'v': raw_page_id}, 'v')
        if page_id is None or page_id < 0:
            raise ValueError(f'Invalid page_id: {raw_page_id!r}')

        async def _run() -> Any:
            positions = await self.async_request(
                'GET', f'/portfolio/{account_id}/positions/{page_id}'
            )
            if symbol not in (None, '', 'ALL') and isinstance(positions, list):
                target = str(symbol).strip().upper()
                target_conid = _coerce_positive_conid(symbol)
                return [
                    row
                    for row in positions
                    if isinstance(row, dict)
                    and (
                        (
                            target_conid is not None
                            and _coerce_positive_conid(row.get('conid')) == target_conid
                        )
                        or _first_text(row, 'ticker', 'symbol', 'contractDesc').upper()
                        == target
                    )
                ]
            return positions

        self.submit_async(_run())

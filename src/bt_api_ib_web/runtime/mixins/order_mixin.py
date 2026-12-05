"""Order modification, What-If preview, prompt reply, and warning suppression mixin."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from bt_api_base.functions.utils import update_extra_data

from bt_api_ib_web.exchange_data import IbWebExchangeData, validate_url_segment


class OrderMixin:
    """Official IBKR Web API Order Modification, Preview (What-If), and Suppression APIs."""

    _params: IbWebExchangeData
    _post: Callable[..., Any]
    _get_account_id: Callable[..., str]
    _build_order_payload: Callable[..., dict[str, Any]]
    _handle_order_reply: Callable[..., Any]

    def _build_batch_order_list(
        self, orders: list[dict[str, Any]], extra_data: Any = None
    ) -> list[dict[str, Any]]:
        if not isinstance(orders, list) or not orders:
            raise ValueError('orders must be a non-empty list')
        built_orders: list[dict[str, Any]] = []
        base_extra = extra_data if isinstance(extra_data, dict) else None
        for spec in orders:
            if not isinstance(spec, dict):
                raise ValueError('Each batch order item must be a dict')
            spec_extra = spec.get('extra_data')
            item_extra = update_extra_data(
                base_extra, **(spec_extra if isinstance(spec_extra, dict) else {})
            )
            for opt_key in (
                'tif',
                'aux_price',
                'conid',
                'conidex',
                'side',
                'parentId',
                'parent_id',
                'ocaGroup',
                'oca_group',
                'cashQty',
                'cash_qty',
                'fxQty',
                'fx_qty',
                'isCcyConv',
                'is_ccy_conv',
                'trailingAmt',
                'trailing_amt',
                'trailingType',
                'trailing_type',
                'strategy',
                'strategyParameters',
                'strategy_parameters',
                'outsideRTH',
                'outside_rth',
                'useAdaptive',
                'use_adaptive',
            ):
                if opt_key in spec and opt_key not in item_extra:
                    item_extra[opt_key] = spec[opt_key]
            built_orders.append(
                self._build_order_payload(
                    symbol=spec.get('symbol', spec.get('conid')),
                    volume=spec.get('volume', spec.get('quantity')),
                    price=spec.get('price'),
                    order_type=str(
                        spec.get('order_type', spec.get('orderType', 'buy-limit'))
                    ),
                    client_order_id=spec.get('client_order_id', spec.get('cOID')),
                    extra_data=item_extra,
                )
            )
        return built_orders

    def modify_order(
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
    ) -> Any:
        """Modify an existing unfilled order via POST /iserver/account/{accountId}/order/{orderId}."""
        account_id = self._get_account_id(extra_data)
        safe_order_id = validate_url_segment('order_id', order_id)
        merged_extra = update_extra_data(
            extra_data if isinstance(extra_data, dict) else None
        )
        if aux_price is not None:
            merged_extra['aux_price'] = aux_price
        if tif not in (None, ''):
            merged_extra['tif'] = tif
        payload = self._build_order_payload(
            symbol=symbol,
            volume=volume,
            price=price,
            order_type=order_type,
            client_order_id=client_order_id,
            extra_data=merged_extra,
        )
        auto_confirm = bool(
            merged_extra.get('auto_confirm', kwargs.get('auto_confirm', True))
        )
        response = self._post(
            f'/iserver/account/{account_id}/order/{safe_order_id}',
            json_data=payload,
        )
        return self._handle_order_reply(response, auto_confirm=auto_confirm)

    def amend_order(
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
    ) -> Any:
        """Alias of modify_order matching bt_api_okx amend_order convention."""
        return self.modify_order(
            symbol=symbol,
            order_id=order_id,
            volume=volume,
            price=price,
            order_type=order_type,
            aux_price=aux_price,
            tif=tif,
            client_order_id=client_order_id,
            extra_data=extra_data,
            **kwargs,
        )

    def preview_order(
        self,
        symbol: Any = None,
        volume: Any = None,
        price: Any = None,
        order_type: str = 'buy-limit',
        client_order_id: str | None = None,
        orders: list[dict[str, Any]] | None = None,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Preview margin, equity, and commission impact via POST /iserver/account/{accountId}/orders/whatif."""
        account_id = self._get_account_id(extra_data)
        if orders is not None:
            built_orders = self._build_batch_order_list(orders, extra_data=extra_data)
        else:
            built_orders = [
                self._build_order_payload(
                    symbol=symbol,
                    volume=volume,
                    price=price,
                    order_type=order_type,
                    client_order_id=client_order_id,
                    extra_data=extra_data,
                )
            ]
        resp = self._post(
            f'/iserver/account/{account_id}/orders/whatif',
            json_data={'orders': built_orders},
        )
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_whatif import IbWhatIfData

        return IbWhatIfData(
            resp,
            symbol_name=symbol,
            asset_type=getattr(self, 'asset_type', 'STK'),
        ).init_data()

    def whatif_order(
        self,
        symbol: Any = None,
        volume: Any = None,
        price: Any = None,
        order_type: str = 'buy-limit',
        client_order_id: str | None = None,
        orders: list[dict[str, Any]] | None = None,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Alias for preview_order matching IBKR What-If endpoint naming."""
        return self.preview_order(
            symbol=symbol,
            volume=volume,
            price=price,
            order_type=order_type,
            client_order_id=client_order_id,
            orders=orders,
            extra_data=extra_data,
            as_container=as_container,
            **kwargs,
        )

    def reply_order_question(
        self,
        reply_id: Any,
        confirmed: bool = True,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Explicitly confirm or reject an order warning prompt via POST /iserver/reply/{replyId}."""
        safe_reply_id = validate_url_segment('reply_id', reply_id)
        return self._post(
            f'/iserver/reply/{safe_reply_id}',
            json_data={'confirmed': bool(confirmed)},
        )

    def respond_server_prompt(
        self,
        order_id: Any,
        req_id: Any,
        text: str = '',
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Respond to an IServer notification prompt via POST /iserver/notification."""
        safe_order_id = validate_url_segment('order_id', order_id)
        safe_req_id = validate_url_segment('req_id', req_id)
        payload = {
            'orderId': int(safe_order_id) if safe_order_id.isdigit() else safe_order_id,
            'reqId': safe_req_id,
            'text': str(text),
        }
        return self._post('/iserver/notification', json_data=payload)

    def suppress_messages(
        self,
        message_ids: str | Sequence[str],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Suppress specified order precaution messageIds via POST /iserver/questions/suppress."""
        raw_items = (
            [message_ids] if isinstance(message_ids, str) else list(message_ids)
        )
        cleaned = [
            validate_url_segment('message_id', item)
            for item in raw_items
            if str(item).strip()
        ]
        if not cleaned:
            raise ValueError('message_ids must contain at least one non-empty ID')
        return self._post(
            '/iserver/questions/suppress', json_data={'messageIds': cleaned}
        )

    def reset_suppressed_messages(
        self, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Reset all suppressed order precaution messages via POST /iserver/questions/suppress/reset."""
        return self._post('/iserver/questions/suppress/reset', json_data={})

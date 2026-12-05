"""Typed order container for Interactive Brokers TWS and Client Portal payloads."""
from __future__ import annotations

from typing import Any

from bt_api_base.containers.orders.order import OrderData, OrderStatus

from bt_api_ib_web.containers.ib._base import (
    _first_present,
    _first_text,
    _IbContainerMixin,
    _to_float,
)

IB_ORDER_STATUS_MAP = {
    'PendingSubmit': OrderStatus.SUBMITTED,
    'PendingCancel': OrderStatus.SUBMITTED,
    'PreSubmitted': OrderStatus.SUBMITTED,
    'Submitted': OrderStatus.ACCEPTED,
    'PartiallyFilled': OrderStatus.PARTIAL,
    'ApiPending': OrderStatus.SUBMITTED,
    'ApiCancelled': OrderStatus.CANCELED,
    'Cancelled': OrderStatus.CANCELED,
    'Canceled': OrderStatus.CANCELED,
    'Filled': OrderStatus.COMPLETED,
    'Inactive': OrderStatus.REJECTED,
    'Expired': OrderStatus.EXPIRED,
}

_CASEFOLD_ORDER_STATUS_MAP = {
    key.lower(): status for key, status in IB_ORDER_STATUS_MAP.items()
}


class IbOrderData(_IbContainerMixin, OrderData):
    """Order container inheriting bt_api_base OrderData."""

    def __init__(
        self,
        order_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: Any = False,
    ) -> None:
        super().__init__(order_info, has_been_json_encoded=bool(has_been_json_encoded))
        self._init_ib_meta(symbol_name=symbol_name, asset_type=asset_type)
        self.order_id_val: int | str | None = None
        self.perm_id: int | str | None = None
        self.client_order_id_val: int | str | None = None
        self.client_id: int | str | None = None
        self.contract_symbol: str | None = None
        self.action: str | None = None
        self.total_quantity = 0.0
        self.order_type_val: str | None = None
        self.lmt_price = 0.0
        self.aux_price = 0.0
        self.tif: str | None = None
        self.oca_group: str | None = None
        self.status_val: OrderStatus | None = None
        self.filled = 0.0
        self.remaining = 0.0
        self.avg_fill_price = 0.0
        self.last_fill_time: str | None = None

    def init_data(self) -> IbOrderData:
        """Parse order attributes idempotently."""
        if self._initialized:
            return self
        info = self.order_info if isinstance(self.order_info, dict) else {}
        self.order_id_val = _first_present(info, 'orderId', 'order_id')
        self.perm_id = _first_present(info, 'permId', 'perm_id')
        self.client_order_id_val = _first_present(
            info, 'cOID', 'order_ref', 'clientOrderId', 'permId', 'perm_id'
        )
        self.client_id = _first_present(info, 'clientId', 'client_id')
        self.contract_symbol = _first_text(info, 'symbol', 'ticker', 'localSymbol') or (
            str(self.symbol_name) if self.symbol_name else None
        )
        raw_action = _first_text(info, 'action', 'side').upper()
        if raw_action in {'SELL', 'SLD', 'S'}:
            self.action = 'SELL'
        elif raw_action in {'BUY', 'BOT', 'B'}:
            self.action = 'BUY'
        else:
            self.action = raw_action or 'BUY'

        self.filled = _to_float(_first_present(info, 'filled', 'filledQuantity', 'cumFill'))
        self.remaining = _to_float(
            _first_present(info, 'remaining', 'remainingQuantity', 'leavesQty')
        )
        raw_qty = _first_present(info, 'totalQuantity', 'totalSize', 'quantity', 'origQty')
        if raw_qty is not None:
            self.total_quantity = _to_float(raw_qty)
        elif self.filled or self.remaining:
            self.total_quantity = self.filled + self.remaining
        else:
            self.total_quantity = 0.0

        self.order_type_val = (
            _first_text(info, 'orderType', 'order_type', 'origOrderType') or 'LMT'
        )
        self.lmt_price = _to_float(_first_present(info, 'lmtPrice', 'price', 'limit_price'))
        self.aux_price = _to_float(_first_present(info, 'auxPrice', 'aux_price', 'stop_price'))
        self.tif = _first_text(info, 'tif', 'timeInForce') or 'DAY'
        self.oca_group = _first_text(info, 'ocaGroup', 'oca_group')
        status_str = _first_text(info, 'status', 'order_status') or 'PendingSubmit'
        self.status_val = IB_ORDER_STATUS_MAP.get(
            status_str,
            _CASEFOLD_ORDER_STATUS_MAP.get(status_str.lower(), OrderStatus.SUBMITTED),
        )
        self.avg_fill_price = _to_float(_first_present(info, 'avgFillPrice', 'avgPrice'))
        raw_last_fill = _first_present(
            info, 'lastFillTime', 'lastExecutionTime_r', 'lastExecutionTime'
        )
        self.last_fill_time = None if raw_last_fill is None else str(raw_last_fill)

        self.order_id = None if self.order_id_val is None else str(self.order_id_val)
        coid = self.client_order_id_val if self.client_order_id_val is not None else self.perm_id
        self.client_order_id = None if coid is None else str(coid)
        self.order_symbol_name = str(self.symbol_name or self.contract_symbol or '')
        self.order_side = self.action.lower() if self.action else None
        self.order_status = self.status_val
        self.order_size = self.total_quantity
        self.order_price = self.lmt_price
        self.executed_qty = self.filled
        self.order_type = self.order_type_val
        self.order_avg_price = self.avg_fill_price
        self.order_time_in_force = self.tif
        self.order_exchange_id = 'SMART'
        self._initialized = True
        return self

    def get_symbol_name(self) -> str:
        return str(self.symbol_name or self.contract_symbol or '')

    def get_server_time(self) -> str | None:  # type: ignore[override]
        return self.last_fill_time

    def get_local_update_time(self) -> str | None:  # type: ignore[override]
        return self.last_fill_time

    def get_order_id(self) -> int | str | None:  # type: ignore[override]
        return self.order_id_val

    def get_client_order_id(self) -> int | str | None:  # type: ignore[override]
        return (
            self.client_order_id_val
            if self.client_order_id_val is not None
            else self.perm_id
        )

    def get_order_size(self) -> float:
        return self.total_quantity

    def get_order_price(self) -> float:
        return self.lmt_price

    def get_order_side(self) -> str | None:
        return self.action.lower() if self.action else None

    def get_order_status(self) -> OrderStatus | None:
        return self.status_val

    def get_executed_qty(self) -> float:
        return self.filled

    def get_order_symbol_name(self) -> str:
        return self.get_symbol_name()

    def get_order_type(self) -> str | None:
        return self.order_type_val

    def get_order_avg_price(self) -> float:
        return self.avg_fill_price

    def get_order_time_in_force(self) -> str | None:
        return self.tif

    def get_order_exchange_id(self) -> str:
        return 'SMART'

    def __str__(self) -> str:
        sym = self.symbol_name or self.contract_symbol
        return (
            f'IbOrder({sym}, {self.action}, type={self.order_type_val}, '
            f'price={self.lmt_price}, qty={self.total_quantity}, status={self.status_val})'
        )

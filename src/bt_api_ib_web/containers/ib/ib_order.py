"""Typed order container for Interactive Brokers TWS and Client Portal payloads."""
from __future__ import annotations

from typing import Any

from bt_api_base.containers.orders.order import OrderStatus

from bt_api_ib_web.containers.ib._base import _IbContainerBase, _to_float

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


def _first_present(payload: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key not in payload:
            continue
        value = payload[key]
        if value is not None and value != '':
            return value
    return None


def _first_text(payload: dict[str, Any], *keys: str) -> str:
    value = _first_present(payload, *keys)
    return '' if value is None else str(value).strip()


class IbOrderData(_IbContainerBase):
    """Order container supporting both TWS and Client Portal order schemas."""

    def __init__(
        self,
        order_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: Any = False,
    ) -> None:
        """Initialize IB order container."""
        super().__init__(
            'order_info',
            order_info,
            symbol_name=symbol_name,
            asset_type=asset_type,
            has_been_json_encoded=has_been_json_encoded,
        )
        self.order_info = order_info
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
        self.contract_symbol = (
            _first_text(info, 'symbol', 'ticker', 'localSymbol')
            or (str(self.symbol_name) if self.symbol_name else None)
        )
        raw_action = _first_text(info, 'action', 'side').upper()
        if raw_action in {'SELL', 'SLD', 'S'}:
            self.action = 'SELL'
        elif raw_action in {'BUY', 'BOT', 'B'}:
            self.action = 'BUY'
        else:
            self.action = raw_action or 'BUY'

        self.filled = _to_float(
            _first_present(info, 'filled', 'filledQuantity', 'cumFill')
        )
        self.remaining = _to_float(
            _first_present(info, 'remaining', 'remainingQuantity', 'leavesQty')
        )
        raw_qty = _first_present(
            info, 'totalQuantity', 'totalSize', 'quantity', 'origQty'
        )
        if raw_qty is not None:
            self.total_quantity = _to_float(raw_qty)
        elif self.filled or self.remaining:
            self.total_quantity = self.filled + self.remaining
        else:
            self.total_quantity = 0.0

        self.order_type_val = (
            _first_text(info, 'orderType', 'order_type', 'origOrderType') or 'LMT'
        )
        self.lmt_price = _to_float(
            _first_present(info, 'lmtPrice', 'price', 'limit_price')
        )
        self.aux_price = _to_float(
            _first_present(info, 'auxPrice', 'aux_price', 'stop_price')
        )
        self.tif = _first_text(info, 'tif', 'timeInForce') or 'DAY'
        self.oca_group = _first_text(info, 'ocaGroup', 'oca_group')
        status_str = _first_text(info, 'status', 'order_status') or 'PendingSubmit'
        self.status_val = IB_ORDER_STATUS_MAP.get(
            status_str,
            _CASEFOLD_ORDER_STATUS_MAP.get(status_str.lower(), OrderStatus.SUBMITTED),
        )
        self.avg_fill_price = _to_float(
            _first_present(info, 'avgFillPrice', 'avgPrice')
        )
        raw_last_fill = _first_present(
            info, 'lastFillTime', 'lastExecutionTime_r', 'lastExecutionTime'
        )
        self.last_fill_time = (
            None if raw_last_fill is None else str(raw_last_fill)
        )
        self._initialized = True
        return self

    def get_asset_type(self) -> str:
        """Return asset type."""
        return str(self.asset_type)

    def get_symbol_name(self) -> str:
        """Return order symbol name."""
        return str(self.symbol_name or self.contract_symbol or '')

    def get_server_time(self) -> str | None:
        """Return last execution timestamp string."""
        return self.last_fill_time

    def get_local_update_time(self) -> str | None:
        """Return local update timestamp string."""
        return self.last_fill_time

    def get_order_id(self) -> int | str | None:
        """Return broker order ID."""
        return self.order_id_val

    def get_client_order_id(self) -> int | str | None:
        """Return client order reference (cOID/order_ref) or permId fallback."""
        return (
            self.client_order_id_val
            if self.client_order_id_val is not None
            else self.perm_id
        )

    def get_order_size(self) -> float:
        """Return total order quantity."""
        return self.total_quantity

    def get_order_price(self) -> float:
        """Return limit/order price."""
        return self.lmt_price

    def get_order_side(self) -> str | None:
        """Return normalized lowercase order side ('buy' or 'sell')."""
        return self.action.lower() if self.action else None

    def get_order_status(self) -> OrderStatus | None:
        """Return normalized OrderStatus."""
        return self.status_val

    def get_executed_qty(self) -> float:
        """Return filled quantity."""
        return self.filled

    def get_order_symbol_name(self) -> str:
        """Return order symbol name."""
        return str(self.symbol_name or self.contract_symbol or '')

    def get_order_type(self) -> str | None:
        """Return order type string."""
        return self.order_type_val

    def get_order_avg_price(self) -> float:
        """Return average fill price."""
        return self.avg_fill_price

    def get_order_time_in_force(self) -> str | None:
        """Return time-in-force code."""
        return self.tif

    def get_order_exchange_id(self) -> str:
        """Return routing exchange identifier."""
        return 'SMART'

    def __str__(self) -> str:
        sym = self.symbol_name or self.contract_symbol
        return (
            f'IbOrder({sym}, {self.action}, type={self.order_type_val}, '
            f'price={self.lmt_price}, qty={self.total_quantity}, status={self.status_val})'
        )

    def __repr__(self) -> str:
        return str(self)

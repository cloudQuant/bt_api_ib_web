"""Typed execution/trade container for Interactive Brokers TWS and Client Portal."""
from __future__ import annotations

from typing import Any

from bt_api_ib_web.containers.ib._base import _IbContainerBase, _to_float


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


class IbTradeData(_IbContainerBase):
    """Trade fill container supporting both TWS and Client Portal trade schemas."""

    def __init__(
        self,
        trade_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: Any = False,
    ) -> None:
        """Initialize IB trade container."""
        super().__init__(
            'trade_info',
            trade_info,
            symbol_name=symbol_name,
            asset_type=asset_type,
            has_been_json_encoded=has_been_json_encoded,
        )
        self.trade_info = trade_info
        self.exec_id: str | None = None
        self.order_id_val: str | int | None = None
        self.perm_id: str | int | None = None
        self.client_order_id_val: str | int | None = None
        self.contract_symbol: str | None = None
        self.side: str | None = None
        self.shares = 0.0
        self.price_val = 0.0
        self.cum_qty = 0.0
        self.avg_price_val = 0.0
        self.exec_time: str | None = None
        self.commission_val: float | None = None
        self.fee_currency: str = 'USD'
        self.exchange_val: str | None = None

    def init_data(self) -> IbTradeData:
        """Parse trade fill attributes idempotently."""
        if self._initialized:
            return self
        info = self.trade_info if isinstance(self.trade_info, dict) else {}
        self.exec_id = _first_text(info, 'execId', 'execution_id', 'trade_id')
        self.order_id_val = _first_present(info, 'orderId', 'order_id')
        self.perm_id = _first_present(info, 'permId', 'perm_id')
        self.client_order_id_val = _first_present(
            info, 'cOID', 'order_ref', 'permId', 'perm_id'
        )
        self.contract_symbol = (
            _first_text(info, 'symbol', 'ticker', 'contract_description_1')
            or (str(self.symbol_name) if self.symbol_name else None)
        )
        self.side = _first_text(info, 'side', 'action') or 'BOT'
        self.shares = _to_float(
            _first_present(info, 'shares', 'size', 'quantity', 'qty')
        )
        self.price_val = _to_float(_first_present(info, 'price', 'trade_price'))
        self.cum_qty = _to_float(_first_present(info, 'cumQty', 'cum_qty'))
        self.avg_price_val = _to_float(_first_present(info, 'avgPrice', 'avg_price'))
        raw_time = _first_present(info, 'time', 'trade_time', 'trade_time_r')
        self.exec_time = '' if raw_time is None else str(raw_time)
        self.commission_val = _to_float(_first_present(info, 'commission', 'fee'))
        self.fee_currency = (
            _first_text(
                info, 'commission_currency', 'commissionCurrency', 'currency'
            )
            or 'USD'
        )
        self.exchange_val = _first_text(info, 'exchange', 'listingExchange')
        self._initialized = True
        return self

    def get_asset_type(self) -> str:
        """Return asset type."""
        return str(self.asset_type)

    def get_symbol_name(self) -> str:
        """Return symbol name."""
        return str(self.symbol_name or self.contract_symbol or '')

    def get_server_time(self) -> str | None:
        """Return execution timestamp string."""
        return self.exec_time

    def get_trade_id(self) -> str | None:
        """Return execution ID."""
        return str(self.exec_id) if self.exec_id is not None else None

    def get_order_id(self) -> str | int | None:
        """Return broker order ID."""
        return self.order_id_val

    def get_client_order_id(self) -> str | int | None:
        """Return client order reference or permId fallback."""
        return (
            self.client_order_id_val
            if self.client_order_id_val is not None
            else self.perm_id
        )

    def get_trade_side(self) -> str:
        """Return normalized trade side ('buy' for BOT/BUY/B, 'sell' for SLD/SELL/S)."""
        normalized = str(self.side or '').strip().upper()
        if normalized in {'SLD', 'SELL', 'S'}:
            return 'sell'
        if normalized in {'BOT', 'BUY', 'B', ''}:
            return 'buy'
        return 'sell'

    def get_trade_offset(self) -> None:
        """Return position offset (None for IB)."""
        return None

    def get_trade_price(self) -> float:
        """Return fill price."""
        return self.price_val

    def get_trade_volume(self) -> float:
        """Return fill quantity."""
        return self.shares

    def get_trade_time(self) -> str | None:
        """Return fill timestamp string."""
        return self.exec_time

    def get_trade_fee(self) -> float:
        """Return trade commission."""
        return self.commission_val or 0.0

    def get_trade_fee_symbol(self) -> str:
        """Return commission currency code."""
        return str(self.fee_currency or 'USD')

    def get_all_data(self) -> dict[str, Any]:
        """Return all normalized trade attributes."""
        return {
            'exchange_name': self.exchange_name,
            'exec_id': self.exec_id,
            'order_id': self.order_id_val,
            'side': self.side,
            'shares': self.shares,
            'price': self.price_val,
            'cum_qty': self.cum_qty,
            'avg_price': self.avg_price_val,
            'exec_time': self.exec_time,
            'commission': self.commission_val,
            'exchange': self.exchange_val,
        }

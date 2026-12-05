"""Typed execution/trade container for Interactive Brokers TWS and Client Portal."""
from __future__ import annotations

from typing import Any

from bt_api_base.containers.trades.trade import TradeData

from bt_api_ib_web.containers.ib._base import (
    _first_present,
    _first_text,
    _IbContainerMixin,
    _to_float,
)


class IbTradeData(_IbContainerMixin, TradeData):
    """Trade fill container inheriting bt_api_base TradeData."""

    def __init__(
        self,
        trade_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: Any = False,
    ) -> None:
        super().__init__(
            trade_info,
            has_been_json_encoded=bool(has_been_json_encoded),
            symbol_name=symbol_name,
            asset_type=asset_type,
        )
        self._init_ib_meta(symbol_name=symbol_name, asset_type=asset_type)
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
        self.contract_symbol = _first_text(
            info, 'symbol', 'ticker', 'contract_description_1'
        ) or (str(self.symbol_name) if self.symbol_name else None)
        self.side = _first_text(info, 'side', 'action') or 'BOT'
        self.shares = _to_float(_first_present(info, 'shares', 'size', 'quantity', 'qty'))
        self.price_val = _to_float(_first_present(info, 'price', 'trade_price'))
        self.cum_qty = _to_float(_first_present(info, 'cumQty', 'cum_qty'))
        self.avg_price_val = _to_float(_first_present(info, 'avgPrice', 'avg_price'))
        raw_time = _first_present(info, 'time', 'trade_time', 'trade_time_r')
        self.exec_time = '' if raw_time is None else str(raw_time)
        self.commission_val = _to_float(_first_present(info, 'commission', 'fee'))
        self.fee_currency = (
            _first_text(info, 'commission_currency', 'commissionCurrency', 'currency')
            or 'USD'
        )
        self.exchange_val = _first_text(info, 'exchange', 'listingExchange')
        self._initialized = True
        return self

    def get_symbol_name(self) -> str:
        return str(self.symbol_name or self.contract_symbol or '')

    def get_trade_symbol_name(self) -> str:
        return self.get_symbol_name()

    def get_server_time(self) -> str | None:  # type: ignore[override]
        return self.exec_time

    def get_trade_id(self) -> str | None:
        return str(self.exec_id) if self.exec_id is not None else None

    def get_order_id(self) -> str | int | None:  # type: ignore[override]
        return self.order_id_val

    def get_client_order_id(self) -> str | int | None:  # type: ignore[override]
        return (
            self.client_order_id_val
            if self.client_order_id_val is not None
            else self.perm_id
        )

    def get_trade_side(self) -> str:
        normalized = str(self.side or '').strip().upper()
        if normalized in {'SLD', 'SELL', 'S'}:
            return 'sell'
        if normalized in {'BOT', 'BUY', 'B', ''}:
            return 'buy'
        return 'sell'

    def get_trade_offset(self) -> None:
        return None

    def get_trade_price(self) -> float:
        return self.price_val

    def get_trade_volume(self) -> float:
        return self.shares

    def get_trade_accumulate_volume(self) -> float:
        return self.cum_qty

    def get_trade_time(self) -> str | None:  # type: ignore[override]
        return self.exec_time

    def get_trade_fee(self) -> float:
        return self.commission_val or 0.0

    def get_trade_fee_symbol(self) -> str:
        return str(self.fee_currency or 'USD')

    def get_all_data(self) -> dict[str, Any]:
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

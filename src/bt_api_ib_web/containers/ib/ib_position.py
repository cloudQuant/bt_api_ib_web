"""Typed portfolio position and projection container for IB Web."""
from __future__ import annotations

from typing import Any

from bt_api_base.containers.positions.position import PositionData

from bt_api_ib_web.containers.ib._base import (
    _first_float,
    _first_present,
    _first_text,
    _IbContainerMixin,
    _to_float,
)


class IbPositionData(_IbContainerMixin, PositionData):
    """Position container inheriting bt_api_base PositionData."""

    def __init__(
        self,
        position_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: Any = False,
    ) -> None:
        super().__init__(position_info, has_been_json_encoded=bool(has_been_json_encoded))
        self._init_ib_meta(symbol_name=symbol_name, asset_type=asset_type)
        self.account: str | None = None
        self.contract_symbol: str | None = None
        self.sec_type: str | None = None
        self.position_val: float | None = None
        self.avg_cost: float | None = None
        self.market_price_val: float | None = None
        self.market_value: float | None = None
        self.unrealized_pnl_val: float | None = None
        self.realized_pnl_val: float | None = None
        self.currency: str | None = None

    def init_data(self) -> IbPositionData:
        """Parse position attributes idempotently without inventing missing mark prices."""
        if self._initialized:
            return self
        info = self.position_info if isinstance(self.position_info, dict) else {}
        self.account = _first_text(info, 'account', 'acctId', 'AccountID')
        self.contract_symbol = (
            _first_text(
                info,
                'data_name',
                'symbol',
                'localSymbol',
                'local_symbol',
                'contractDesc',
                'contract_desc',
                'description',
                'ticker',
                'conid',
            )
            or self.symbol_name
        )
        self.sec_type = (
            _first_text(info, 'sec_type', 'secType', 'asset_type', 'assetClass')
            or self.asset_type
        )
        self.position_val = _to_float(
            _first_present(info, 'size', 'volume', 'position', 'qty', 'quantity')
        )
        self.avg_cost = _to_float(
            _first_present(
                info, 'price', 'avg_price', 'average_price', 'avgCost', 'avgPrice', 'averageCost'
            )
        )
        self.market_price_val = _first_float(
            info,
            'current_price',
            'latest_price',
            'last_price',
            'marketPrice',
            'mktPrice',
            'markPrice',
            'market_price',
        )
        self.market_value = _first_float(info, 'market_value', 'marketValue', 'mktValue', 'value')
        self.unrealized_pnl_val = _first_float(
            info,
            'unrealized_pnl',
            'unrealizedPNL',
            'UnrealizedPnL',
            'unrealizedPnl',
            'unrealizedpnl',
        )
        self.realized_pnl_val = _first_float(
            info, 'realized_pnl', 'realizedPNL', 'RealizedPnL', 'realizedPnl', 'realizedpnl'
        )
        self.currency = _first_text(info, 'currency', 'Currency') or 'USD'
        self._initialized = True
        return self

    def get_position_volume(self) -> float:
        return self.position_val if self.position_val is not None else 0.0

    def get_avg_price(self) -> float:
        return self.avg_cost if self.avg_cost is not None else 0.0

    def get_mark_price(self) -> float | None:
        return self.market_price_val

    def get_liquidation_price(self) -> None:
        return None

    def get_initial_margin(self) -> float:
        return 0.0

    def get_maintain_margin(self) -> float:
        return 0.0

    def get_position_unrealized_pnl(self) -> float:
        return self.unrealized_pnl_val if self.unrealized_pnl_val is not None else 0.0

    def get_position_funding_value(self) -> float:
        return 0.0

    def get_all_data(self) -> dict[str, Any]:
        return {
            'exchange_name': self.exchange_name,
            'account': self.account,
            'symbol': self.contract_symbol,
            'sec_type': self.sec_type,
            'position': self.position_val,
            'avg_cost': self.avg_cost,
            'market_price': self.market_price_val,
            'market_value': self.market_value,
            'unrealized_pnl': self.unrealized_pnl_val,
            'realized_pnl': self.realized_pnl_val,
            'currency': self.currency,
        }

    def get_position_projection(self) -> dict[str, Any]:
        """Return the native position in a flat, consumer-friendly shape."""
        payload = dict(self.position_info) if isinstance(self.position_info, dict) else {}
        symbol = str(self.contract_symbol or self.symbol_name or '')
        size = self.position_val if self.position_val is not None else 0.0
        entry_price = self.avg_cost if self.avg_cost is not None else 0.0
        sec_type = str(self.sec_type or self.asset_type or '')
        payload.update(
            {
                'account': self.account,
                'symbol': symbol,
                'instrument': symbol,
                'data_name': symbol,
                'size': size,
                'volume': abs(size),
                'price': entry_price,
                'avg_price': entry_price,
                'direction': 'short' if size < 0 else 'long',
                'asset_type': sec_type,
                'sec_type': sec_type,
            }
        )
        if self.market_price_val is not None:
            payload['current_price'] = self.market_price_val
            payload['latest_price'] = self.market_price_val
            payload['last_price'] = self.market_price_val
        if self.market_value is not None:
            payload['market_value'] = self.market_value
        if self.unrealized_pnl_val is not None:
            payload['unrealized_pnl'] = self.unrealized_pnl_val
            payload['gross_pnl'] = self.unrealized_pnl_val
        if self.realized_pnl_val is not None:
            payload['realized_pnl'] = self.realized_pnl_val
        return payload

"""Typed portfolio position and projection container for IB Web."""
from __future__ import annotations

from typing import Any

from bt_api_ib_web.containers.ib._base import (
    _IbContainerBase,
    _parse_finite_float,
    _to_float,
)


class IbPositionData(_IbContainerBase):
    """Position container normalizing TWS and Client Portal position payloads."""

    def __init__(
        self,
        position_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: Any = False,
    ) -> None:
        """Initialize IB position container."""
        super().__init__(
            'position_info',
            position_info,
            symbol_name=symbol_name,
            asset_type=asset_type,
            has_been_json_encoded=has_been_json_encoded,
        )
        self.position_info = position_info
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
        self.account = _first_text(info, ('account', 'acctId', 'AccountID'))
        self.contract_symbol = _first_text(
            info,
            (
                'data_name',
                'symbol',
                'localSymbol',
                'local_symbol',
                'contractDesc',
                'contract_desc',
                'description',
                'ticker',
                'conid',
            ),
        ) or self.symbol_name
        self.sec_type = _first_text(
            info, ('sec_type', 'secType', 'asset_type', 'assetClass')
        ) or self.asset_type
        self.position_val = _to_float(
            _first_value(info, 'size', 'volume', 'position', 'qty', 'quantity')
        )
        self.avg_cost = _to_float(
            _first_value(
                info,
                'price',
                'avg_price',
                'average_price',
                'avgCost',
                'avgPrice',
                'averageCost',
            )
        )
        self.market_price_val = _optional_float(
            info,
            (
                'current_price',
                'latest_price',
                'last_price',
                'marketPrice',
                'mktPrice',
                'markPrice',
                'market_price',
            ),
        )
        self.market_value = _optional_float(
            info, ('market_value', 'marketValue', 'mktValue', 'value')
        )
        self.unrealized_pnl_val = _optional_float(
            info,
            (
                'unrealized_pnl',
                'unrealizedPNL',
                'UnrealizedPnL',
                'unrealizedPnl',
                'unrealizedpnl',
            ),
        )
        self.realized_pnl_val = _optional_float(
            info,
            (
                'realized_pnl',
                'realizedPNL',
                'RealizedPnL',
                'realizedPnl',
                'realizedpnl',
            ),
        )
        raw_ccy = _first_text(info, ('currency', 'Currency'))
        self.currency = raw_ccy or 'USD'
        self._initialized = True
        return self

    def get_asset_type(self) -> str:
        """Return security/asset type."""
        return str(self.sec_type or self.asset_type)

    def get_symbol_name(self) -> str:
        """Return contract symbol name."""
        return str(self.contract_symbol or self.symbol_name or '')

    def get_position_volume(self) -> float:
        """Return signed position size."""
        return self.position_val if self.position_val is not None else 0.0

    def get_avg_price(self) -> float:
        """Return average entry cost/price."""
        return self.avg_cost if self.avg_cost is not None else 0.0

    def get_mark_price(self) -> float | None:
        """Return current mark/market price or None when unavailable."""
        return self.market_price_val

    def get_liquidation_price(self) -> None:
        """Return liquidation price (None for IB)."""
        return None

    def get_initial_margin(self) -> float:
        """Return position initial margin (0.0 default)."""
        return 0.0

    def get_maintain_margin(self) -> float:
        """Return position maintenance margin (0.0 default)."""
        return 0.0

    def get_position_unrealized_pnl(self) -> float:
        """Return position unrealized PnL."""
        return self.unrealized_pnl_val if self.unrealized_pnl_val is not None else 0.0

    def get_position_funding_value(self) -> float:
        """Return position funding value (0.0 default)."""
        return 0.0

    def get_all_data(self) -> dict[str, Any]:
        """Return all normalized position attributes."""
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
        self.init_data()
        payload = dict(self.position_info) if isinstance(self.position_info, dict) else {}
        symbol = str(self.contract_symbol or self.symbol_name or '')
        size = self.position_val if self.position_val is not None else 0.0
        entry_price = self.avg_cost if self.avg_cost is not None else 0.0
        current_price = self.market_price_val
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
        if current_price is not None:
            payload['current_price'] = current_price
            payload['latest_price'] = current_price
            payload['last_price'] = current_price
        if self.market_value is not None:
            payload['market_value'] = self.market_value
        if self.unrealized_pnl_val is not None:
            payload['unrealized_pnl'] = self.unrealized_pnl_val
            payload['gross_pnl'] = self.unrealized_pnl_val
        if self.realized_pnl_val is not None:
            payload['realized_pnl'] = self.realized_pnl_val
        return payload


def _first_value(payload: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key not in payload:
            continue
        value = payload[key]
        if value is not None and value != '':
            return value
    return None


def _first_text(payload: dict[str, Any], keys: tuple[str, ...]) -> str:
    value = _first_value(payload, *keys)
    return '' if value is None else str(value).strip()


def _optional_float(payload: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        if key not in payload:
            continue
        parsed = _parse_finite_float(payload[key], allow_quote_prefix=False)
        if parsed is not None:
            return parsed
    return None

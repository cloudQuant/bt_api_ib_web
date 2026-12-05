"""Typed account summary and balance projection container for IB Web."""
from __future__ import annotations

from typing import Any

from bt_api_base.containers.accounts.account import AccountData

from bt_api_ib_web.containers.ib._base import (
    _first_float,
    _first_present,
    _first_text,
    _IbContainerMixin,
    _to_float,
)


def _resolve_currency(payload: dict[str, Any]) -> str:
    direct = _first_text(payload, 'Currency', 'currency', 'baseCurrency')
    if direct:
        return direct
    for nested in payload.values():
        if isinstance(nested, dict):
            nested_ccy = _first_text(nested, 'currency', 'Currency')
            if nested_ccy:
                return nested_ccy
    return 'USD'


class IbAccountData(_IbContainerMixin, AccountData):
    """Account summary container inheriting bt_api_base AccountData."""

    def __init__(
        self,
        account_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: Any = False,
    ) -> None:
        super().__init__(account_info, has_been_json_encoded=bool(has_been_json_encoded))
        self._init_ib_meta(symbol_name=symbol_name, asset_type=asset_type)
        self.net_liquidation: float | None = None
        self.total_cash_value: float | None = None
        self.buying_power: float | None = None
        self.gross_position_value: float | None = None
        self.initial_margin: float | None = None
        self.maintenance_margin: float | None = None
        self.available_funds: float | None = None
        self.unrealized_pnl: float | None = None
        self.realized_pnl: float | None = None
        self.currency: str | None = None

    def init_data(self) -> IbAccountData:
        """Parse account summary fields idempotently while preserving explicit zeros."""
        if self._initialized:
            return self
        info = self.account_info if isinstance(self.account_info, dict) else {}
        self.account_id = _first_text(info, 'AccountID', 'account', 'accountId', 'acctId')
        self.net_liquidation = _to_float(
            _first_present(info, 'NetLiquidation', 'net_liquidation', 'netliquidation', 'value')
        )
        self.total_cash_value = _to_float(
            _first_present(
                info,
                'TotalCashValue',
                'total_cash_value',
                'CashBalance',
                'cashbalance',
                'totalcashvalue',
                'balance',
            )
        )
        self.buying_power = _to_float(
            _first_present(info, 'BuyingPower', 'buying_power', 'buyingpower')
        )
        self.gross_position_value = _to_float(
            _first_present(
                info, 'GrossPositionValue', 'gross_position_value', 'grosspositionvalue'
            )
        )
        self.initial_margin = _to_float(
            _first_present(info, 'InitMarginReq', 'initial_margin', 'init_margin', 'initmarginreq')
        )
        self.maintenance_margin = _to_float(
            _first_present(
                info, 'MaintMarginReq', 'maintenance_margin', 'maint_margin', 'maintmarginreq'
            )
        )
        self.available_funds = _to_float(
            _first_present(info, 'AvailableFunds', 'available_funds', 'availablefunds', 'cash')
        )
        self.unrealized_pnl = _to_float(
            _first_present(info, 'UnrealizedPnL', 'unrealized_pnl', 'unrealizedpnl')
        )
        self.realized_pnl = _to_float(
            _first_present(info, 'RealizedPnL', 'realized_pnl', 'realizedpnl')
        )
        self.currency = _resolve_currency(info)
        self._initialized = True
        return self

    def get_account_id(self) -> str | None:
        return self.account_id

    def get_account_type(self) -> str:
        return str(self.currency or 'USD')

    def get_server_time(self) -> float:
        return 0.0

    def get_total_wallet_balance(self) -> float:
        return self.net_liquidation if self.net_liquidation is not None else 0.0

    def get_margin(self) -> float:
        net_liq = self.net_liquidation if self.net_liquidation is not None else 0.0
        upnl = self.unrealized_pnl if self.unrealized_pnl is not None else 0.0
        return net_liq - upnl

    def get_available_margin(self) -> float:
        return self.available_funds if self.available_funds is not None else 0.0

    def get_unrealized_profit(self) -> float:
        return self.unrealized_pnl if self.unrealized_pnl is not None else 0.0

    def get_balances(self) -> list[IbAccountData]:
        return [self]

    def get_positions(self) -> list[Any]:
        return []

    def get_all_data(self) -> dict[str, Any]:
        return {
            'exchange_name': self.exchange_name,
            'account_id': self.account_id,
            'net_liquidation': self.net_liquidation,
            'total_cash_value': self.total_cash_value,
            'buying_power': self.buying_power,
            'available_funds': self.available_funds,
            'initial_margin': self.initial_margin,
            'maintenance_margin': self.maintenance_margin,
            'gross_position_value': self.gross_position_value,
            'unrealized_pnl': self.unrealized_pnl,
            'realized_pnl': self.realized_pnl,
            'currency': self.currency,
        }

    def get_balance_projection(self) -> dict[str, Any]:
        """Return the direct balance fields in a flat, consumer-friendly shape."""
        info = self.account_info if isinstance(self.account_info, dict) else {}
        available = _first_float(
            info, 'available', 'available_funds', 'availablefunds', 'AvailableFunds', 'cash'
        )
        cash_balance = _first_float(
            info, 'balance', 'CashBalance', 'cashbalance', 'TotalCashValue', 'totalcashvalue'
        )
        value = _first_float(
            info, 'value', 'equity', 'NetLiquidation', 'netliquidation', 'EquityWithLoanValue'
        )
        used_margin = _first_float(
            info, 'margin', 'used_margin', 'InitMarginReq', 'initmarginreq', 'MaintMarginReq'
        )
        buying_power = _first_float(info, 'buying_power', 'buyingpower', 'BuyingPower')
        unrealized_pnl = _first_float(info, 'unrealized_pnl', 'UnrealizedPnL', 'unrealizedpnl')
        if available is None and value is not None and used_margin is not None:
            available = value - used_margin
        if available is None:
            available = cash_balance if cash_balance is not None else 0.0
        if cash_balance is None:
            cash_balance = available
        if value is None:
            value = cash_balance

        projection = dict(info)
        projection.update(
            {
                'cash': available,
                'available': available,
                'available_funds': available,
                'balance': cash_balance,
                'value': value,
                'equity': value,
            }
        )
        if used_margin is not None:
            projection.setdefault('margin', used_margin)
            projection.setdefault('used_margin', used_margin)
        if buying_power is not None:
            projection.setdefault('buying_power', buying_power)
        if unrealized_pnl is not None:
            projection.setdefault('unrealized_pnl', unrealized_pnl)
        return projection

"""Typed What-If order preview container for IBKR margin, equity, and commission impact."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from bt_api_base.containers.auto_init_mixin import AutoInitMixin

from bt_api_ib_web.containers.ib._base import (
    _first_present,
    _first_text,
    _IbContainerMixin,
    _parse_finite_float,
)

_AMOUNT_RE = re.compile(r'^\s*([+-]?(?:\d+\.?\d*|\.\d+))\s*([A-Za-z]{3})?\s*$')


def _parse_amount_and_ccy(value: Any) -> tuple[float | None, str | None]:
    if value is None or value == '' or isinstance(value, bool):
        return None, None
    if isinstance(value, (int, float)):
        return _parse_finite_float(value), None
    if isinstance(value, str):
        cleaned = value.replace(',', '').strip()
        match = _AMOUNT_RE.match(cleaned)
        if match:
            num = _parse_finite_float(match.group(1))
            ccy = match.group(2).upper() if match.group(2) else None
            return num, ccy
        return _parse_finite_float(cleaned), None
    return None, None


def _extract_impact_triplet(
    section: Any,
) -> tuple[float | None, float | None, float | None]:
    if not isinstance(section, Mapping):
        return None, None, None
    before, _ = _parse_amount_and_ccy(_first_present(section, 'current', 'before'))
    change, _ = _parse_amount_and_ccy(_first_present(section, 'change'))
    after, _ = _parse_amount_and_ccy(_first_present(section, 'after'))
    return before, change, after


class IbWhatIfData(_IbContainerMixin, AutoInitMixin):
    """Order preview (What-If) projection container for margin and commission estimates."""

    def __init__(
        self,
        whatif_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: bool = False,
    ) -> None:
        self.event = 'OrderWhatIfEvent'
        self.whatif_info = whatif_info
        self.has_been_json_encoded = bool(has_been_json_encoded)
        self._init_ib_meta(symbol_name=symbol_name, asset_type=asset_type)
        self.currency: str | None = None
        self.order_amount: float | None = None
        self.commission: float | None = None
        self.total_amount: float | None = None
        self.equity_before: float | None = None
        self.equity_change: float | None = None
        self.equity_after: float | None = None
        self.init_margin_before: float | None = None
        self.init_margin_change: float | None = None
        self.init_margin_after: float | None = None
        self.maint_margin_before: float | None = None
        self.maint_margin_change: float | None = None
        self.maint_margin_after: float | None = None
        self.warning: str | None = None
        self.error: str | None = None

    def get_event(self) -> str:
        return self.event

    def init_data(self) -> IbWhatIfData:
        """Idempotently parse /iserver/account/{accountId}/orders/whatif response."""
        if self._initialized:
            return self
        info = self.whatif_info if isinstance(self.whatif_info, Mapping) else {}
        amt_sec = info.get('amount') if isinstance(info.get('amount'), Mapping) else {}
        self.order_amount, ccy1 = _parse_amount_and_ccy(amt_sec.get('amount'))
        self.commission, ccy2 = _parse_amount_and_ccy(amt_sec.get('commission'))
        self.total_amount, ccy3 = _parse_amount_and_ccy(amt_sec.get('total'))
        self.currency = ccy1 or ccy2 or ccy3 or (_first_text(info, 'currency') or None)

        self.equity_before, self.equity_change, self.equity_after = (
            _extract_impact_triplet(info.get('equity'))
        )
        self.init_margin_before, self.init_margin_change, self.init_margin_after = (
            _extract_impact_triplet(info.get('initial'))
        )
        self.maint_margin_before, self.maint_margin_change, self.maint_margin_after = (
            _extract_impact_triplet(info.get('maintenance'))
        )
        self.warning = _first_text(info, 'warn', 'warning') or None
        self.error = _first_text(info, 'error') or None
        self._initialized = True
        return self

    def get_order_amount(self) -> float | None:
        return self.order_amount

    def get_commission(self) -> float | None:
        return self.commission

    def get_total_amount(self) -> float | None:
        return self.total_amount

    def get_equity_after(self) -> float | None:
        return self.equity_after

    def get_init_margin_change(self) -> float | None:
        return self.init_margin_change

    def get_init_margin_after(self) -> float | None:
        return self.init_margin_after

    def get_maint_margin_change(self) -> float | None:
        return self.maint_margin_change

    def get_maint_margin_after(self) -> float | None:
        return self.maint_margin_after

    def get_warning(self) -> str | None:
        return self.warning

    def get_error(self) -> str | None:
        return self.error

    def get_all_data(self) -> dict[str, Any]:
        return {
            'exchange_name': self.exchange_name,
            'symbol_name': self.get_symbol_name(),
            'asset_type': self.get_asset_type(),
            'currency': self.currency,
            'order_amount': self.order_amount,
            'commission': self.commission,
            'total_amount': self.total_amount,
            'equity_before': self.equity_before,
            'equity_change': self.equity_change,
            'equity_after': self.equity_after,
            'init_margin_before': self.init_margin_before,
            'init_margin_change': self.init_margin_change,
            'init_margin_after': self.init_margin_after,
            'maint_margin_before': self.maint_margin_before,
            'maint_margin_change': self.maint_margin_change,
            'maint_margin_after': self.maint_margin_after,
            'warning': self.warning,
            'error': self.error,
        }

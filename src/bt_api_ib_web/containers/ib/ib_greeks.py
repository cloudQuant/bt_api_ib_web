"""Typed option Greeks container inheriting bt_api_base GreeksData."""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from bt_api_base.containers.auto_init_mixin import AutoInitMixin
from bt_api_base.containers.greeks.greeks import GreeksData

from bt_api_ib_web.containers.ib._base import (
    _first_float,
    _first_int,
    _first_present,
    _first_text,
    _IbContainerMixin,
    _parse_finite_float,
)


def _parse_greek_or_pct(payload: Mapping[str, Any], *keys: str) -> float | None:
    for key in keys:
        if key not in payload or payload[key] in (None, ''):
            continue
        raw = payload[key]
        if isinstance(raw, str):
            stripped = raw.strip().rstrip('%').strip()
            parsed = _parse_finite_float(stripped, allow_quote_prefix=True)
            if parsed is not None:
                return parsed
        else:
            parsed = _parse_finite_float(raw, allow_quote_prefix=True)
            if parsed is not None:
                return parsed
    return None


class IbGreeksData(_IbContainerMixin, AutoInitMixin, GreeksData):
    """Option Greeks container normalizing IBKR fields 7308-7311, 7283, 7635, and 7638."""

    def __init__(
        self,
        greeks_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'OPT',
        has_been_json_encoded: bool = False,
    ) -> None:
        super().__init__(greeks_info, has_been_json_encoded=bool(has_been_json_encoded))
        self._init_ib_meta(symbol_name=symbol_name, asset_type=asset_type)
        self.contract_symbol: str | None = None
        self.instrument_id: str | None = None
        self.delta_val: float | None = None
        self.gamma_val: float | None = None
        self.theta_val: float | None = None
        self.vega_val: float | None = None
        self.implied_vol_val: float | None = None
        self.mark_price_val: float | None = None
        self.last_price_val: float | None = None
        self.open_interest_val: int | None = None

    def init_data(self) -> IbGreeksData:
        """Idempotently parse IBKR option snapshot or WebSocket Greeks payload."""
        if self._initialized:
            return self
        raw = self.greeks_info
        if isinstance(raw, list) and raw:
            raw = raw[0]
        info = raw if isinstance(raw, Mapping) else {}
        conid = _first_present(info, 'conidEx', 'conid', 'contract_id')
        self.instrument_id = str(conid) if conid not in (None, '') else None
        self.contract_symbol = (
            _first_text(info, 'symbol', 'ticker', 'localSymbol')
            or (str(self.symbol_name) if self.symbol_name else '')
            or self.instrument_id
            or None
        )
        self.symbol_name = self.contract_symbol
        raw_ts = _first_float(info, '_updated', 'time', 'timestamp')
        self.server_time = raw_ts if raw_ts is not None and math.isfinite(raw_ts) else None
        self.local_update_time = self.server_time if self.server_time is not None else 0.0

        self.delta_val = _parse_greek_or_pct(info, 'delta', '7308')
        self.gamma_val = _parse_greek_or_pct(info, 'gamma', '7309')
        self.theta_val = _parse_greek_or_pct(info, 'theta', '7310')
        self.vega_val = _parse_greek_or_pct(info, 'vega', '7311')
        self.implied_vol_val = _parse_greek_or_pct(
            info, 'implied_vol', 'iv', '7283', '7633'
        )
        self.mark_price_val = _parse_greek_or_pct(info, 'mark_price', 'markPrice', '7635')
        self.last_price_val = _parse_greek_or_pct(info, 'last', '31', 'lastPrice')
        self.open_interest_val = _first_int(info, 'open_interest', 'openInterest', '7638')
        self.all_data = None
        self._initialized = True
        return self

    def get_server_time(self) -> float | None:
        return self.server_time

    def get_local_update_time(self) -> float | None:
        return self.local_update_time

    def get_delta(self) -> float | None:
        return self.delta_val

    def get_gamma(self) -> float | None:
        return self.gamma_val

    def get_theta(self) -> float | None:
        return self.theta_val

    def get_vega(self) -> float | None:
        return self.vega_val

    def get_implied_volatility(self) -> float | None:
        return self.implied_vol_val

    def get_mark_price(self) -> float | None:
        return self.mark_price_val

    def get_open_interest(self) -> int | None:
        return self.open_interest_val

    def get_all_data(self) -> dict[str, Any]:
        base = super().get_all_data()
        base.update(
            {
                'instrument_id': self.instrument_id,
                'delta': self.delta_val,
                'gamma': self.gamma_val,
                'theta': self.theta_val,
                'vega': self.vega_val,
                'implied_vol': self.implied_vol_val,
                'mark_price': self.mark_price_val,
                'last_price': self.last_price_val,
                'open_interest': self.open_interest_val,
            }
        )
        return base

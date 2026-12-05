"""Shared numeric conversion, dict lookup, and mixin helpers for IB Web containers."""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from bt_api_base.functions.utils import from_dict_get_float, from_dict_get_string


def _parse_finite_float(
    value: Any, *, allow_quote_prefix: bool = False
) -> float | None:
    if isinstance(value, Mapping):
        for key in ('amount', 'value', 'balance', 'total'):
            if key in value:
                parsed_nested = _parse_finite_float(
                    value[key], allow_quote_prefix=allow_quote_prefix
                )
                if parsed_nested is not None:
                    return parsed_nested
        return None
    if value is None or value == '' or isinstance(value, bool):
        return None
    fast = from_dict_get_float({'v': value}, 'v')
    if fast is not None:
        return fast if math.isfinite(fast) else None
    if isinstance(value, str):
        cleaned = value.strip().replace(',', '')
        if (
            allow_quote_prefix
            and len(cleaned) > 1
            and cleaned[0] in {'C', 'H', 'c', 'h'}
            and (cleaned[1].isdigit() or cleaned[1] in {'+', '-', '.'})
        ):
            cleaned = cleaned[1:].strip()
        parsed = from_dict_get_float({'v': cleaned}, 'v')
        if parsed is not None and math.isfinite(parsed):
            return parsed
    return None


def _parse_finite_int(value: Any) -> int | None:
    parsed = _parse_finite_float(value, allow_quote_prefix=False)
    return int(parsed) if parsed is not None else None


def _to_float(value: Any) -> float:
    parsed = _parse_finite_float(value, allow_quote_prefix=False)
    return parsed if parsed is not None else 0.0


def _to_int(value: Any) -> int:
    parsed = _parse_finite_int(value)
    return parsed if parsed is not None else 0


def _first_present(payload: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in payload and payload[key] not in (None, ''):
            return payload[key]
    return None


def _first_text(payload: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        text = from_dict_get_string(payload, key)
        if text is not None and text.strip():
            return text.strip()
    return ''


def _first_float(
    payload: Mapping[str, Any], *keys: str, allow_quote_prefix: bool = False
) -> float | None:
    for key in keys:
        if key in payload:
            parsed = _parse_finite_float(
                payload[key], allow_quote_prefix=allow_quote_prefix
            )
            if parsed is not None:
                return parsed
    return None


def _first_int(payload: Mapping[str, Any], *keys: str) -> int | None:
    for key in keys:
        if key in payload:
            parsed = _parse_finite_int(payload[key])
            if parsed is not None:
                return parsed
    return None


class _IbContainerMixin:
    """Common metadata and string representation mixin atop bt_api_base containers."""

    exchange_name: str = 'IB'
    symbol_name: Any = None
    asset_type: Any = 'STK'

    def _init_ib_meta(self, symbol_name: Any = None, asset_type: Any = 'STK') -> None:
        self.exchange_name = 'IB'
        self.symbol_name = symbol_name
        self.asset_type = asset_type
        self._initialized = False

    def get_exchange_name(self) -> str:
        """Return canonical exchange name."""
        return str(self.exchange_name)

    def get_asset_type(self) -> str:
        """Return security/asset type."""
        return str(getattr(self, 'sec_type', None) or self.asset_type)

    def get_symbol_name(self) -> str:
        """Return resolved contract or requested symbol name."""
        return str(getattr(self, 'contract_symbol', None) or self.symbol_name or '')

    def __str__(self) -> str:
        return f'{type(self).__name__}({self.get_all_data()})'

    def __repr__(self) -> str:
        return str(self)


_IbContainerBase = _IbContainerMixin

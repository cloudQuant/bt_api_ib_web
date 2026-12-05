"""Shared numeric conversion and container base helpers for IB Web containers."""
from __future__ import annotations

import math
from typing import Any


def _parse_finite_float(
    value: Any, *, allow_quote_prefix: bool = False
) -> float | None:
    if isinstance(value, dict):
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
    if isinstance(value, (int, float)):
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    if isinstance(value, str):
        cleaned = value.strip().replace(',', '')
        if not cleaned:
            return None
        if (
            allow_quote_prefix
            and len(cleaned) > 1
            and cleaned[0] in {'C', 'H', 'c', 'h'}
            and (cleaned[1].isdigit() or cleaned[1] in {'+', '-', '.'})
        ):
            cleaned = cleaned[1:].strip()
        try:
            parsed = float(cleaned)
        except ValueError:
            return None
        return parsed if math.isfinite(parsed) else None
    return None


def _parse_finite_int(value: Any) -> int | None:
    parsed = _parse_finite_float(value, allow_quote_prefix=False)
    if parsed is None:
        return None
    return int(parsed)


def _to_float(value: Any) -> float:
    parsed = _parse_finite_float(value, allow_quote_prefix=False)
    return parsed if parsed is not None else 0.0


def _to_int(value: Any) -> int:
    parsed = _parse_finite_int(value)
    return parsed if parsed is not None else 0


class _IbContainerBase:
    exchange_name = 'IB'

    def __init__(
        self,
        payload_name: str,
        payload: Any,
        *,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: Any = False,
    ) -> None:
        """Initialize container attributes and raw payload reference."""
        setattr(self, payload_name, payload)
        self.event = payload
        self.symbol_name = symbol_name
        self.asset_type = asset_type
        self.has_been_json_encoded = has_been_json_encoded
        self._initialized = False

    def get_exchange_name(self) -> str:
        """Return canonical exchange name."""
        return str(self.exchange_name)

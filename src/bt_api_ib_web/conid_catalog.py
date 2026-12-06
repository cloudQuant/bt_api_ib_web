"""Unambiguous IBKR conid resolution guard (I16-P06)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from bt_api_base.contracts.errors import AmbiguousSymbolError

__all__ = ['resolve_unambiguous_conid']


def resolve_unambiguous_conid(
    candidates: Sequence[Mapping[str, Any]],
    *,
    symbol: str,
    explicit_conid: int | None = None,
    exchange: str | None = None,
    currency: str | None = None,
) -> int:
    """Return unique positive conid or raise AmbiguousSymbolError when multiple match."""
    if explicit_conid is not None:
        if int(explicit_conid) <= 0:
            raise ValueError(f'explicit_conid must be positive, got {explicit_conid!r}')
        return int(explicit_conid)

    filtered: list[int] = []
    norm_exch = str(exchange or '').strip().upper()
    norm_ccy = str(currency or '').strip().upper()
    for row in candidates:
        raw_cid = row.get('conid') or row.get('conidEx') or row.get('contract_id')
        try:
            cid = int(str(raw_cid).split('@', 1)[0])
        except (TypeError, ValueError):
            continue
        if cid <= 0:
            continue
        if norm_exch:
            row_exch = str(row.get('exchange') or row.get('listingExchange') or '').strip().upper()
            if row_exch and row_exch != norm_exch:
                continue
        if norm_ccy:
            row_ccy = str(row.get('currency') or '').strip().upper()
            if row_ccy and row_ccy != norm_ccy:
                continue
        if cid not in filtered:
            filtered.append(cid)

    if not filtered:
        raise ValueError(f'No valid conid found for symbol {symbol!r}')
    if len(filtered) > 1:
        raise AmbiguousSymbolError(
            f'Ambiguous symbol {symbol!r} matched multiple conids {filtered}; pass explicit conid'
        )
    return filtered[0]

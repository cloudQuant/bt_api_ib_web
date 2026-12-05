"""Typed contract & trading rules symbol container inheriting bt_api_base SymbolData."""
from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from bt_api_base.containers.symbols.symbol import SymbolData

from bt_api_ib_web.containers.ib._base import (
    _first_float,
    _first_int,
    _first_present,
    _first_text,
    _IbContainerMixin,
)


def _decimal_places(step: float | None) -> int | None:
    if step is None or step <= 0:
        return None
    normalized = Decimal(str(step)).normalize()
    exponent = normalized.as_tuple().exponent
    return max(0, -int(exponent)) if isinstance(exponent, int) else 0


class IbSymbolData(_IbContainerMixin, SymbolData):
    """Contract specification and trading rule container atop bt_api_base SymbolData."""

    def __init__(
        self,
        symbol_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: bool = False,
    ) -> None:
        super().__init__(symbol_info, has_been_json_encoded=bool(has_been_json_encoded))
        self._init_ib_meta(symbol_name=symbol_name, asset_type=asset_type)
        self.contract_symbol: str = ''
        self.sec_type: str = str(asset_type or 'STK')
        self.conid: int | None = None
        self.exchange_id: str | None = None
        self.base_asset_val: str | None = None
        self.quote_asset_val: str | None = None
        self.currency_val: str | None = None
        self.multiplier_val: float | None = None
        self.price_unit_val: float | None = None
        self.qty_unit_val: float | None = None
        self.min_qty_val: float | None = None
        self.max_qty_val: float | None = None
        self.min_price_val: float | None = None
        self.max_price_val: float | None = None
        self.order_types_val: list[str] = []
        self.tif_types_val: list[str] = []
        self.strike_val: float | None = None
        self.right_val: str | None = None
        self.expiry_val: str | None = None
        self.local_symbol_val: str | None = None

    def init_data(self) -> IbSymbolData:
        """Parse /iserver/contract/{conid}/info-and-rules or /iserver/secdef/info payload."""
        if self._initialized:
            return self
        raw = self.symbol_info
        if isinstance(raw, list) and raw:
            raw = raw[0]
        info = raw if isinstance(raw, Mapping) else {}
        rules = info.get('rules') if isinstance(info.get('rules'), Mapping) else {}

        self.conid = _first_int(info, 'con_id', 'conid', 'contract_id')
        self.contract_symbol = (
            _first_text(info, 'symbol', 'ticker', 'underlyingSymbol')
            or str(self.symbol_name or '')
        )
        self.sec_type = (
            _first_text(info, 'instrument_type', 'secType', 'sec_type', 'assetClass')
            or str(self.asset_type or 'STK')
        ).upper()
        self.exchange_id = (
            _first_text(info, 'exchange', 'listingExchange', 'validExchanges') or None
        )
        self.currency_val = _first_text(info, 'currency', 'Currency') or None
        self.local_symbol_val = (
            _first_text(info, 'local_symbol', 'localSymbol', 'contractDesc') or None
        )

        if self.sec_type == 'CASH' and '.' in self.contract_symbol:
            base_ccy, quote_ccy = self.contract_symbol.split('.', 1)
            self.base_asset_val = base_ccy
            self.quote_asset_val = quote_ccy
        else:
            self.base_asset_val = self.contract_symbol or None
            self.quote_asset_val = self.currency_val

        mult = _first_float(
            info,
            'multiplier',
            'contractMultiplier',
            'contract_multiplier',
            'contractSize',
        )
        self.multiplier_val = mult if mult is not None else (1.0 if self.sec_type == 'STK' else None)

        self.price_unit_val = (
            _first_float(rules, 'increment', 'minTick')
            or _first_float(info, 'minTick', 'min_tick', 'price_tick', 'tick_size')
        )
        self.qty_unit_val = (
            _first_float(rules, 'sizeIncrement', 'qtyIncrement')
            or _first_float(info, 'sizeIncrement', 'minSize')
            or (1.0 if self.sec_type in {'STK', 'FUT', 'OPT'} else None)
        )
        self.min_qty_val = (
            _first_float(rules, 'minSize', 'sizeIncrement', 'defaultSize')
            or _first_float(info, 'minSize', 'min_qty')
            or self.qty_unit_val
        )
        self.max_qty_val = _first_float(rules, 'maxSize', 'sizeLimit') or _first_float(
            info, 'max_qty'
        )
        self.min_price_val = _first_float(rules, 'limitPriceCapMin')
        self.max_price_val = _first_float(rules, 'limitPriceCapMax')

        raw_order_types = rules.get('orderTypes') or info.get('orderTypes')
        if isinstance(raw_order_types, list):
            self.order_types_val = [str(item) for item in raw_order_types if item not in (None, '')]
        elif isinstance(raw_order_types, str) and raw_order_types.strip():
            self.order_types_val = [
                part.strip() for part in raw_order_types.split(',') if part.strip()
            ]

        raw_tifs = rules.get('tifTypes') or info.get('tifTypes')
        if isinstance(raw_tifs, list):
            self.tif_types_val = [str(item) for item in raw_tifs if item not in (None, '')]
        elif isinstance(raw_tifs, str) and raw_tifs.strip():
            self.tif_types_val = [
                part.strip() for part in raw_tifs.split(',') if part.strip()
            ]

        self.strike_val = _first_float(info, 'strike')
        self.right_val = _first_text(info, 'right') or None
        raw_exp = _first_present(
            info, 'maturityDate', 'lastTradingDay', 'expiry', 'last_trade_date'
        )
        self.expiry_val = str(raw_exp).strip() if raw_exp not in (None, '') else None
        self._initialized = True
        return self

    def get_server_time(self) -> float | None:
        return None

    def get_local_update_time(self) -> float | None:
        return 0.0

    def get_conid(self) -> int | None:
        return self.conid

    def get_exchange_id(self) -> str | None:
        return self.exchange_id

    def get_maintain_margin_percent(self) -> float | None:
        return None

    def get_required_margin_percent(self) -> float | None:
        return None

    def get_base_asset(self) -> str | None:
        return self.base_asset_val

    def get_quote_asset(self) -> str | None:
        return self.quote_asset_val

    def get_contract_multiplier(self) -> float | int | None:
        return self.multiplier_val

    def get_price_unit(self) -> float | int | None:
        return self.price_unit_val

    def get_price_digital(self) -> int | None:
        return _decimal_places(self.price_unit_val)

    def get_max_price(self) -> float | int | None:
        return self.max_price_val

    def get_min_price(self) -> float | int | None:
        return self.min_price_val

    def get_qty_unit(self) -> float | int | None:
        return self.qty_unit_val

    def get_qty_digital(self) -> int | None:
        return _decimal_places(self.qty_unit_val)

    def get_min_qty(self) -> float | int | None:
        return self.min_qty_val

    def get_max_qty(self) -> float | int | None:
        return self.max_qty_val

    def get_base_asset_digital(self) -> int | None:
        return _decimal_places(self.qty_unit_val)

    def get_quote_asset_digital(self) -> int | None:
        return _decimal_places(self.price_unit_val)

    def get_order_types(self) -> list[str]:
        return list(self.order_types_val)

    def get_time_in_force(self) -> list[str]:
        return list(self.tif_types_val)

    def get_fee_digital(self) -> int | None:
        return 2

    def get_fee_currency(self) -> str | None:
        return self.currency_val

    def get_strike(self) -> float | None:
        return self.strike_val

    def get_right(self) -> str | None:
        return self.right_val

    def get_expiry(self) -> str | None:
        return self.expiry_val

    def get_all_data(self) -> dict[str, Any]:
        return {
            'exchange_name': self.exchange_name,
            'symbol_name': self.get_symbol_name(),
            'asset_type': self.get_asset_type(),
            'conid': self.conid,
            'exchange_id': self.exchange_id,
            'local_symbol': self.local_symbol_val,
            'base_asset': self.base_asset_val,
            'quote_asset': self.quote_asset_val,
            'currency': self.currency_val,
            'contract_multiplier': self.multiplier_val,
            'price_unit': self.price_unit_val,
            'price_digital': self.get_price_digital(),
            'qty_unit': self.qty_unit_val,
            'min_qty': self.min_qty_val,
            'max_qty': self.max_qty_val,
            'order_types': list(self.order_types_val),
            'time_in_force': list(self.tif_types_val),
            'strike': self.strike_val,
            'right': self.right_val,
            'expiry': self.expiry_val,
        }

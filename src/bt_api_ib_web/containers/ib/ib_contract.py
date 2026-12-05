"""Contract descriptor with factory methods and IBKR REST payload normalization."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bt_api_ib_web.containers.ib._base import (
    _first_float,
    _first_int,
    _first_present,
    _first_text,
)


@dataclass
class IbContract:
    """Class IbContract"""

    symbol: Any = ''
    sec_type: Any = 'STK'
    exchange: Any = 'SMART'
    currency: Any = 'USD'
    con_id: Any = 0
    last_trade_date: Any = ''
    strike: Any = 0.0
    right: Any = ''
    multiplier: Any = ''
    primary_exchange: Any = ''
    local_symbol: Any = ''
    trading_class: Any = ''

    def to_dict(self) -> dict[str, Any]:
        """to_dict method"""
        return {key: value for key, value in self.__dict__.items() if value}

    def __str__(self) -> str:
        parts = [self.symbol, self.sec_type, self.exchange, self.currency]
        if self.last_trade_date:
            parts.append(self.last_trade_date)
        if self.strike:
            parts.append(str(self.strike))
        if self.right:
            parts.append(str(self.right))
        return ' '.join(str(part) for part in parts if part is not None)

    def __repr__(self) -> str:
        return f'IbContract({self})'

    @classmethod
    def from_api_payload(cls, payload: Mapping[str, Any]) -> IbContract:
        """Construct an IbContract from an IBKR Web API contract/secdef dict."""
        if not isinstance(payload, Mapping):
            raise TypeError('payload must be a mapping')
        con_id = _first_int(payload, 'con_id', 'conid', 'contract_id') or 0
        symbol = _first_text(payload, 'symbol', 'ticker', 'underlyingSymbol')
        sec_type = (
            _first_text(payload, 'secType', 'sec_type', 'instrument_type', 'assetClass')
            or 'STK'
        ).upper()
        exchange = _first_text(payload, 'exchange', 'listingExchange') or 'SMART'
        currency = _first_text(payload, 'currency', 'Currency') or 'USD'
        raw_exp = _first_present(
            payload, 'maturityDate', 'lastTradingDay', 'last_trade_date', 'expiry'
        )
        last_trade_date = str(raw_exp).strip() if raw_exp not in (None, '') else ''
        strike = _first_float(payload, 'strike') or 0.0
        right = _first_text(payload, 'right')
        raw_mult = _first_present(payload, 'multiplier', 'contractMultiplier')
        multiplier = str(raw_mult).strip() if raw_mult not in (None, '') else ''
        primary_exchange = _first_text(payload, 'primaryExchange', 'listingExchange')
        local_symbol = _first_text(payload, 'local_symbol', 'localSymbol', 'contractDesc')
        trading_class = _first_text(payload, 'tradingClass', 'trading_class')
        return cls(
            symbol=symbol,
            sec_type=sec_type,
            exchange=exchange,
            currency=currency,
            con_id=con_id,
            last_trade_date=last_trade_date,
            strike=strike,
            right=right,
            multiplier=multiplier,
            primary_exchange=primary_exchange,
            local_symbol=local_symbol,
            trading_class=trading_class,
        )

    @classmethod
    def stock(
        cls, symbol: Any, exchange: Any = 'SMART', currency: Any = 'USD'
    ) -> IbContract:
        """stock method"""
        return cls(symbol=symbol, sec_type='STK', exchange=exchange, currency=currency)

    @classmethod
    def future(
        cls,
        symbol: Any,
        exchange: Any = 'GLOBEX',
        currency: Any = 'USD',
        last_trade_date: Any = '',
    ) -> IbContract:
        """future method"""
        return cls(
            symbol=symbol,
            sec_type='FUT',
            exchange=exchange,
            currency=currency,
            last_trade_date=last_trade_date,
        )

    @classmethod
    def option(
        cls,
        symbol: Any,
        last_trade_date: Any,
        strike: Any,
        right: Any,
        exchange: Any = 'SMART',
        currency: Any = 'USD',
    ) -> IbContract:
        """option method"""
        return cls(
            symbol=symbol,
            sec_type='OPT',
            exchange=exchange,
            currency=currency,
            last_trade_date=last_trade_date,
            strike=strike,
            right=right,
        )

    @classmethod
    def forex(
        cls, symbol: Any, exchange: Any = 'IDEALPRO', currency: Any = 'USD'
    ) -> IbContract:
        """forex method"""
        return cls(symbol=symbol, sec_type='CASH', exchange=exchange, currency=currency)

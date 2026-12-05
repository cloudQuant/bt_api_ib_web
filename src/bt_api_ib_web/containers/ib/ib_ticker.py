"""Typed ticker and market snapshot projection container for IB Web."""
from __future__ import annotations

import math
from typing import Any

from bt_api_base.containers.tickers.ticker import TickerData

from bt_api_ib_web.containers.ib._base import (
    _first_float,
    _first_int,
    _first_present,
    _first_text,
    _IbContainerMixin,
)


def _topic_conid(value: Any) -> str | None:
    topic = str(value or '').strip()
    if topic.startswith('smd+'):
        parts = topic.split('+', 2)
        if len(parts) >= 2 and parts[1]:
            return parts[1]
    return None


class IbTickerData(_IbContainerMixin, TickerData):
    """Market quote and snapshot container inheriting bt_api_base TickerData."""

    def __init__(
        self,
        ticker_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: Any = False,
    ) -> None:
        super().__init__(ticker_info, has_been_json_encoded=bool(has_been_json_encoded))
        self._init_ib_meta(symbol_name=symbol_name, asset_type=asset_type)
        self.contract_symbol: str | None = None
        self.instrument_id: str | None = None
        self.exchange_id: str | None = None
        self.bid_val: float | None = None
        self.ask_val: float | None = None
        self.bid_size_val: float | None = None
        self.ask_size_val: float | None = None
        self.last_val: float | None = None
        self.last_size_val: float | None = None
        self.volume_val: int | None = None
        self.high_val: float | None = None
        self.low_val: float | None = None
        self.close_val: float | None = None
        self.timestamp_val: float | str | None = None

    def init_data(self) -> IbTickerData:
        """Parse raw IB snapshot or WebSocket quote fields idempotently."""
        if self._initialized:
            return self
        info = self.ticker_info if isinstance(self.ticker_info, dict) else {}
        conid = _first_present(info, 'conidEx', 'conid', 'contract_id') or _topic_conid(
            info.get('topic')
        )
        self.instrument_id = str(conid) if conid not in (None, '') else None
        self.contract_symbol = (
            str(_first_present(info, 'symbol') or self.symbol_name or self.instrument_id or '')
            or None
        )
        self.exchange_id = _first_text(info, 'exchange', 'listingExchange') or None
        self.bid_val = _first_float(info, 'bid', '84', 'bidPrice', allow_quote_prefix=True)
        self.ask_val = _first_float(info, 'ask', '86', 'askPrice', allow_quote_prefix=True)
        self.bid_size_val = _first_float(info, 'bidSize', '85', 'bid_volume')
        self.ask_size_val = _first_float(info, 'askSize', '88', 'ask_volume')
        self.last_val = _first_float(info, 'last', '31', 'lastPrice', allow_quote_prefix=True)
        self.last_size_val = _first_float(info, 'lastSize')
        self.volume_val = _first_int(info, 'volume', '87', '7059')
        self.high_val = _first_float(info, 'high', '70', 'highPrice', allow_quote_prefix=True)
        self.low_val = _first_float(info, 'low', '71', 'lowPrice', allow_quote_prefix=True)
        self.close_val = _first_float(info, 'close', '7291', 'closePrice', allow_quote_prefix=True)
        self.timestamp_val = _first_present(info, 'time', '_updated')
        self._initialized = True
        return self

    def _numeric_timestamp(self) -> float | None:
        if (
            isinstance(self.timestamp_val, (int, float))
            and not isinstance(self.timestamp_val, bool)
            and math.isfinite(float(self.timestamp_val))
        ):
            return float(self.timestamp_val)
        return None

    def get_local_update_time(self) -> float:
        ts = self._numeric_timestamp()
        return ts if ts is not None else 0.0

    def get_ticker_symbol_name(self) -> str | None:
        return self.contract_symbol or self.symbol_name

    def get_server_time(self) -> float | None:
        return self._numeric_timestamp()

    def get_bid_price(self) -> float | None:
        return self.bid_val

    def get_ask_price(self) -> float | None:
        return self.ask_val

    def get_bid_volume(self) -> float | None:
        return self.bid_size_val

    def get_ask_volume(self) -> float | None:
        return self.ask_size_val

    def get_last_price(self) -> float | None:
        return self.last_val

    def get_last_volume(self) -> float | None:
        return self.last_size_val

    def get_all_data(self) -> dict[str, Any]:
        return {
            'exchange_name': self.exchange_name,
            'symbol': self.contract_symbol,
            'instrument_id': self.instrument_id,
            'exchange_id': self.exchange_id,
            'bid': self.bid_val,
            'ask': self.ask_val,
            'bid_size': self.bid_size_val,
            'ask_size': self.ask_size_val,
            'last': self.last_val,
            'last_size': self.last_size_val,
            'volume': self.volume_val,
            'high': self.high_val,
            'low': self.low_val,
            'close': self.close_val,
            'time': self.timestamp_val,
        }

    def get_market_projection(self) -> dict[str, Any]:
        """Project a direct IB Web market row without emitting or caching it."""
        return {
            'exchange_name': self.exchange_name,
            'symbol': self.contract_symbol,
            'instrument_id': self.instrument_id,
            'exchange_id': self.exchange_id,
            'asset_type': str(self.asset_type).lower(),
            'timestamp': self.timestamp_val,
            'price': self.last_val if self.last_val is not None else 0.0,
            'last_price': self.last_val,
            'bid_price': self.bid_val,
            'ask_price': self.ask_val,
            'bid_volume': self.bid_size_val,
            'ask_volume': self.ask_size_val,
            'volume': self.volume_val if self.volume_val is not None else 0,
        }

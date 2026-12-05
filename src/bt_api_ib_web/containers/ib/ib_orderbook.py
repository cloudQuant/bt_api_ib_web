"""Typed order book depth projection container for IB Web snapshots and Level II sbd streams."""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from bt_api_base.containers.orderbooks.orderbook import OrderBookData

from bt_api_ib_web.containers.ib._base import (
    _first_float,
    _first_int,
    _first_present,
    _first_text,
    _IbContainerMixin,
    _parse_finite_float,
    _parse_finite_int,
)


def _extract_level_tuple(
    entry: Any, price_keys: tuple[str, ...], size_keys: tuple[str, ...]
) -> tuple[float, float, int] | None:
    if isinstance(entry, (list, tuple)) and len(entry) >= 2:
        px = _parse_finite_float(entry[0], allow_quote_prefix=True)
        sz = _parse_finite_float(entry[1])
        cnt = _parse_finite_int(entry[2]) if len(entry) >= 3 else None
        if px is not None and sz is not None:
            return px, sz, cnt if cnt is not None else 1
        return None
    if isinstance(entry, Mapping):
        px = _first_float(entry, *price_keys, allow_quote_prefix=True)
        sz = _first_float(entry, *size_keys)
        cnt = _first_int(entry, 'numOrders', 'count', 'orders', 'trade_num')
        if px is not None and sz is not None:
            return px, sz, cnt if cnt is not None else 1
    return None


class IbOrderBookData(_IbContainerMixin, OrderBookData):
    """Order book container supporting IB snapshot, /md/regsnapshot, and WS sbd Level II."""

    def __init__(
        self,
        order_book_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: bool = False,
    ) -> None:
        super().__init__(order_book_info, has_been_json_encoded=bool(has_been_json_encoded))
        self._init_ib_meta(symbol_name=symbol_name, asset_type=asset_type)
        self.contract_symbol: str | None = None
        self.instrument_id: str | None = None
        self.bid_exchange: str | None = None
        self.ask_exchange: str | None = None
        self.timestamp_val: float | None = None

    def init_data(self) -> IbOrderBookData:
        """Idempotently parse Level I snapshot or Level II deep book payload."""
        if self._initialized:
            return self
        info = self.order_book_info if isinstance(self.order_book_info, Mapping) else {}
        conid = _first_present(info, 'conidEx', 'conid', 'contract_id')
        self.instrument_id = str(conid) if conid not in (None, '') else None
        self.contract_symbol = (
            _first_text(info, 'symbol', 'ticker')
            or (str(self.symbol_name) if self.symbol_name else '')
            or self.instrument_id
            or None
        )
        self.order_book_symbol_name = self.contract_symbol
        self.bid_exchange = _first_text(info, '7068', 'bidExch', 'bid_exchange') or None
        self.ask_exchange = _first_text(info, '7057', 'askExch', 'ask_exchange') or None

        raw_ts = _first_float(info, '_updated', 'time', 'timestamp')
        self.timestamp_val = (
            raw_ts if raw_ts is not None and math.isfinite(raw_ts) else None
        )
        self.server_time = self.timestamp_val
        self.local_update_time = self.timestamp_val if self.timestamp_val is not None else 0.0

        bids: list[tuple[float, float, int]] = []
        asks: list[tuple[float, float, int]] = []

        raw_bids = info.get('bids')
        raw_asks = info.get('asks')
        if isinstance(raw_bids, list):
            for item in raw_bids:
                parsed = _extract_level_tuple(
                    item, ('price', 'px', 'bid', '84'), ('size', 'sz', 'qty', 'bidSize', '85')
                )
                if parsed is not None:
                    bids.append(parsed)
        if isinstance(raw_asks, list):
            for item in raw_asks:
                parsed = _extract_level_tuple(
                    item, ('price', 'px', 'ask', '86'), ('size', 'sz', 'qty', 'askSize', '88')
                )
                if parsed is not None:
                    asks.append(parsed)

        # WebSocket sbd topic often nests rows under `data`
        sbd_rows = info.get('data')
        if isinstance(sbd_rows, list) and not bids and not asks:
            for row in sbd_rows:
                if not isinstance(row, Mapping):
                    continue
                b_px = _first_float(row, 'bid', 'bidPrice', allow_quote_prefix=True)
                b_sz = _first_float(row, 'bidSize', 'size', 'cummulativeSize')
                if b_px is not None and b_sz is not None:
                    bids.append((b_px, b_sz, _first_int(row, 'numOrders') or 1))
                a_px = _first_float(row, 'ask', 'askPrice', allow_quote_prefix=True)
                a_sz = _first_float(row, 'askSize', 'size', 'cummulativeSize')
                if a_px is not None and a_sz is not None:
                    asks.append((a_px, a_sz, _first_int(row, 'numOrders') or 1))
                if b_px is None and a_px is None:
                    side = _first_text(row, 'side').lower()
                    px = _first_float(row, 'price', allow_quote_prefix=True)
                    sz = _first_float(row, 'size', 'qty')
                    if px is not None and sz is not None:
                        lvl = (px, sz, _first_int(row, 'numOrders') or 1)
                        if side in {'b', 'bid', 'buy', '1'}:
                            bids.append(lvl)
                        elif side in {'a', 'ask', 'sell', '0', '2'}:
                            asks.append(lvl)

        # Fallback to Level I top-of-book snapshot fields (`84`/`85`/`86`/`88`)
        if not bids:
            top_bid = _first_float(info, 'bid', '84', 'bidPrice', allow_quote_prefix=True)
            top_bid_sz = _first_float(info, 'bidSize', '85', 'bid_volume')
            if top_bid is not None:
                bids.append((top_bid, top_bid_sz if top_bid_sz is not None else 0.0, 1))
        if not asks:
            top_ask = _first_float(info, 'ask', '86', 'askPrice', allow_quote_prefix=True)
            top_ask_sz = _first_float(info, 'askSize', '88', 'ask_volume')
            if top_ask is not None:
                asks.append((top_ask, top_ask_sz if top_ask_sz is not None else 0.0, 1))

        bids.sort(key=lambda item: item[0], reverse=True)
        asks.sort(key=lambda item: item[0])

        self.bid_price_list = [item[0] for item in bids]
        self.bid_volume_list = [item[1] for item in bids]
        self.bid_trade_nums = [item[2] for item in bids]
        self.ask_price_list = [item[0] for item in asks]
        self.ask_volume_list = [item[1] for item in asks]
        self.ask_trade_nums = [item[2] for item in asks]
        self.all_data = None
        self._initialized = True
        return self

    def get_local_update_time(self) -> float | None:
        return self.local_update_time

    def get_server_time(self) -> float | None:
        return self.server_time

    def get_bid_price_list(self) -> list[float] | None:
        return list(self.bid_price_list) if self.bid_price_list is not None else None

    def get_ask_price_list(self) -> list[float] | None:
        return list(self.ask_price_list) if self.ask_price_list is not None else None

    def get_bid_volume_list(self) -> list[float] | None:
        return list(self.bid_volume_list) if self.bid_volume_list is not None else None

    def get_ask_volume_list(self) -> list[float] | None:
        return list(self.ask_volume_list) if self.ask_volume_list is not None else None

    def get_bid_trade_nums(self) -> list[int] | None:
        return list(self.bid_trade_nums) if self.bid_trade_nums is not None else None

    def get_ask_trade_nums(self) -> list[int] | None:
        return list(self.ask_trade_nums) if self.ask_trade_nums is not None else None

    def get_spread(self) -> float | None:
        if self.bid_price_list and self.ask_price_list:
            return self.ask_price_list[0] - self.bid_price_list[0]
        return None

    def get_mid_price(self) -> float | None:
        if self.bid_price_list and self.ask_price_list:
            return (self.bid_price_list[0] + self.ask_price_list[0]) / 2.0
        return None

    def get_all_data(self) -> dict[str, Any]:
        base = super().get_all_data()
        base.update(
            {
                'instrument_id': self.instrument_id,
                'bid_exchange': self.bid_exchange,
                'ask_exchange': self.ask_exchange,
                'spread': self.get_spread(),
                'mid_price': self.get_mid_price(),
            }
        )
        return base

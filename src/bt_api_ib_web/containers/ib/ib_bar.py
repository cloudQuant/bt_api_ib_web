"""Typed historical OHLC bar container for IB Web."""
from __future__ import annotations

from typing import Any

from bt_api_base.containers.bars.bar import BarData

from bt_api_ib_web.containers.ib._base import (
    _first_present,
    _IbContainerMixin,
    _to_float,
    _to_int,
)


class IbBarData(_IbContainerMixin, BarData):
    """Historical OHLCV bar container inheriting bt_api_base BarData."""

    def __init__(
        self,
        bar_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: Any = False,
    ) -> None:
        super().__init__(bar_info, has_been_json_encoded=bool(has_been_json_encoded))
        self._init_ib_meta(symbol_name=symbol_name, asset_type=asset_type)
        self.date_val: str | None = None
        self.open_val = 0.0
        self.high_val = 0.0
        self.low_val = 0.0
        self.close_val = 0.0
        self.volume_val = 0
        self.wap_val = 0.0
        self.bar_count = 0

    def init_data(self) -> IbBarData:
        """Parse bar fields from either TWS-style or Client Portal keys."""
        if self._initialized:
            return self
        info = self.bar_info if isinstance(self.bar_info, dict) else {}
        raw_date = _first_present(info, 'date', 't', 'time')
        self.date_val = '' if raw_date is None else str(raw_date)
        self.open_val = _to_float(_first_present(info, 'open', 'o'))
        self.high_val = _to_float(_first_present(info, 'high', 'h'))
        self.low_val = _to_float(_first_present(info, 'low', 'l'))
        self.close_val = _to_float(_first_present(info, 'close', 'c'))
        self.volume_val = _to_int(_first_present(info, 'volume', 'v'))
        self.wap_val = _to_float(_first_present(info, 'wap', 'vwap'))
        self.bar_count = _to_int(_first_present(info, 'barCount', 'bar_count'))
        self._initialized = True
        return self

    def get_server_time(self) -> str | None:  # type: ignore[override]
        return self.date_val

    def get_open_time(self) -> str | None:  # type: ignore[override]
        return self.date_val

    def get_open_price(self) -> float:
        return self.open_val

    def get_high_price(self) -> float:
        return self.high_val

    def get_low_price(self) -> float:
        return self.low_val

    def get_close_price(self) -> float:
        return self.close_val

    def get_volume(self) -> int:
        return self.volume_val

    def get_amount(self) -> None:  # type: ignore[override]
        return None

    def get_close_time(self) -> str | None:  # type: ignore[override]
        return self.date_val

    def get_bar_status(self) -> bool:
        return True

    def get_num_trades(self) -> int:
        return self.bar_count

    def get_wap(self) -> float:
        return self.wap_val

    def get_all_data(self) -> dict[str, Any]:
        return {
            'exchange_name': self.exchange_name,
            'symbol_name': self.symbol_name,
            'date': self.date_val,
            'open': self.open_val,
            'high': self.high_val,
            'low': self.low_val,
            'close': self.close_val,
            'volume': self.volume_val,
            'wap': self.wap_val,
            'bar_count': self.bar_count,
        }

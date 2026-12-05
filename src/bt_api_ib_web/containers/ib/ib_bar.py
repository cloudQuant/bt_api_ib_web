"""Typed historical OHLC bar container for IB Web."""
from __future__ import annotations

from typing import Any

from bt_api_ib_web.containers.ib._base import _IbContainerBase, _to_float, _to_int


def _first_present(payload: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key not in payload:
            continue
        value = payload[key]
        if value is not None and value != '':
            return value
    return None


class IbBarData(_IbContainerBase):
    """Historical OHLCV bar container supporting TWS and Client Portal keys."""

    def __init__(
        self,
        bar_info: Any,
        symbol_name: Any = None,
        asset_type: Any = 'STK',
        has_been_json_encoded: Any = False,
    ) -> None:
        """Initialize IB bar container."""
        super().__init__(
            'bar_info',
            bar_info,
            symbol_name=symbol_name,
            asset_type=asset_type,
            has_been_json_encoded=has_been_json_encoded,
        )
        self.bar_info = bar_info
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

    def get_symbol_name(self) -> str:
        """Return symbol name."""
        return str(self.symbol_name or '')

    def get_asset_type(self) -> str:
        """Return asset type."""
        return str(self.asset_type)

    def get_server_time(self) -> str | None:
        """Return bar timestamp string."""
        return self.date_val

    def get_open_time(self) -> str | None:
        """Return bar open timestamp string."""
        return self.date_val

    def get_open_price(self) -> float:
        """Return open price."""
        return self.open_val

    def get_high_price(self) -> float:
        """Return high price."""
        return self.high_val

    def get_low_price(self) -> float:
        """Return low price."""
        return self.low_val

    def get_close_price(self) -> float:
        """Return close price."""
        return self.close_val

    def get_volume(self) -> int:
        """Return integer bar volume."""
        return self.volume_val

    def get_amount(self) -> None:
        """Return notional amount (None for IB)."""
        return None

    def get_close_time(self) -> str | None:
        """Return bar close timestamp string."""
        return self.date_val

    def get_bar_status(self) -> bool:
        """Return bar completion flag."""
        return True

    def get_num_trades(self) -> int:
        """Return trade/bar count."""
        return self.bar_count

    def get_wap(self) -> float:
        """Return weighted average price."""
        return self.wap_val

    def get_all_data(self) -> dict[str, Any]:
        """Return all normalized bar fields."""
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

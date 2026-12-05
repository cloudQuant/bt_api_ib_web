"""Typed real-time and partitioned PnL container for IBKR REST and WebSocket spl."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from bt_api_base.containers.auto_init_mixin import AutoInitMixin

from bt_api_ib_web.containers.ib._base import (
    _first_float,
    _first_int,
    _first_text,
    _IbContainerMixin,
)


class IbPnlData(_IbContainerMixin, AutoInitMixin):
    """Account/partition PnL container normalizing /iserver/account/pnl/partitioned and WS spl."""

    def __init__(
        self,
        pnl_info: Any,
        partition_key: str | None = None,
        has_been_json_encoded: bool = False,
    ) -> None:
        self.event = 'PnlEvent'
        self.pnl_info = pnl_info
        self.partition_key = partition_key
        self.has_been_json_encoded = bool(has_been_json_encoded)
        self._init_ib_meta(symbol_name='ALL', asset_type='ALL')
        self.account_id: str | None = None
        self.segment: str | None = None
        self.row_type: int | None = None
        self.daily_pnl: float | None = None
        self.unrealized_pnl: float | None = None
        self.realized_pnl: float | None = None
        self.net_liquidation: float | None = None
        self.excess_liquidity: float | None = None
        self.market_value: float | None = None

    def get_event(self) -> str:
        return self.event

    def init_data(self) -> IbPnlData:
        """Idempotently parse single partition or WebSocket spl PnL payload."""
        if self._initialized:
            return self
        info = self.pnl_info if isinstance(self.pnl_info, Mapping) else {}
        if 'args' in info and isinstance(info['args'], Mapping):
            args_map = info['args']
            if args_map and all(isinstance(v, Mapping) for v in args_map.values()):
                first_k = next(iter(args_map))
                self.partition_key = self.partition_key or str(first_k)
                info = args_map[first_k]
            else:
                info = args_map
        elif 'upnl' in info and isinstance(info['upnl'], Mapping) and info['upnl']:
            first_k = next(iter(info['upnl']))
            first_v = info['upnl'][first_k]
            if isinstance(first_v, Mapping):
                self.partition_key = self.partition_key or str(first_k)
                info = first_v

        if self.partition_key and '.' in self.partition_key:
            acct, seg = self.partition_key.split('.', 1)
            self.account_id = acct or None
            self.segment = seg or None
        elif self.partition_key:
            self.account_id = self.partition_key
        else:
            self.account_id = _first_text(info, 'account_id', 'acctId') or None

        self.row_type = _first_int(info, 'rowType', 'row_type')
        self.daily_pnl = _first_float(info, 'dpl', 'daily_pnl', 'dailyPnL')
        self.unrealized_pnl = _first_float(info, 'upl', 'upnl', 'unrealized_pnl', 'unrealizedPnL')
        self.realized_pnl = _first_float(info, 'rpl', 'realized_pnl', 'realizedPnL')
        self.net_liquidation = _first_float(info, 'nl', 'net_liquidation', 'netLiquidation')
        self.excess_liquidity = _first_float(info, 'el', 'excess_liquidity', 'excessLiquidity')
        self.market_value = _first_float(info, 'mv', 'market_value', 'marketValue')
        self._initialized = True
        return self

    @classmethod
    def from_partitioned_response(cls, payload: Any) -> list[IbPnlData]:
        """Parse /iserver/account/pnl/partitioned or WS spl dict into a list of IbPnlData."""
        if not isinstance(payload, Mapping):
            return []
        partitions = payload.get('upnl') or payload.get('args')
        if isinstance(partitions, Mapping) and partitions:
            items: list[IbPnlData] = []
            for key, row in partitions.items():
                if isinstance(row, Mapping):
                    items.append(cls(row, partition_key=str(key)).init_data())
            if items:
                return items
        return [cls(payload).init_data()]

    def get_account_id(self) -> str | None:
        return self.account_id

    def get_daily_pnl(self) -> float | None:
        return self.daily_pnl

    def get_unrealized_pnl(self) -> float | None:
        return self.unrealized_pnl

    def get_realized_pnl(self) -> float | None:
        return self.realized_pnl

    def get_net_liquidation(self) -> float | None:
        return self.net_liquidation

    def get_excess_liquidity(self) -> float | None:
        return self.excess_liquidity

    def get_market_value(self) -> float | None:
        return self.market_value

    def get_all_data(self) -> dict[str, Any]:
        return {
            'exchange_name': self.exchange_name,
            'partition_key': self.partition_key,
            'account_id': self.account_id,
            'segment': self.segment,
            'row_type': self.row_type,
            'daily_pnl': self.daily_pnl,
            'unrealized_pnl': self.unrealized_pnl,
            'realized_pnl': self.realized_pnl,
            'net_liquidation': self.net_liquidation,
            'excess_liquidity': self.excess_liquidity,
            'market_value': self.market_value,
        }

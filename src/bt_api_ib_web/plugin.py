"""Plugin registration entry point for Interactive Brokers Web API."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bt_api_base.registry import ExchangeRegistry

from bt_api_base.balance_utils import simple_balance_handler as _ib_web_balance_handler
from bt_api_base.plugins.protocol import PluginInfo

from bt_api_ib_web import __version__
from bt_api_ib_web.exchange_data import (
    IbWebExchangeDataForex,
    IbWebExchangeDataFuture,
    IbWebExchangeDataOption,
    IbWebExchangeDataStock,
)
from bt_api_ib_web.runtime.feed import (
    IbWebRequestDataForex,
    IbWebRequestDataFuture,
    IbWebRequestDataOption,
    IbWebRequestDataStock,
)

_ROUTE_SPECS = (
    ('IB_WEB___STK', IbWebRequestDataStock, IbWebExchangeDataStock),
    ('IB_WEB___FUT', IbWebRequestDataFuture, IbWebExchangeDataFuture),
    ('IB_WEB___OPT', IbWebRequestDataOption, IbWebExchangeDataOption),
    ('IB_WEB___CASH', IbWebRequestDataForex, IbWebExchangeDataForex),
)


def register_plugin(registry: type[ExchangeRegistry]) -> PluginInfo:
    """Register direct IB Web feeds, exchange data, and balance handlers."""
    for route, feed_cls, data_cls in _ROUTE_SPECS:
        registry.register_feed(route, feed_cls)
        registry.register_exchange_data(route, data_cls)
        registry.register_balance_handler(route, _ib_web_balance_handler)

    return PluginInfo(
        name='bt_api_ib_web',
        version=__version__,
        core_requires=">=1.0.0,<2.0.0",
        supported_exchanges=('IB_WEB___STK', 'IB_WEB___FUT', 'IB_WEB___OPT', 'IB_WEB___CASH'),
        supported_asset_types=('STK', 'FUT', 'OPT', 'CASH'),
    )

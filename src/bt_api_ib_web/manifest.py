"""Single VenuePluginManifest entry point for bt_api_ib_web (I16-P06 / I22)."""

from __future__ import annotations

from bt_api_base.contracts.plugins import RouteDescriptor, VenuePluginManifest
from bt_api_base.contracts.ports import MarketStreamPort

__all__ = ['build_manifest']

_COMMON_CAPS = frozenset(
    {
        'market_stream',
        'kline_history',
        'account_snapshot',
        'positions_snapshot',
        'orders_snapshot',
        'place_order',
        'cancel_order',
        'amend_order',
    }
)


def build_manifest() -> VenuePluginManifest:
    """Return L1 VenuePluginManifest for Interactive Brokers Web API."""
    routes: dict[str, RouteDescriptor] = {}
    for mkt, feed_cls, exch_cls in (
        ('STK', 'IbWebRequestDataStock', 'IbWebExchangeDataStock'),
        ('FUT', 'IbWebRequestDataFuture', 'IbWebExchangeDataFuture'),
        ('OPT', 'IbWebRequestDataOption', 'IbWebExchangeDataOption'),
        ('CASH', 'IbWebRequestDataForex', 'IbWebExchangeDataForex'),
    ):
        rkey = f'IB_WEB___{mkt}'
        routes[rkey] = RouteDescriptor(
            route_key=rkey,
            market_type=mkt,
            feed_ref=f'bt_api_ib_web.runtime.feed:{feed_cls}',
            exchange_data_ref=f'bt_api_ib_web.exchange_data:{exch_cls}',
            normalization_spec_ref='bt_api_ib_web.normalization_policy:normalization_policy',
            route_driver_ref='bt_api_ib_web.live_route_driver:create_ib_web_live_route_driver',
            amend_semantics='amend_atomic',
            capabilities=_COMMON_CAPS,
            typed_ports={MarketStreamPort: 'bt_api_ib_web.runtime.stream:IbWebDataStream'},
        )
    return VenuePluginManifest(
        venue='IB_WEB',
        credential_slots=('cookie_source', 'access_token'),
        routes=routes,
    )

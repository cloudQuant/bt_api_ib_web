"""Multi-contract snapshot, Greeks, unsubscribe, regulatory snapshot, and HMDS history mixin."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from bt_api_ib_web.containers.ib.ib_bar import IbBarData
from bt_api_ib_web.containers.ib.ib_greeks import IbGreeksData
from bt_api_ib_web.containers.ib.ib_orderbook import IbOrderBookData
from bt_api_ib_web.containers.ib.ib_ticker import IbTickerData
from bt_api_ib_web.exchange_data import IbWebExchangeData

_OPTION_GREEKS_FIELDS = (
    '31',
    '84',
    '86',
    '7283',
    '7308',
    '7309',
    '7310',
    '7311',
    '7635',
    '7638',
)


class MarketDataMixin:
    """Official IBKR Web API Market Data & HMDS endpoints complementing get_tick/get_kline."""

    asset_type: str
    _params: IbWebExchangeData
    _subscribed_conids: set[int]
    _get: Callable[..., Any]
    _post: Callable[..., Any]
    get_tick: Callable[..., Any]
    _resolve_conid_param: Callable[..., int]

    def get_market_snapshot(
        self,
        symbols: Any,
        fields: Sequence[str] | None = None,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Fetch live market data snapshot for one or multiple symbols/conids."""
        items = (
            list(symbols)
            if isinstance(symbols, (list, tuple, set))
            else [symbols]
        )
        if not items:
            raise ValueError('symbols must not be empty')
        conids = [self._resolve_conid_param(item, extra_data) for item in items]
        raw_fields = (
            self._params.default_snapshot_fields if fields is None else fields
        )
        clean_fields = [str(f).strip() for f in raw_fields if str(f).strip()]
        params: dict[str, Any] = {'conids': ','.join(str(c) for c in conids)}
        if clean_fields:
            params['fields'] = ','.join(clean_fields)
        subscribed = getattr(self, '_subscribed_conids', None)
        if subscribed is not None:
            subscribed.update(conids)
        resp = self._get('/iserver/marketdata/snapshot', params=params)
        if not as_container:
            return resp
        rows = resp if isinstance(resp, list) else ([resp] if isinstance(resp, dict) else [])
        sec_type = getattr(self, 'asset_type', 'STK')
        return [
            IbTickerData(row, asset_type=sec_type).init_data()
            for row in rows
            if isinstance(row, dict)
        ]

    def get_option_greeks(
        self,
        symbol: Any,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Fetch option Greeks & IV snapshot (7308-7311, 7283, 7635, 7638) via /iserver/marketdata/snapshot."""
        fields = list(kwargs.pop('fields', _OPTION_GREEKS_FIELDS))
        row = self.get_tick(
            symbol, extra_data=extra_data, fields=fields, as_container=False, **kwargs
        )
        if not as_container:
            return row
        return IbGreeksData(row, symbol_name=symbol, asset_type='OPT').init_data()

    def unsubscribe_market_data(
        self, symbol: Any, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Unsubscribe backend market data stream for a single contract via POST /iserver/marketdata/unsubscribe."""
        conid = self._resolve_conid_param(symbol, extra_data)
        subscribed = getattr(self, '_subscribed_conids', None)
        if subscribed is not None:
            subscribed.discard(conid)
        return self._post(
            '/iserver/marketdata/unsubscribe', json_data={'conid': conid}
        )

    def unsubscribe_all_market_data(
        self, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Unsubscribe all open backend market data streams via GET /iserver/marketdata/unsubscribeall."""
        subscribed = getattr(self, '_subscribed_conids', None)
        if subscribed is not None:
            subscribed.clear()
        return self._get('/iserver/marketdata/unsubscribeall')

    def get_regulatory_snapshot(
        self,
        symbol: Any,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Request a paid/NBBO regulatory snapshot via GET /md/regsnapshot."""
        conid = self._resolve_conid_param(symbol, extra_data)
        resp = self._get('/md/regsnapshot', params={'conid': str(conid)})
        if not as_container:
            return resp
        return IbOrderBookData(
            resp, symbol_name=symbol, asset_type=getattr(self, 'asset_type', 'STK')
        ).init_data()

    def get_hmds_history(
        self,
        symbol: Any,
        period: str,
        bar: str | None = None,
        bar_type: str | None = None,
        start_time: str | None = None,
        direction: int | None = None,
        outside_rth: bool | None = None,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Request HMDS historical OHLC bars via GET /hmds/history."""
        conid = self._resolve_conid_param(symbol, extra_data)
        period_str = str(period or '').strip()
        if not period_str:
            raise ValueError('period is required')
        params: dict[str, Any] = {'conid': str(conid), 'period': period_str}
        if bar not in (None, ''):
            params['bar'] = str(self._params.kline_periods.get(bar, bar)).strip()
        if bar_type not in (None, ''):
            params['barType'] = str(bar_type).strip()
        if start_time not in (None, ''):
            params['startTime'] = str(start_time).strip()
        if direction is not None:
            if isinstance(direction, bool) or direction not in (-1, 1):
                raise ValueError('direction must be -1 or 1')
            params['direction'] = str(direction)
        if outside_rth is not None:
            params['outsideRth'] = 'true' if bool(outside_rth) else 'false'
        resp = self._get('/hmds/history', params=params)
        if not as_container:
            return resp
        bars = resp.get('data', []) if isinstance(resp, dict) else (resp if isinstance(resp, list) else [])
        sec_type = getattr(self, 'asset_type', 'STK')
        return [
            IbBarData(item, symbol_name=symbol, asset_type=sec_type).init_data()
            for item in bars
            if isinstance(item, dict)
        ]

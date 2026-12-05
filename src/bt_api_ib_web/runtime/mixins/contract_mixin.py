"""Contract, SecDef, option chain, schedule, and FX rate endpoints for IBKR Web API."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from bt_api_ib_web.exchange_data import IbWebExchangeData, validate_url_segment


def _join_csv(values: Any) -> str:
    if isinstance(values, (str, int)):
        text = str(values).strip()
        if not text:
            raise ValueError('Empty identifier list')
        return text
    if isinstance(values, Sequence):
        parts = [str(item).strip() for item in values if str(item).strip()]
        if parts:
            return ','.join(parts)
    raise ValueError('Expected non-empty symbol/conid value or sequence')


class ContractMixin:
    """Official IBKR Web API Contract, SecDef, Option Chain & FX endpoints."""

    asset_type: str
    exchange_name: str
    base_url: str
    _params: IbWebExchangeData
    _get: Callable[..., Any]
    _post: Callable[..., Any]
    get_symbol_info: Callable[..., dict[str, Any]]
    _resolve_conid_param: Callable[..., int]

    def search_futures(
        self, symbols: str | Sequence[str], extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Search future contracts by underlying symbol(s) via GET /trsrv/futures."""
        return self._get('/trsrv/futures', params={'symbols': _join_csv(symbols)})

    def get_trsrv_secdef(
        self,
        conids: int | str | Sequence[int | str],
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch security definitions by conid(s) via GET /trsrv/secdef."""
        return self._get('/trsrv/secdef', params={'conids': _join_csv(conids)})

    def get_trading_schedule(
        self,
        asset_class: str,
        symbol: str,
        exchange: str | None = None,
        exchange_filter: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch contract trading schedule via GET /trsrv/secdef/schedule."""
        ac = str(asset_class or '').strip().upper()
        sym = str(symbol or '').strip()
        if not ac or not sym:
            raise ValueError('asset_class and symbol are required')
        params: dict[str, Any] = {'assetClass': ac, 'symbol': sym}
        if exchange not in (None, ''):
            params['exchange'] = str(exchange).strip()
        if exchange_filter not in (None, ''):
            params['exchangeFilter'] = str(exchange_filter).strip()
        return self._get('/trsrv/secdef/schedule', params=params)

    def get_all_conids(
        self,
        exchange: str,
        asset_class: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch all tradable stock conids on an exchange via GET /trsrv/all-conids."""
        exch = str(exchange or '').strip()
        if not exch:
            raise ValueError('exchange is required')
        params: dict[str, Any] = {'exchange': exch}
        if asset_class not in (None, ''):
            params['assetClass'] = str(asset_class).strip().upper()
        return self._get('/trsrv/all-conids', params=params)

    def get_contract_info(
        self,
        conid: Any,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Fetch contract details by conid via GET /iserver/contract/{conid}/info."""
        resolved = self._resolve_conid_param(conid, extra_data)
        resp = self._get(f'/iserver/contract/{resolved}/info')
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_symbol import IbSymbolData

        return IbSymbolData(
            resp, symbol_name=conid, asset_type=getattr(self, 'asset_type', 'STK')
        ).init_data()

    def get_contract_info_and_rules(
        self,
        conid: Any,
        is_buy: bool = True,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Fetch combined contract info and trading rules via GET /iserver/contract/{conid}/info-and-rules."""
        resolved = self._resolve_conid_param(conid, extra_data)
        params = {'isBuy': 'true' if bool(is_buy) else 'false'}
        resp = self._get(
            f'/iserver/contract/{resolved}/info-and-rules', params=params
        )
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_symbol import IbSymbolData

        return IbSymbolData(
            resp, symbol_name=conid, asset_type=getattr(self, 'asset_type', 'STK')
        ).init_data()

    def get_contract_algos(
        self,
        conid: Any,
        algos: str | None = None,
        add_description: bool | int | None = None,
        add_params: bool | int | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Search supported IB Algo parameters via GET /iserver/contract/{conid}/algos."""
        resolved = self._resolve_conid_param(conid, extra_data)
        params: dict[str, Any] = {}
        if algos not in (None, ''):
            params['algos'] = str(algos).strip()
        if add_description is not None:
            params['addDescription'] = 1 if bool(add_description) else 0
        if add_params is not None:
            params['addParams'] = 1 if bool(add_params) else 0
        return self._get(
            f'/iserver/contract/{resolved}/algos', params=params or None
        )

    def get_contract_rules(
        self,
        conid: Any,
        is_buy: bool = True,
        exchange: str | None = None,
        modify_order: bool = False,
        order_id: int | str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Query order increment/tif/price rules via POST /iserver/contract/rules."""
        resolved = self._resolve_conid_param(conid, extra_data)
        payload: dict[str, Any] = {
            'conid': resolved,
            'isBuy': bool(is_buy),
            'modifyOrder': bool(modify_order),
        }
        if exchange not in (None, ''):
            payload['exchange'] = str(exchange).strip()
        if order_id not in (None, ''):
            payload['orderId'] = validate_url_segment('order_id', order_id)
        return self._post('/iserver/contract/rules', json_data=payload)

    def post_secdef_search(
        self,
        symbol: str,
        sec_type: str | None = None,
        name: bool | None = None,
        more: bool | None = None,
        fund: bool | None = None,
        pattern: bool | None = None,
        referrer: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Search contracts via POST /iserver/secdef/search with extended filter flags."""
        sym = str(symbol or '').strip()
        if not sym:
            raise ValueError('symbol is required')
        payload: dict[str, Any] = {'symbol': sym}
        if sec_type not in (None, ''):
            payload['secType'] = str(sec_type).strip().upper()
        for key, val in (
            ('name', name),
            ('more', more),
            ('fund', fund),
            ('pattern', pattern),
        ):
            if val is not None:
                payload[key] = bool(val)
        if referrer not in (None, ''):
            payload['referrer'] = str(referrer).strip()
        return self._post('/iserver/secdef/search', json_data=payload)

    def get_secdef_info(
        self,
        conid: Any,
        sec_type: str | None = None,
        month: str | None = None,
        exchange: str | None = None,
        strike: float | str | None = None,
        right: str | None = None,
        issuer_id: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch derivative/option/future contract definitions via GET /iserver/secdef/info."""
        resolved = self._resolve_conid_param(conid, extra_data)
        params: dict[str, Any] = {'conid': str(resolved)}
        if sec_type not in (None, ''):
            params['sectype'] = str(sec_type).strip().upper()
        if month not in (None, ''):
            params['month'] = str(month).strip()
        if exchange not in (None, ''):
            params['exchange'] = str(exchange).strip()
        if strike not in (None, ''):
            params['strike'] = str(strike).strip()
        if right not in (None, ''):
            params['right'] = str(right).strip().upper()
        if issuer_id not in (None, ''):
            params['issuerId'] = str(issuer_id).strip()
        return self._get('/iserver/secdef/info', params=params)

    def get_secdef_strikes(
        self,
        conid: Any,
        sec_type: str = 'OPT',
        month: str = '',
        exchange: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch option chain strikes for an underlying conid via GET /iserver/secdef/strikes."""
        resolved = self._resolve_conid_param(conid, extra_data)
        month_val = str(month or '').strip()
        if not month_val:
            raise ValueError('month is required for get_secdef_strikes')
        params: dict[str, Any] = {
            'conid': str(resolved),
            'sectype': str(sec_type or 'OPT').strip().upper(),
            'month': month_val,
        }
        if exchange not in (None, ''):
            params['exchange'] = str(exchange).strip()
        return self._get('/iserver/secdef/strikes', params=params)

    def get_bond_filters(
        self,
        symbol: str = 'BOND',
        issue_id: str = '',
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch bond filter metadata via GET /iserver/secdef/bond-filters."""
        issue = str(issue_id or '').strip()
        if not issue:
            raise ValueError('issue_id is required')
        params = {'symbol': str(symbol or 'BOND').strip(), 'issueId': issue}
        return self._get('/iserver/secdef/bond-filters', params=params)

    def get_currency_pairs(
        self, currency: str = 'USD', extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch tradable FX currency pairs for a target currency via GET /iserver/currency/pairs."""
        ccy = validate_url_segment('currency', currency).upper()
        return self._get('/iserver/currency/pairs', params={'currency': ccy})

    def get_exchange_rate(
        self,
        source: str,
        target: str = 'USD',
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch FX spot conversion rate via GET /iserver/exchangerate."""
        src = validate_url_segment('source', source).upper()
        tgt = validate_url_segment('target', target).upper()
        return self._get(
            '/iserver/exchangerate', params={'source': src, 'target': tgt}
        )

    def get_exchange_info(
        self, symbol: Any = None, extra_data: Any = None, **kwargs: Any
    ) -> dict[str, Any]:
        """Return contract specification when symbol is provided, or venue config summary."""
        if symbol not in (None, '', 'ALL'):
            return self.get_symbol_info(symbol, asset_type=kwargs.get('asset_type'))
        params = getattr(self, '_params', None) or IbWebExchangeData(
            getattr(self, 'asset_type', 'STK')
        )
        return {
            'exchange_name': getattr(self, 'exchange_name', params.exchange_name),
            'asset_type': getattr(self, 'asset_type', 'STK'),
            'rest_url': getattr(self, 'base_url', params.rest_url),
            'wss_url': params.wss_url,
            'kline_periods': dict(params.kline_periods),
            'order_type_map': dict(params.order_type_map),
            'tif_map': dict(params.tif_map),
            'sec_type_map': dict(params.sec_type_map),
            'default_snapshot_fields': list(params.default_snapshot_fields),
        }

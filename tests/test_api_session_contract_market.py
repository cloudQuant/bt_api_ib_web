"""Unit tests for API-01 Session, Contract/SecDef, and Market Data/HMDS endpoints."""
from __future__ import annotations

from typing import Any

import pytest

from bt_api_ib_web.exchange_data import IbWebExchangeDataStock
from bt_api_ib_web.runtime.feed import IbWebRequestData


def _stub_feed() -> tuple[IbWebRequestData, list[tuple[str, str, Any]]]:
    feed = object.__new__(IbWebRequestData)
    feed.exchange_name = 'IB_WEB'
    feed.asset_type = 'STK'
    feed.base_url = 'https://localhost:5000'
    feed._params = IbWebExchangeDataStock()
    feed._authenticated = True
    feed._subscribed_conids = set()
    feed._symbol_info_cache = {}
    calls: list[tuple[str, str, Any]] = []
    feed._get = lambda path, params=None, **kw: calls.append(('GET', path, params)) or {'ok': True}  # type: ignore[method-assign]
    feed._post = lambda path, json_data=None, **kw: calls.append(('POST', path, json_data)) or {'ok': True}  # type: ignore[method-assign]
    feed._request = lambda method, path, **kw: calls.append((method, path, kw)) or {'ok': True}  # type: ignore[method-assign]
    return feed, calls


def test_session_and_oauth_endpoints_dispatch_official_paths() -> None:
    feed, calls = _stub_feed()

    feed.tickle()
    feed.get_server_time()
    feed.init_brokerage_session(publish=True, compete=False)
    feed.sso_validate()
    feed.get_oauth2_token(client_assertion='signed.jwt.value', scope='read')
    feed.oauth_request_token()
    feed.oauth_access_token()
    feed.oauth_live_session_token(diffie_hellman_challenge='dh123')
    feed.create_sso_session('cred-1', ip='127.0.0.1')
    feed.logout()

    assert feed._authenticated is False
    assert ('POST', '/tickle', None) in calls
    assert ('POST', '/iserver/auth/ssodh/init', {'publish': True, 'compete': False}) in calls
    assert ('GET', '/sso/validate', None) in calls
    assert ('POST', '/logout', None) in calls
    assert ('POST', '/gw/api/v1/sso-sessions', {'credential': 'cred-1', 'ip': '127.0.0.1'}) in calls

    oauth2_call = next(c for c in calls if c[1] == '/oauth2/api/v1/token')
    assert oauth2_call[0] == 'POST'
    assert oauth2_call[2]['data']['grant_type'] == 'client_credentials'
    assert oauth2_call[2]['data']['client_assertion'] == 'signed.jwt.value'


def test_contract_secdef_option_strikes_and_fx_endpoints() -> None:
    feed, calls = _stub_feed()

    feed.search_futures(['ES', 'NQ'])
    feed.get_trsrv_secdef([265598, 756733])
    feed.get_trading_schedule('STK', 'AAPL', exchange='NASDAQ')
    feed.get_all_conids('NASDAQ', asset_class='STK')
    feed.get_contract_info(265598)
    feed.get_contract_info_and_rules(265598, is_buy=False)
    feed.get_contract_algos(265598, algos='Adaptive', add_description=True, add_params=True)
    feed.get_contract_rules(265598, is_buy=True, exchange='SMART', modify_order=True, order_id='99')
    feed.post_secdef_search('AAPL', sec_type='STK', name=False, more=True)
    feed.get_secdef_info(265598, sec_type='OPT', month='DEC26', strike=200, right='C')
    feed.get_secdef_strikes(265598, sec_type='OPT', month='DEC26')
    feed.get_bond_filters('BOND', issue_id='e1400715')
    feed.get_currency_pairs('eur')
    feed.get_exchange_rate('eur', 'usd')

    info = feed.get_exchange_info()
    assert info['exchange_name'] == 'IB_WEB'
    assert '1m' in info['kline_periods']

    assert ('GET', '/trsrv/futures', {'symbols': 'ES,NQ'}) in calls
    assert ('GET', '/trsrv/secdef', {'conids': '265598,756733'}) in calls
    assert ('GET', '/iserver/contract/265598/info', None) in calls
    assert ('GET', '/iserver/contract/265598/info-and-rules', {'isBuy': 'false'}) in calls
    assert ('GET', '/iserver/secdef/strikes', {'conid': '265598', 'sectype': 'OPT', 'month': 'DEC26'}) in calls
    assert ('GET', '/iserver/currency/pairs', {'currency': 'EUR'}) in calls
    assert ('GET', '/iserver/exchangerate', {'source': 'EUR', 'target': 'USD'}) in calls

    with pytest.raises(ValueError, match='month is required'):
        feed.get_secdef_strikes(265598, month='')


def test_market_snapshot_unsubscribe_regulatory_and_hmds_history() -> None:
    feed, calls = _stub_feed()

    feed.get_market_snapshot([265598, 756733], fields=['31', '84'])
    assert feed._subscribed_conids == {265598, 756733}
    assert ('GET', '/iserver/marketdata/snapshot', {'conids': '265598,756733', 'fields': '31,84'}) in calls

    feed.unsubscribe_market_data(265598)
    assert feed._subscribed_conids == {756733}
    assert ('POST', '/iserver/marketdata/unsubscribe', {'conid': 265598}) in calls

    feed.unsubscribe_all_market_data()
    assert feed._subscribed_conids == set()
    assert ('GET', '/iserver/marketdata/unsubscribeall', None) in calls

    feed.get_regulatory_snapshot(265598)
    assert ('GET', '/md/regsnapshot', {'conid': '265598'}) in calls

    feed.get_hmds_history(265598, period='1w', bar='1h', bar_type='Last', direction=-1, outside_rth=False)
    assert (
        'GET',
        '/hmds/history',
        {
            'conid': '265598',
            'period': '1w',
            'bar': '1h',
            'barType': 'Last',
            'direction': '-1',
            'outsideRth': 'false',
        },
    ) in calls

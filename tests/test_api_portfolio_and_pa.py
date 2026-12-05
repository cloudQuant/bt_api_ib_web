"""Unit tests for API-03 Brokerage Accounts, Portfolio, Positions v2, and PortfolioAnalyst."""
from __future__ import annotations

from typing import Any

import pytest

from bt_api_ib_web.exchange_data import IbWebExchangeDataStock
from bt_api_ib_web.runtime.feed import IbWebRequestData


def _stub_feed() -> tuple[IbWebRequestData, list[tuple[str, str, Any]]]:
    feed = object.__new__(IbWebRequestData)
    feed.asset_type = 'STK'
    feed.account_id = 'DU123456'
    feed._params = IbWebExchangeDataStock()
    calls: list[tuple[str, str, Any]] = []
    feed._get = lambda path, params=None, **kw: calls.append(('GET', path, params)) or {'ok': True}  # type: ignore[method-assign]
    feed._post = lambda path, json_data=None, **kw: calls.append(('POST', path, json_data)) or {'ok': True}  # type: ignore[method-assign]
    return feed, calls


def test_brokerage_accounts_pnl_and_summary_subendpoints() -> None:
    feed, calls = _stub_feed()

    feed.get_brokerage_accounts()
    feed.switch_account('DU999999', update_default=True)
    assert feed.account_id == 'DU999999'

    feed.search_dynamic_account('DU99')
    feed.set_dynamic_account('DU999999')
    feed.get_account_pnl_partitioned()
    feed.get_account_summary_available_funds()
    feed.get_account_summary_balances()
    feed.get_account_summary_margins()
    feed.get_account_summary_market_value()
    feed.get_signatures_and_owners()

    assert ('GET', '/iserver/accounts', None) in calls
    assert ('POST', '/iserver/account', {'acctId': 'DU999999'}) in calls
    assert ('GET', '/iserver/account/search/DU99', None) in calls
    assert ('POST', '/iserver/dynaccount', {'acctId': 'DU999999'}) in calls
    assert ('GET', '/iserver/account/pnl/partitioned', None) in calls
    assert ('GET', '/iserver/account/DU999999/summary/available_funds', None) in calls
    assert ('GET', '/iserver/account/DU999999/summary/balances', None) in calls
    assert ('GET', '/iserver/account/DU999999/summary/margins', None) in calls
    assert ('GET', '/iserver/account/DU999999/summary/market_value', None) in calls
    assert ('GET', '/acesws/DU999999/signatures-and-owners', None) in calls


def test_portfolio_ledger_allocation_positions_v2_and_combo_positions() -> None:
    feed, calls = _stub_feed()

    feed.get_portfolio_accounts()
    feed.get_portfolio_subaccounts()
    feed.get_portfolio_subaccounts_page(page=2)
    feed.get_portfolio_account_meta()
    feed.get_portfolio_summary()
    feed.get_portfolio_ledger()
    feed.get_portfolio_allocation()
    feed.get_portfolio_allocation_all(['DU123456', 'DU654321'])
    feed.get_positions_v2(sort='mktValue', direction='desc')
    feed.get_position_by_conid(265598)
    feed.get_positions_by_conid_all_accounts(265598)
    feed.get_combo_positions(nocache=True)
    feed.invalidate_positions_cache()

    assert ('GET', '/portfolio/accounts', None) in calls
    assert ('GET', '/portfolio/subaccounts', None) in calls
    assert ('GET', '/portfolio/subaccounts2', {'page': '2'}) in calls
    assert ('GET', '/portfolio/DU123456/meta', None) in calls
    assert ('GET', '/portfolio/DU123456/summary', None) in calls
    assert ('GET', '/portfolio/DU123456/ledger', None) in calls
    assert ('GET', '/portfolio/DU123456/allocation', None) in calls
    assert ('POST', '/portfolio/allocation', {'acctIds': ['DU123456', 'DU654321']}) in calls
    assert ('GET', '/portfolio2/DU123456/positions', {'sort': 'mktValue', 'direction': 'desc'}) in calls
    assert ('GET', '/portfolio/DU123456/position/265598', None) in calls
    assert ('GET', '/portfolio/positions/265598', None) in calls
    assert ('GET', '/portfolio/DU123456/combo/positions', {'nocache': 'true'}) in calls
    assert ('POST', '/portfolio/DU123456/positions/invalidate', None) in calls

    with pytest.raises(ValueError, match='Invalid page'):
        feed.get_portfolio_subaccounts_page(page=-1)


def test_portfolio_analyst_performance_allperiods_and_transactions() -> None:
    feed, calls = _stub_feed()

    feed.get_pa_performance(period='1Y', freq='D')
    feed.get_pa_allperiods()
    feed.get_pa_transactions(conids=[265598, 756733], currency='eur', days=30)

    assert (
        'POST',
        '/pa/performance',
        {'acctIds': ['DU123456'], 'period': '1Y', 'freq': 'D'},
    ) in calls
    assert ('POST', '/pa/allperiods', {'acctIds': ['DU123456']}) in calls
    assert (
        'POST',
        '/pa/transactions',
        {
            'acctIds': ['DU123456'],
            'conids': [265598, 756733],
            'currency': 'EUR',
            'days': 30,
        },
    ) in calls

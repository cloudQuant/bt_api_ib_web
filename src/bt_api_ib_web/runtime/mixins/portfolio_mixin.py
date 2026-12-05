"""Brokerage accounts, Portfolio, Positions v2, Ledger, PnL, and PortfolioAnalyst mixin."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from bt_api_base.functions.utils import from_dict_get_int

from bt_api_ib_web.exchange_data import validate_url_segment


class PortfolioMixin:
    """Official IBKR Web API Brokerage Accounts, Portfolio, Positions, and PortfolioAnalyst."""

    account_id: str | None
    _get: Callable[..., Any]
    _post: Callable[..., Any]
    _get_account_id: Callable[..., str]
    _resolve_conid_param: Callable[..., int]

    def _resolve_account_list(
        self, account_ids: Sequence[str] | str | None, extra_data: Any = None
    ) -> list[str]:
        if account_ids is None:
            return [self._get_account_id(extra_data)]
        raw_items = (
            [account_ids] if isinstance(account_ids, str) else list(account_ids)
        )
        cleaned = [
            validate_url_segment('account_id', item)
            for item in raw_items
            if str(item).strip()
        ]
        if not cleaned:
            raise ValueError('account_ids must contain at least one valid account_id')
        return cleaned

    # ── Brokerage Accounts & Partitioned PnL (/iserver/*, /acesws/*) ──

    def get_brokerage_accounts(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Fetch tradable brokerage accounts and capabilities via GET /iserver/accounts."""
        return self._get('/iserver/accounts')

    def switch_account(
        self,
        account_id: Any,
        *,
        update_default: bool = False,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Switch active IServer trading account via POST /iserver/account."""
        safe_acct = validate_url_segment('account_id', account_id)
        result = self._post('/iserver/account', json_data={'acctId': safe_acct})
        if update_default:
            self.account_id = safe_acct
        return result

    def search_dynamic_account(
        self, search_pattern: str, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Search dynamic accounts matching pattern via GET /iserver/account/search/{searchPattern}."""
        safe_pattern = validate_url_segment('search_pattern', search_pattern)
        return self._get(f'/iserver/account/search/{safe_pattern}')

    def set_dynamic_account(
        self, account_id: Any, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Set active dynamic account via POST /iserver/dynaccount."""
        safe_acct = validate_url_segment('account_id', account_id)
        return self._post('/iserver/dynaccount', json_data={'acctId': safe_acct})

    def get_account_pnl_partitioned(
        self,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Fetch partitioned real-time daily and unrealized PnL via GET /iserver/account/pnl/partitioned."""
        resp = self._get('/iserver/account/pnl/partitioned')
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_pnl import IbPnlData

        return IbPnlData.from_partitioned_response(resp)

    def get_account_summary_available_funds(
        self, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch available funds breakdown via GET /iserver/account/{accountId}/summary/available_funds."""
        acct = self._get_account_id(extra_data)
        return self._get(f'/iserver/account/{acct}/summary/available_funds')

    def get_account_summary_balances(
        self, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch account balances breakdown via GET /iserver/account/{accountId}/summary/balances."""
        acct = self._get_account_id(extra_data)
        return self._get(f'/iserver/account/{acct}/summary/balances')

    def get_account_summary_margins(
        self, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch account margins breakdown via GET /iserver/account/{accountId}/summary/margins."""
        acct = self._get_account_id(extra_data)
        return self._get(f'/iserver/account/{acct}/summary/margins')

    def get_account_summary_market_value(
        self, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch account market value breakdown via GET /iserver/account/{accountId}/summary/market_value."""
        acct = self._get_account_id(extra_data)
        return self._get(f'/iserver/account/{acct}/summary/market_value')

    def get_signatures_and_owners(
        self, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch account applicant signatures and owners via GET /acesws/{accountId}/signatures-and-owners."""
        acct = self._get_account_id(extra_data)
        return self._get(f'/acesws/{acct}/signatures-and-owners')

    # ── Portfolio, Subaccounts, Ledger, Allocation & Positions (/portfolio/*, /portfolio2/*) ──

    def get_portfolio_accounts(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """List portfolio accounts via GET /portfolio/accounts."""
        return self._get('/portfolio/accounts')

    def get_portfolio_subaccounts(
        self, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """List up to 100 portfolio subaccounts via GET /portfolio/subaccounts."""
        return self._get('/portfolio/subaccounts')

    def get_portfolio_subaccounts_page(
        self, page: int = 0, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """List paginated portfolio subaccounts (>100 subaccounts) via GET /portfolio/subaccounts2."""
        parsed_page = from_dict_get_int({'v': page}, 'v')
        if parsed_page is None or parsed_page < 0:
            raise ValueError(f'Invalid page: {page!r}')
        return self._get('/portfolio/subaccounts2', params={'page': str(parsed_page)})

    def get_portfolio_account_meta(
        self, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch specific portfolio account metadata via GET /portfolio/{accountId}/meta."""
        acct = self._get_account_id(extra_data)
        return self._get(f'/portfolio/{acct}/meta')

    def get_portfolio_summary(
        self,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Fetch full 45-135 key portfolio summary via GET /portfolio/{accountId}/summary."""
        acct = self._get_account_id(extra_data)
        resp = self._get(f'/portfolio/{acct}/summary')
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_account import IbAccountData

        return IbAccountData(resp).init_data()

    def get_portfolio_ledger(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Fetch per-currency cash ledger balances via GET /portfolio/{accountId}/ledger."""
        acct = self._get_account_id(extra_data)
        return self._get(f'/portfolio/{acct}/ledger')

    def get_portfolio_allocation(
        self, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch asset-class/sector/group allocation for one account via GET /portfolio/{accountId}/allocation."""
        acct = self._get_account_id(extra_data)
        return self._get(f'/portfolio/{acct}/allocation')

    def get_portfolio_allocation_all(
        self,
        account_ids: Sequence[str] | str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch consolidated portfolio allocation across accounts via POST /portfolio/allocation."""
        accts = self._resolve_account_list(account_ids, extra_data)
        return self._post('/portfolio/allocation', json_data={'acctIds': accts})

    def get_positions_v2(
        self,
        model: str | None = None,
        sort: str | None = None,
        direction: str | None = None,
        extra_data: Any = None,
        *,
        as_container: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Fetch uncached near-real-time positions via GET /portfolio2/{accountId}/positions."""
        acct = self._get_account_id(extra_data)
        params: dict[str, Any] = {}
        if model not in (None, ''):
            params['model'] = str(model).strip()
        if sort not in (None, ''):
            params['sort'] = str(sort).strip()
        if direction not in (None, ''):
            params['direction'] = str(direction).strip()
        resp = self._get(f'/portfolio2/{acct}/positions', params=params or None)
        if not as_container:
            return resp
        from bt_api_ib_web.containers.ib.ib_position import IbPositionData

        rows = resp if isinstance(resp, list) else ([resp] if isinstance(resp, dict) else [])
        return [IbPositionData(item).init_data() for item in rows if isinstance(item, dict)]

    def get_position_by_conid(
        self, symbol: Any, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch position for a single contract in an account via GET /portfolio/{accountId}/position/{conid}."""
        acct = self._get_account_id(extra_data)
        conid = self._resolve_conid_param(symbol, extra_data)
        return self._get(f'/portfolio/{acct}/position/{conid}')

    def get_positions_by_conid_all_accounts(
        self, symbol: Any, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch positions for a contract across all accessible accounts via GET /portfolio/positions/{conid}."""
        conid = self._resolve_conid_param(symbol, extra_data)
        return self._get(f'/portfolio/positions/{conid}')

    def get_combo_positions(
        self, nocache: bool = False, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Fetch combination/spread positions via GET /portfolio/{accountId}/combo/positions."""
        acct = self._get_account_id(extra_data)
        params = {'nocache': 'true' if bool(nocache) else 'false'}
        return self._get(f'/portfolio/{acct}/combo/positions', params=params)

    def invalidate_positions_cache(
        self, extra_data: Any = None, **kwargs: Any
    ) -> Any:
        """Invalidate cached backend portfolio positions via POST /portfolio/{accountId}/positions/invalidate."""
        acct = self._get_account_id(extra_data)
        return self._post(f'/portfolio/{acct}/positions/invalidate')

    # ── PortfolioAnalyst (/pa/*) ──

    def get_pa_performance(
        self,
        account_ids: Sequence[str] | str | None = None,
        period: str = '1Y',
        freq: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch PortfolioAnalyst account performance via POST /pa/performance."""
        accts = self._resolve_account_list(account_ids, extra_data)
        payload: dict[str, Any] = {'acctIds': accts}
        if period not in (None, ''):
            payload['period'] = str(period).strip()
        if freq not in (None, ''):
            payload['freq'] = str(freq).strip()
        return self._post('/pa/performance', json_data=payload)

    def get_pa_allperiods(
        self,
        account_ids: Sequence[str] | str | None = None,
        param0: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch PortfolioAnalyst performance across all periods via POST /pa/allperiods."""
        accts = self._resolve_account_list(account_ids, extra_data)
        endpoint = (
            f'/pa/allperiods/{validate_url_segment("param0", param0)}'
            if param0 not in (None, '')
            else '/pa/allperiods'
        )
        return self._post(endpoint, json_data={'acctIds': accts})

    def get_pa_transactions(
        self,
        conids: Sequence[int | str] | int | str,
        account_ids: Sequence[str] | str | None = None,
        currency: str = 'USD',
        days: int = 90,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Fetch PortfolioAnalyst transaction history via POST /pa/transactions."""
        accts = self._resolve_account_list(account_ids, extra_data)
        raw_conids = (
            [conids] if isinstance(conids, (int, str)) else list(conids)
        )
        resolved_conids = [
            self._resolve_conid_param(item, extra_data) for item in raw_conids
        ]
        if not resolved_conids:
            raise ValueError('conids must contain at least one valid conid')
        parsed_days = from_dict_get_int({'v': days}, 'v')
        if parsed_days is None or parsed_days <= 0:
            raise ValueError('days must be a positive integer')
        ccy = validate_url_segment('currency', currency).upper()
        payload = {
            'acctIds': accts,
            'conids': resolved_conids,
            'currency': ccy,
            'days': parsed_days,
        }
        return self._post('/pa/transactions', json_data=payload)

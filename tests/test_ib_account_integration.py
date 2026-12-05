"""Tests for IB account module."""

from __future__ import annotations

import pytest

from bt_api_base.containers.accounts.account import AccountData
from bt_api_base.containers.auto_init_mixin import FrozenContainerError
from bt_api_ib_web.containers.ib.ib_account import IbAccountData


class TestIbAccountData:
    """Tests for IbAccountData class."""

    def test_init(self):
        """Test initialization."""
        account = IbAccountData({"AccountID": "U123456"}, has_been_json_encoded=True)

        assert account.exchange_name == "IB"
        assert account.asset_type == "STK"
        assert account.account_id is None

    def test_init_data(self):
        """Test init_data method."""
        account_info = {
            "AccountID": "U123456",
            "NetLiquidation": "100000",
            "TotalCashValue": "50000",
            "BuyingPower": "100000",
            "GrossPositionValue": "50000",
            "MaintMarginReq": "10000",
            "AvailableFunds": "40000",
            "UnrealizedPnL": "1000",
            "RealizedPnL": "2000",
            "Currency": "USD",
        }
        account = IbAccountData(account_info, has_been_json_encoded=True)
        account.init_data()

        assert account.account_id == "U123456"
        assert account.net_liquidation == 100000.0
        assert account.total_cash_value == 50000.0
        assert account.buying_power == 100000.0
        assert account.currency == "USD"

    def test_get_exchange_name(self):
        """Test get_exchange_name method."""
        account = IbAccountData({}, has_been_json_encoded=True)

        assert account.get_exchange_name() == "IB"

    def test_get_asset_type(self):
        """Test get_asset_type method."""
        account = IbAccountData({}, asset_type="FUT", has_been_json_encoded=True)

        assert account.get_asset_type() == "FUT"

    def test_account_data_inheritance_and_auto_init_freeze(self):
        """Test real inheritance from bt_api_base AccountData + AutoInitMixin."""
        account = IbAccountData(
            {"AccountID": "U999999", "NetLiquidation": 25000},
            has_been_json_encoded=True,
        )
        assert isinstance(account, AccountData)
        assert account.get_event() == "AccountEvent"
        assert account.get_total_wallet_balance() == 25000.0
        assert account.get_account_id() == "U999999"

        account.freeze()
        assert account.is_frozen()
        with pytest.raises(FrozenContainerError):
            account.net_liquidation = 0.0

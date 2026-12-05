from __future__ import annotations

from pathlib import Path
import tomllib
from unittest.mock import MagicMock

from bt_api_base.balance_utils import simple_balance_handler
from bt_api_ib_web.exchange_data import (
    IbWebExchangeDataForex,
    IbWebExchangeDataFuture,
    IbWebExchangeDataOption,
    IbWebExchangeDataStock,
)
from bt_api_ib_web.plugin import register_plugin
from bt_api_ib_web.runtime.feed import (
    IbWebRequestDataForex,
    IbWebRequestDataFuture,
    IbWebRequestDataOption,
    IbWebRequestDataStock,
)


class _RecordingRegistry:
    registrations: list[tuple[str, str, object]] = []

    @classmethod
    def register_feed(cls, exchange: str, feed: object) -> None:
        cls.registrations.append(('feed', exchange, feed))

    @classmethod
    def register_exchange_data(cls, exchange: str, exchange_data: object) -> None:
        cls.registrations.append(('exchange_data', exchange, exchange_data))

    @classmethod
    def register_balance_handler(cls, exchange: str, handler: object) -> None:
        cls.registrations.append(('balance_handler', exchange, handler))


def test_plugin_registers_all_four_direct_asset_feeds() -> None:
    _RecordingRegistry.registrations = []

    info = register_plugin(_RecordingRegistry)

    assert info.supported_exchanges == (
        'IB_WEB___STK',
        'IB_WEB___FUT',
        'IB_WEB___OPT',
        'IB_WEB___CASH',
    )
    assert info.supported_asset_types == ('STK', 'FUT', 'OPT', 'CASH')
    assert _RecordingRegistry.registrations == [
        ('feed', 'IB_WEB___STK', IbWebRequestDataStock),
        ('exchange_data', 'IB_WEB___STK', IbWebExchangeDataStock),
        ('balance_handler', 'IB_WEB___STK', simple_balance_handler),
        ('feed', 'IB_WEB___FUT', IbWebRequestDataFuture),
        ('exchange_data', 'IB_WEB___FUT', IbWebExchangeDataFuture),
        ('balance_handler', 'IB_WEB___FUT', simple_balance_handler),
        ('feed', 'IB_WEB___OPT', IbWebRequestDataOption),
        ('exchange_data', 'IB_WEB___OPT', IbWebExchangeDataOption),
        ('balance_handler', 'IB_WEB___OPT', simple_balance_handler),
        ('feed', 'IB_WEB___CASH', IbWebRequestDataForex),
        ('exchange_data', 'IB_WEB___CASH', IbWebExchangeDataForex),
        ('balance_handler', 'IB_WEB___CASH', simple_balance_handler),
    ]


def test_pyproject_entry_points_match_registered_routes() -> None:
    pyproject_path = Path(__file__).resolve().parents[1] / 'pyproject.toml'
    data = tomllib.loads(pyproject_path.read_text(encoding='utf-8'))
    eps = data['project']['entry-points']
    expected_routes = {'IB_WEB___STK', 'IB_WEB___FUT', 'IB_WEB___OPT', 'IB_WEB___CASH'}
    for group in (
        'bt_api.order_identity_projections',
        'bt_api.order_request_projections',
        'bt_api.order_quantity_unit_validators',
        'bt_api.fee_projections',
        'bt_api.order_side_projections',
        'bt_api.normalization_policies',
        'bt_api.execution_configuration_policies',
    ):
        assert set(eps[group].keys()) == expected_routes


def test_forex_symbol_normalization_and_conid_resolution() -> None:
    fx_data = IbWebExchangeDataForex()
    assert fx_data.get_symbol('EUR/USD') == 'EUR.USD'
    assert fx_data.get_symbol('eur-jpy') == 'EUR.JPY'
    assert fx_data.get_symbol('GBP.USD') == 'GBP.USD'

    fx_feed = IbWebRequestDataForex(base_url='https://localhost:5000')
    mock_http = MagicMock()

    def fake_request(method: str, url: str, params: object = None, **kwargs: object) -> object:
        if url.endswith('/iserver/secdef/search'):
            return []
        if url.endswith('/iserver/currency/pairs'):
            return {
                'EUR': [
                    {'symbol': 'EUR.GBP', 'conid': 12087797},
                    {'symbol': 'EUR.USD', 'conid': 12087792},
                ]
            }
        return {}

    mock_http.request.side_effect = fake_request
    fx_feed._http = mock_http
    try:
        assert fx_feed.resolve_conid('EUR/USD', 'CASH') == 12087792
    finally:
        fx_feed.disconnect()

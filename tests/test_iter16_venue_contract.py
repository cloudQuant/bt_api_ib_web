"""Iteration 16 L1 contract suite for bt_api_ib_web (I16-P06)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from bt_api_base.contracts.errors import AmbiguousSymbolError
from bt_api_base.contracts.ports import MarketStreamPort
from bt_api_base.testing.contract_suite import BaseVenueContractSuite

from bt_api_ib_web.conid_catalog import resolve_unambiguous_conid
from bt_api_ib_web.containers.ib.ib_ticker import IbTickerData
from bt_api_ib_web.manifest import build_manifest
from bt_api_ib_web.runtime.stream import IbWebDataStream


class TestIbWebVenueContract(BaseVenueContractSuite):
    manifest_factory = staticmethod(build_manifest)
    expected_venue = 'IB_WEB'

    def test_golden_ticker_and_conid_guard_and_stream_port(self) -> None:
        sample = json.loads(
            (Path(__file__).resolve().parent / 'golden' / 'ib_ticker_sample.json').read_text(
                encoding='utf-8'
            )
        )
        ticker = IbTickerData(sample, symbol_name='AAPL', asset_type='STK', has_been_json_encoded=True)
        payload = self.assert_container_contract(ticker)
        assert payload['symbol'] == 'AAPL'

        candidates = [
            {'conid': 265598, 'exchange': 'NASDAQ', 'currency': 'USD'},
            {'conid': 38708077, 'exchange': 'MEXI', 'currency': 'MXN'},
        ]
        with pytest.raises(AmbiguousSymbolError):
            resolve_unambiguous_conid(candidates, symbol='AAPL')
        assert resolve_unambiguous_conid(candidates, symbol='AAPL', exchange='NASDAQ') == 265598

        stream = IbWebDataStream()
        assert isinstance(stream, MarketStreamPort)
        assert stream.subscribe(['265598']) == ('265598',)
        stream.push_data({'type': 'market_data', 'data': {'conid': 265598}})
        page = stream.poll_events(after_sequence=0)
        assert len(page.events) == 1

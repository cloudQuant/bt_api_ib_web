"""Regression tests for IBW-05 kline parameters, snapshot preflight, and conid resolution."""
from __future__ import annotations

from typing import Any

import pytest

from bt_api_ib_web.exchange_data import IbWebExchangeDataStock
from bt_api_ib_web.runtime.feed import IbWebRequestData


def _stub_feed(asset_type: str = 'STK') -> IbWebRequestData:
    feed = object.__new__(IbWebRequestData)
    feed.asset_type = asset_type
    feed._params = IbWebExchangeDataStock()
    feed._subscribed_conids = set()
    return feed


def test_get_kline_sends_ib_bar_width_and_derived_period() -> None:
    feed = _stub_feed()
    calls: list[tuple[str, Any]] = []
    feed._get = lambda path, params=None: calls.append((path, params)) or {'data': []}  # type: ignore[method-assign]

    feed.get_kline(265598, '1m', count=100)
    assert calls[-1] == (
        '/iserver/marketdata/history',
        {'conid': '265598', 'period': '1d', 'bar': '1min'},
    )

    feed.get_kline(265598, '1d', count=10, outside_rth=True, start_time='20261201-00:00:00')
    assert calls[-1] == (
        '/iserver/marketdata/history',
        {
            'conid': '265598',
            'period': '10d',
            'bar': '1d',
            'startTime': '20261201-00:00:00',
            'outsideRth': 'true',
        },
    )

    feed.get_kline(265598, '1M', count=6)
    assert calls[-1][1] == {'conid': '265598', 'period': '6m', 'bar': '1m'}

    feed.get_kline(265598, '5m', count=50, duration='2w')
    assert calls[-1][1] == {'conid': '265598', 'period': '2w', 'bar': '5min'}

    for bad_count in (0, -10, True):
        with pytest.raises(ValueError, match='count must be a positive integer'):
            feed.get_kline(265598, '1m', count=bad_count)  # type: ignore[arg-type]


def test_get_tick_skips_redundant_sleep_when_snapshot_fields_are_already_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    feed = _stub_feed()
    sleeps: list[float] = []
    monkeypatch.setattr('bt_api_ib_web.runtime.feed.time.sleep', sleeps.append)

    snapshots: list[Any] = [
        [{'conid': 265598}],
        [{'conid': 265598, '31': '150.25', '84': '150.20', '86': '150.30'}],
        [{'conid': 265598, '31': '150.50', '84': '150.45', '86': '150.55'}],
    ]
    get_calls = 0

    def fake_get(path: str, params: Any = None) -> Any:
        nonlocal get_calls
        get_calls += 1
        return snapshots.pop(0)

    feed._get = fake_get  # type: ignore[method-assign]

    first = feed.get_tick(265598)
    assert first['31'] == '150.25'
    assert get_calls == 2
    assert sleeps == [0.5]
    assert 265598 in feed._subscribed_conids

    second = feed.get_tick(265598)
    assert second['31'] == '150.50'
    assert get_calls == 3
    assert sleeps == [0.5]


def test_resolve_conid_is_case_insensitive_falls_back_and_rejects_bool_or_non_positive() -> None:
    feed = _stub_feed()
    feed.search_stocks = lambda symbol: {'AAPL': [{'contracts': [{'conid': 265598}]}]}  # type: ignore[method-assign]
    feed.search_contract = lambda symbol, sec_type='STK': []  # type: ignore[method-assign]

    assert feed.resolve_conid('aapl', 'STK') == 265598

    feed.search_stocks = lambda symbol: {}  # type: ignore[method-assign]
    feed.search_contract = lambda symbol, sec_type='STK': [{'conid': '756733'}]  # type: ignore[method-assign]
    assert feed.resolve_conid('spy', 'STK') == 756733

    for invalid_symbol in (True, False, 0, -5, '0', '-99'):
        with pytest.raises(ValueError):
            feed._resolve_conid_param(invalid_symbol)
    with pytest.raises(ValueError, match='Invalid conid'):
        feed._resolve_conid_param('AAPL', extra_data={'conid': 0})

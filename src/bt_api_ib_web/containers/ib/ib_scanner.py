"""Typed market scanner item container for IServer and HMDS scanner results."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from bt_api_base.containers.auto_init_mixin import AutoInitMixin

from bt_api_ib_web.containers.ib._base import (
    _first_int,
    _first_present,
    _first_text,
    _IbContainerMixin,
)


class IbScannerItemData(_IbContainerMixin, AutoInitMixin):
    """Market scanner row normalizing /iserver/scanner/run and /hmds/scanner/run items."""

    def __init__(
        self,
        scanner_item: Any,
        rank: int | None = None,
        has_been_json_encoded: bool = False,
    ) -> None:
        self.event = 'ScannerItemEvent'
        self.scanner_item = scanner_item
        self.rank = rank
        self.has_been_json_encoded = bool(has_been_json_encoded)
        self._init_ib_meta(symbol_name=None, asset_type='STK')
        self.conid: int | None = None
        self.conidex: str | None = None
        self.contract_symbol: str = ''
        self.sec_type: str = 'STK'
        self.exchange_id: str | None = None
        self.company_name: str | None = None
        self.contract_description: str | None = None
        self.column_name: str | None = None
        self.scan_value: Any = None
        self.server_id: str | None = None

    def get_event(self) -> str:
        return self.event

    def init_data(self) -> IbScannerItemData:
        """Idempotently parse a single IServer or HMDS scanner contract row."""
        if self._initialized:
            return self
        info = self.scanner_item if isinstance(self.scanner_item, Mapping) else {}
        self.conid = _first_int(info, 'con_id', 'conid', 'contractID', 'contract_id')
        self.conidex = _first_text(info, 'conidex') or None
        self.contract_symbol = _first_text(info, 'symbol', 'ticker', 'localSymbol')
        self.symbol_name = self.contract_symbol
        self.sec_type = (
            _first_text(info, 'sec_type', 'secType', 'instrument', 'assetClass') or 'STK'
        ).upper()
        self.asset_type = self.sec_type
        self.exchange_id = (
            _first_text(info, 'listing_exchange', 'exchange', 'primaryExchange') or None
        )
        self.company_name = (
            _first_text(info, 'company_name', 'companyName', 'description') or None
        )
        self.contract_description = (
            _first_text(info, 'contract_description_1', 'contractDesc', 'localSymbol')
            or None
        )
        self.column_name = _first_text(info, 'column_name', 'scanCode') or None
        self.scan_value = _first_present(info, 'scan_data', 'value', 'distance', 'benchmark')
        self.server_id = _first_text(info, 'server_id', 'serverId') or None
        if self.rank is None:
            self.rank = _first_int(info, 'rank', 'position')
        self._initialized = True
        return self

    @classmethod
    def from_scanner_response(cls, payload: Any) -> list[IbScannerItemData]:
        """Extract and initialize all scanner items from IServer or HMDS scanner response."""
        rows: list[Any] = []
        if isinstance(payload, list):
            rows = payload
        elif isinstance(payload, Mapping):
            if isinstance(payload.get('contracts'), list):
                rows = payload['contracts']
            elif isinstance(payload.get('Contracts'), Mapping):
                inner = payload['Contracts'].get('Contract')
                if isinstance(inner, list):
                    rows = inner
                elif isinstance(inner, Mapping):
                    rows = [inner]
            elif isinstance(payload.get('Contracts'), list):
                rows = payload['Contracts']
        return [
            cls(item, rank=idx).init_data()
            for idx, item in enumerate(rows)
            if isinstance(item, Mapping)
        ]

    def get_conid(self) -> int | None:
        return self.conid

    def get_company_name(self) -> str | None:
        return self.company_name

    def get_exchange_id(self) -> str | None:
        return self.exchange_id

    def get_all_data(self) -> dict[str, Any]:
        return {
            'exchange_name': self.exchange_name,
            'rank': self.rank,
            'conid': self.conid,
            'conidex': self.conidex,
            'symbol': self.contract_symbol,
            'sec_type': self.sec_type,
            'exchange_id': self.exchange_id,
            'company_name': self.company_name,
            'contract_description': self.contract_description,
            'column_name': self.column_name,
            'scan_value': self.scan_value,
            'server_id': self.server_id,
        }

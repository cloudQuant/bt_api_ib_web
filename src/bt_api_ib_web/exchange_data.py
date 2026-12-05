"""Exchange configuration and path resolution for Interactive Brokers Web API."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from string import Formatter
from typing import Any

from bt_api_base.config_loader import ExchangeConfig, load_exchange_config
from bt_api_base.containers.exchanges.exchange_data import ExchangeData
from bt_api_base.functions.utils import read_yaml_file
from bt_api_base.rate_limiter import (
    RateLimiter,
    RateLimitRule,
    RateLimitScope,
    RateLimitType,
)

__all__ = [
    'IbWebExchangeData',
    'IbWebExchangeDataForex',
    'IbWebExchangeDataFuture',
    'IbWebExchangeDataOption',
    'IbWebExchangeDataStock',
    '_get_ib_config',
    '_get_ib_raw_config',
    '_get_ib_yaml_path',
    'create_ib_rate_limiter',
    'validate_url_segment',
]


def _get_ib_yaml_path() -> str:
    return str(Path(__file__).resolve().parent / 'configs' / 'ib.yaml')


@lru_cache(maxsize=1)
def _get_ib_raw_config() -> dict[str, Any]:
    data = read_yaml_file('ib.yaml', data_root=Path(__file__).resolve().parent)
    return data if isinstance(data, dict) else {}


@lru_cache(maxsize=1)
def _get_ib_config() -> ExchangeConfig:
    return load_exchange_config(_get_ib_yaml_path())


def validate_url_segment(
    name: str, value: Any, *, error_prefix: str = 'Invalid'
) -> str:
    """Validate a single URL path segment against empty/control/traversal chars."""
    if value is None or isinstance(value, bool):
        raise ValueError(f'{error_prefix} {name}')
    text = str(value).strip()
    if (
        not text
        or '..' in text
        or any(
            ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in {'/', '\\', '?', '#'}
            for ch in text
        )
    ):
        raise ValueError(f'{error_prefix} {name}')
    return text


def _validate_path_param(name: str, value: Any) -> str:
    return validate_url_segment(
        name, value, error_prefix='Invalid REST path parameter'
    )


def create_ib_rate_limiter() -> RateLimiter:
    """Construct a bt_api_base RateLimiter from ib.yaml rate_limits configuration."""
    return RateLimiter(
        [
            RateLimitRule(
                name=str(rule.name),
                type=RateLimitType(str(getattr(rule.type, 'value', rule.type))),
                interval=int(rule.interval),
                limit=int(rule.limit),
                scope=RateLimitScope(str(getattr(rule.scope, 'value', rule.scope))),
                endpoint=rule.endpoint,
                weight=int(rule.weight),
            )
            for rule in _get_ib_config().rate_limits
        ]
    )


class IbWebExchangeData(ExchangeData):
    """Exchange configuration projection for IB Web asset types."""

    DEFAULT_ASSET_TYPE = 'stk'
    PROD_REST_URL = 'https://api.interactivebrokers.com'
    TEST_REST_URL = 'https://api.test.interactivebrokers.com'
    GATEWAY_REST_URL = 'https://localhost:5000'

    def __init__(self, asset_type: str | None = None) -> None:
        """Initialize configuration for the given IB asset type."""
        super().__init__()
        config = _get_ib_config()
        raw = _get_ib_raw_config()
        chosen = self.DEFAULT_ASSET_TYPE if asset_type is None else asset_type
        asset_key = str(chosen or 'stk').strip().lower()
        if asset_key not in config.asset_types:
            supported = ', '.join(sorted(config.asset_types))
            raise ValueError(
                f'Unsupported IB Web asset_type {chosen!r}; expected one of: {supported}'
            )
        asset_config = config.asset_types[asset_key]
        base_urls = config.base_urls

        self.exchange_name = str(asset_config.exchange_name or '')
        self.rest_url = str(
            asset_config.rest_url
            or (base_urls.rest.get('default', '') if base_urls else '')
        )
        self.wss_url = str(
            asset_config.wss_url
            or (base_urls.wss.get('default', '') if base_urls else '')
        )
        self.acct_wss_url = str(
            base_urls.acct_wss.get('default', self.wss_url)
            if base_urls
            else self.wss_url
        )
        self.symbol_format = asset_config.symbol_format
        self.rest_paths = dict(asset_config.rest_paths)
        self.wss_paths = dict(asset_config.wss_paths)
        self.kline_periods = dict(config.kline_periods or {})
        self.reverse_kline_periods = {
            value: key for key, value in self.kline_periods.items()
        }
        self.status_dict = dict(config.status_dict or {})
        self.sec_type_map = {
            str(k): str(v) for k, v in (raw.get('sec_type_map') or {}).items()
        }
        self.market_data_fields = {
            str(k): str(v) for k, v in (raw.get('market_data_fields') or {}).items()
        }
        self.default_snapshot_fields = [
            str(v) for v in (raw.get('default_snapshot_fields') or [])
        ]
        self.order_type_map = {
            str(k): str(v) for k, v in (raw.get('order_type_map') or {}).items()
        }
        self.tif_map = {str(k): str(v) for k, v in (raw.get('tif_map') or {}).items()}
        self.rate_limits_config = {
            str(rule.name): rule.limit / rule.interval for rule in config.rate_limits
        }

    def get_period(self, period: str) -> str:
        return self.kline_periods.get(period, period)

    def get_symbol(self, symbol: str) -> str:
        raw = str(symbol or '').strip()
        if self.symbol_format == '{base}.{quote}' and raw:
            for sep in ('/', '-', '_'):
                if sep in raw:
                    parts = [
                        part.strip().upper()
                        for part in raw.split(sep)
                        if part.strip()
                    ]
                    if len(parts) == 2:
                        return f'{parts[0]}.{parts[1]}'
            if '.' in raw:
                parts = [
                    part.strip().upper()
                    for part in raw.split('.')
                    if part.strip()
                ]
                if len(parts) == 2:
                    return f'{parts[0]}.{parts[1]}'
        return str(symbol)

    def get_snapshot_fields_str(self, fields: list[str] | None = None) -> str:
        source = self.default_snapshot_fields if fields is None else fields
        return ','.join(str(item).strip() for item in source if str(item).strip())

    def get_rest_path(self, key: str) -> str:
        path = self.rest_paths.get(key)
        if not path:
            self.raise_path_error(self.exchange_name or 'IB_WEB', key)
        return str(path)

    def get_rest_url(self, key: str, **params: Any) -> tuple[str, str]:
        template = self.get_rest_path(key)
        method, raw_path = template.split(' ', 1)
        safe_params: dict[str, str] = {}
        for _, field_name, _, _ in Formatter().parse(raw_path):
            if field_name is None:
                continue
            if field_name not in params:
                raise ValueError(f'Missing REST path parameter {field_name}')
            safe_params[field_name] = _validate_path_param(
                field_name, params[field_name]
            )
        base = str(self.rest_url or '').rstrip('/')
        return method, f'{base}{raw_path.format(**safe_params)}'

    def get_wss_path(self) -> str:
        return self.wss_url


class IbWebExchangeDataStock(IbWebExchangeData):
    """Stock exchange data configuration for IB Web."""

    DEFAULT_ASSET_TYPE = 'stk'


class IbWebExchangeDataFuture(IbWebExchangeData):
    """Futures exchange data configuration for IB Web."""

    DEFAULT_ASSET_TYPE = 'fut'


class IbWebExchangeDataOption(IbWebExchangeData):
    """Options exchange data configuration for IB Web."""

    DEFAULT_ASSET_TYPE = 'opt'


class IbWebExchangeDataForex(IbWebExchangeData):
    """Forex exchange data configuration for IB Web."""

    DEFAULT_ASSET_TYPE = 'cash'

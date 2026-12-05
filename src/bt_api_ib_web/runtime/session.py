"""Session configuration and Client Portal authentication helpers."""
from __future__ import annotations

import contextlib
import os
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
import urllib3
from dotenv import dotenv_values

from bt_api_ib_web.runtime.browser_cookies import get_ibkr_cookies, save_cookies_to_file


@contextlib.contextmanager
def _maybe_suppress_insecure_warning(verify_ssl: bool) -> Iterator[None]:
    if verify_ssl:
        yield
        return
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', urllib3.exceptions.InsecureRequestWarning)
        yield


def _normalize_http_base_url(base_url: str) -> str:
    value = str(base_url or '').strip().rstrip('/')
    if not value:
        value = 'https://localhost:5000'
    parsed = urlparse(value)
    if parsed.scheme.lower() not in {'http', 'https'} or not parsed.netloc:
        raise ValueError(f'Invalid IB Web base_url: {base_url!r}')
    return value


def project_root() -> Path:
    """Return repository root in editable checkouts or current working directory."""
    candidate = Path(__file__).resolve().parents[3]
    if (candidate / 'pyproject.toml').is_file():
        return candidate
    return Path.cwd()


def resolve_local_path(
    path_value: str | Path, base_dir: str | Path | None = None
) -> Path:
    """Resolve a path against base_dir (or project_root when relative)."""
    raw_path = Path(path_value).expanduser()
    if raw_path.is_absolute():
        return raw_path
    base_path = Path(base_dir).expanduser() if base_dir else project_root()
    return (base_path / raw_path).resolve()


def to_relative_path(path_value: str | Path, base_dir: str | Path | None = None) -> str:
    """Convert path_value into a POSIX path relative to base_dir."""
    target = resolve_local_path(path_value, base_dir=base_dir)
    root = (
        Path(base_dir).expanduser().resolve() if base_dir else project_root().resolve()
    )
    try:
        return target.relative_to(root).as_posix()
    except ValueError:
        return os.path.relpath(target, root).replace('\\', '/')


def normalize_cookie_source(
    cookie_source: str | None, base_dir: str | Path | None = None
) -> str:
    """Normalize a cookie source specifier into canonical form."""
    value = str(cookie_source or '').strip()
    if not value or value in {'browser', 'env'} or (';' in value and '=' in value):
        return value
    path_value = value[5:] if value.startswith('file:') else value
    return f'file:{resolve_local_path(path_value, base_dir=base_dir)}'


def default_cookie_output(base_dir: str | Path | None = None) -> Path:
    """Return default local cookie output file path."""
    return resolve_local_path(Path('configs') / 'ibkr_cookies.json', base_dir=base_dir)


def load_ib_web_settings(
    overrides: dict[str, Any] | None = None,
    base_dir: str | Path | None = None,
    env_file: str | Path | None = None,
) -> dict[str, Any]:
    """Load IB Web runtime settings with overrides > os.environ > .env precedence."""
    env_path = (
        resolve_local_path(env_file, base_dir=base_dir)
        if env_file
        else project_root() / '.env'
    )
    env_values = dotenv_values(env_path) if env_path.is_file() else {}
    data = dict(overrides or {})

    def pick(name: str, default: Any = '') -> Any:
        value = data.get(name)
        if value not in (None, ''):
            return value
        env_value = os.environ.get(name)
        if env_value not in (None, ''):
            return env_value
        file_value = env_values.get(name)
        if file_value not in (None, ''):
            return file_value
        return default

    def pick_bool(name: str, default: bool = False) -> bool:
        value = pick(name, default)
        if isinstance(value, bool):
            return value
        lowered = str(value).strip().lower()
        if lowered in {'1', 'true', 'yes', 'on'}:
            return True
        if lowered in {'0', 'false', 'no', 'off'}:
            return False
        return default

    def pick_positive_int(name: str, default: int) -> int:
        raw = pick(name, default)
        if isinstance(raw, bool):
            return default
        try:
            parsed = int(raw)
        except (TypeError, ValueError):
            return default
        return parsed if parsed > 0 else default

    resolved_base_dir = Path(base_dir).expanduser() if base_dir else project_root()
    cookie_output_value = str(
        pick('cookie_output', pick('IB_WEB_COOKIE_OUTPUT', '')) or ''
    ).strip()
    cookie_source_value = str(
        pick('cookie_source', pick('IB_WEB_COOKIE_SOURCE', '')) or ''
    ).strip()
    cookie_output_path = (
        resolve_local_path(cookie_output_value, base_dir=resolved_base_dir)
        if cookie_output_value
        else default_cookie_output(base_dir=resolved_base_dir)
    )
    base_url = _normalize_http_base_url(
        str(pick('base_url', pick('IB_WEB_BASE_URL', 'https://localhost:5000')))
    )
    return {
        'base_url': base_url,
        'account_id': str(pick('account_id', pick('IB_WEB_ACCOUNT_ID', ''))).strip(),
        'verify_ssl': pick_bool('verify_ssl', pick_bool('IB_WEB_VERIFY_SSL', True)),
        'timeout': pick_positive_int('timeout', pick_positive_int('IB_WEB_TIMEOUT', 10)),
        'cookie_source': normalize_cookie_source(
            cookie_source_value, base_dir=resolved_base_dir
        ),
        'cookie_browser': str(
            pick('cookie_browser', pick('IB_WEB_COOKIE_BROWSER', 'chrome'))
        ).strip()
        or 'chrome',
        'cookie_path': str(
            pick('cookie_path', pick('IB_WEB_COOKIE_PATH', '/sso'))
        ).strip()
        or '/sso',
        'username': str(pick('username', pick('IB_WEB_USERNAME', ''))).strip(),
        'password': str(pick('password', pick('IB_WEB_PASSWORD', ''))).strip(),
        'login_mode': str(pick('login_mode', pick('IB_WEB_LOGIN_MODE', 'paper')))
        .strip()
        .lower()
        or 'paper',
        'login_browser': str(
            pick('login_browser', pick('IB_WEB_LOGIN_BROWSER', 'chrome'))
        ).strip()
        or 'chrome',
        'login_headless': pick_bool(
            'login_headless', pick_bool('IB_WEB_LOGIN_HEADLESS', False)
        ),
        'login_timeout': pick_positive_int(
            'login_timeout', pick_positive_int('IB_WEB_LOGIN_TIMEOUT', 180)
        ),
        'cookie_output': str(cookie_output_path),
        'cookie_output_relative': to_relative_path(
            cookie_output_path, base_dir=resolved_base_dir
        ),
        'cookie_base_dir': str(resolved_base_dir),
        'env_file': str(env_path),
    }


def api_base_url(base_url: str) -> str:
    """Ensure base_url ends with /v1/api without duplicate slashes."""
    value = _normalize_http_base_url(base_url)
    if value.endswith('/v1/api'):
        return value
    return value + '/v1/api'


def auth_status(
    base_url: str, cookies: dict[str, str], verify_ssl: bool = True, timeout: int = 10
) -> requests.Response:
    """Query Client Portal /iserver/auth/status without following redirects."""
    with _maybe_suppress_insecure_warning(verify_ssl):
        return requests.post(
            f'{api_base_url(base_url)}/iserver/auth/status',
            cookies=cookies,
            verify=verify_ssl,
            timeout=timeout,
            allow_redirects=False,
        )


def auth_response_is_authenticated(response: requests.Response) -> bool:
    """Return True when an auth_status response indicates an active session."""
    if response.status_code != 200:
        return False
    try:
        payload = response.json()
    except ValueError:
        return False
    if not isinstance(payload, dict):
        return False
    return bool(payload.get('authenticated', False) or payload.get('connected', False))


def fetch_accounts(
    base_url: str, cookies: dict[str, str], verify_ssl: bool = True, timeout: int = 10
) -> list[dict[str, Any]]:
    """Fetch /portfolio/accounts safely without following redirects."""
    with _maybe_suppress_insecure_warning(verify_ssl):
        response = requests.get(
            f'{api_base_url(base_url)}/portfolio/accounts',
            cookies=cookies,
            verify=verify_ssl,
            timeout=timeout,
            allow_redirects=False,
        )
    try:
        if response.status_code != 200:
            return []
        try:
            payload = response.json()
        except ValueError:
            return []
        if not isinstance(payload, list):
            return []
        return [item for item in payload if isinstance(item, dict)]
    finally:
        response.close()


def pick_account_id(accounts: list[dict[str, Any]], login_mode: str) -> str:
    """Select paper (DU*) or first available account identifier."""
    if login_mode == 'paper':
        for account in accounts:
            if not isinstance(account, dict):
                continue
            for key in ('accountId', 'id', 'accountIdKey'):
                value = str(account.get(key) or '').strip()
                if value.upper().startswith('DU'):
                    return value
    for account in accounts:
        if not isinstance(account, dict):
            continue
        for key in ('accountId', 'id', 'accountIdKey'):
            value = str(account.get(key) or '').strip()
            if value:
                return value
    return ''


def current_cookie_payload(settings: dict[str, Any]) -> dict[str, str]:
    """Load current cookies configured by settings."""
    source = str(settings.get('cookie_source') or '')
    if not source:
        return {}
    return get_ibkr_cookies(
        base_url=str(settings.get('base_url') or 'https://localhost:5000'),
        cookie_source=source,
        browser=str(settings.get('cookie_browser') or 'chrome'),
        cookie_path=str(settings.get('cookie_path') or '/sso'),
    )


def cookies_are_authenticated(
    settings: dict[str, Any], cookies: dict[str, str]
) -> bool:
    """Verify whether cookies represent an authenticated IB Web session."""
    if not cookies:
        return False
    try:
        response = auth_status(
            str(settings.get('base_url') or 'https://localhost:5000'),
            cookies,
            verify_ssl=bool(settings.get('verify_ssl', True)),
            timeout=int(settings.get('timeout', 10)),
        )
    except requests.RequestException:
        return False
    try:
        return auth_response_is_authenticated(response)
    finally:
        response.close()


def ensure_authenticated_session(
    overrides: dict[str, Any] | None = None,
    base_dir: str | Path | None = None,
    env_file: str | Path | None = None,
) -> dict[str, Any]:
    """Validate an authenticated cookie session and persist cookies securely."""
    settings = load_ib_web_settings(
        overrides=overrides, base_dir=base_dir, env_file=env_file
    )
    cookies = current_cookie_payload(settings)
    if not cookies or not cookies_are_authenticated(settings, cookies):
        raise RuntimeError(
            'IB Web session is not authenticated. Provide valid IB_WEB_COOKIE_SOURCE/IB_WEB_COOKIES.'
        )
    account_id = str(settings.get('account_id') or '')
    if not account_id:
        accounts = fetch_accounts(
            str(settings.get('base_url') or 'https://localhost:5000'),
            cookies,
            verify_ssl=bool(settings.get('verify_ssl', True)),
            timeout=int(settings.get('timeout', 10)),
        )
        account_id = pick_account_id(
            accounts, str(settings.get('login_mode') or 'paper')
        )
    cookie_output = str(
        settings.get('cookie_output')
        or default_cookie_output(base_dir=settings.get('cookie_base_dir'))
    )
    save_cookies_to_file(cookies, cookie_output)
    return {
        'cookies': cookies,
        'cookie_output': cookie_output,
        'cookie_output_relative': str(settings.get('cookie_output_relative') or ''),
        'cookie_source': normalize_cookie_source(
            f'file:{cookie_output}', base_dir=settings.get('cookie_base_dir')
        ),
        'account_id': account_id,
        'status_code': 200,
        'used_login': False,
    }

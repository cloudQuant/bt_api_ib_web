"""Cookie loading and secure persistence helpers for IB Web sessions."""
from __future__ import annotations

import contextlib
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from bt_api_base.feeds.transport_safety import sanitize_text
from bt_api_base.logging_factory import get_logger

_HTTPONLY_PREFIX = '#HttpOnly_'


def _is_valid_cookie_name(name: str) -> bool:
    return bool(name) and not any(
        ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in {';', '='} for ch in name
    )


def _is_valid_cookie_value(value: str) -> bool:
    return not any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch == ';' for ch in value)


def _normalize_cookie_entry(raw_key: object, raw_value: object) -> tuple[str, str] | None:
    if raw_key is None:
        return None
    key = str(raw_key).strip()
    value = '' if raw_value is None else str(raw_value).strip()
    if not _is_valid_cookie_name(key) or not _is_valid_cookie_value(value):
        return None
    return key, value


def _extract_domain_hostname(domain: str) -> str:
    raw = str(domain or '').strip()
    if not raw:
        return ''
    candidate = raw if '://' in raw else f'//{raw}'
    return (urlparse(candidate).hostname or '').strip()


def extract_cookie_string(cookie_str: str) -> dict[str, str]:
    """Parse a semicolon-delimited Cookie header string into validated pairs."""
    cookies: dict[str, str] = {}
    if not cookie_str:
        return cookies
    for part in cookie_str.split(';'):
        item = part.strip()
        if '=' in item:
            key, value = item.split('=', 1)
            normalized = _normalize_cookie_entry(key, value)
            if normalized is not None:
                cookies[normalized[0]] = normalized[1]
    return cookies


def get_cookies_from_browser(
    domain: str = 'localhost:5000', browser: str = 'chrome', path: str | None = None
) -> dict[str, str]:
    """Load matching cookies from a local browser cookie store."""
    try:
        import browser_cookie3
    except ImportError:
        raise ImportError(
            'browser-cookie3 is required. Install: pip install browser-cookie3'
        ) from None

    logger = get_logger('ib_web_browser_cookies')
    domain_name = _extract_domain_hostname(domain)
    cookie_jar = None
    loaders = {
        'chrome': browser_cookie3.chrome,
        'firefox': browser_cookie3.firefox,
        'safari': browser_cookie3.safari,
        'edge': browser_cookie3.edge,
    }
    browser_key = str(browser or 'chrome').strip().lower()
    if browser_key in loaders:
        cookie_jar = loaders[browser_key](domain_name=domain_name)
    else:
        for loader in (browser_cookie3.chrome, browser_cookie3.firefox):
            try:
                cookie_jar = loader(domain_name=domain_name)
                if cookie_jar:
                    break
            except Exception as exc:
                logger.debug(
                    'Browser cookie extraction failed for %s: %s',
                    loader.__name__,
                    sanitize_text(exc),
                )
    if not cookie_jar:
        return {}
    cookies: dict[str, str] = {}
    for cookie in cookie_jar:
        cookie_path = str(getattr(cookie, 'path', '') or '')
        if path and path not in cookie_path:
            continue
        normalized = _normalize_cookie_entry(
            getattr(cookie, 'name', None), getattr(cookie, 'value', None)
        )
        if normalized is not None:
            cookies[normalized[0]] = normalized[1]
    return cookies


def get_cookies_from_file(file_path: str) -> dict[str, str]:
    """Load cookies from a JSON object or list-of-objects cookie file."""
    path = Path(file_path).expanduser()
    if not path.exists():
        return {}
    try:
        with path.open(encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    cookies: dict[str, str] = {}
    if isinstance(data, dict):
        for key, value in data.items():
            normalized = _normalize_cookie_entry(key, value)
            if normalized is not None:
                cookies[normalized[0]] = normalized[1]
        return cookies
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            raw_name = item.get('name') if 'name' in item else item.get('key')
            normalized = _normalize_cookie_entry(raw_name, item.get('value'))
            if normalized is not None:
                cookies[normalized[0]] = normalized[1]
        return cookies
    return {}


def get_cookies_from_netscape(file_path: str) -> dict[str, str]:
    """Load cookies from a Netscape cookies.txt file including #HttpOnly_ rows."""
    path = Path(file_path).expanduser()
    if not path.exists():
        return {}
    cookies: dict[str, str] = {}
    try:
        with path.open(encoding='utf-8') as handle:
            for line in handle:
                raw_line = line.rstrip('\r\n')
                if not raw_line.strip():
                    continue
                if raw_line.startswith(_HTTPONLY_PREFIX):
                    raw_line = raw_line[len(_HTTPONLY_PREFIX) :]
                elif raw_line.lstrip().startswith('#'):
                    continue
                parts = raw_line.split('\t')
                if len(parts) >= 7:
                    normalized = _normalize_cookie_entry(parts[5], parts[6])
                    if normalized is not None:
                        cookies[normalized[0]] = normalized[1]
    except (OSError, UnicodeDecodeError):
        return {}
    return cookies


def get_ibkr_cookies(
    base_url: str = 'https://localhost:5000',
    cookie_source: str | None = None,
    browser: str = 'chrome',
    cookie_path: str = '/sso',
) -> dict[str, str]:
    """Resolve IBKR session cookies from browser, env, file, or inline string."""
    if cookie_source is None or cookie_source == 'browser':
        parsed = urlparse(str(base_url or ''))
        domain = parsed.netloc or str(base_url or '')
        return get_cookies_from_browser(
            domain=domain,
            browser=browser,
            path=cookie_path,
        )
    if cookie_source == 'env':
        return extract_cookie_string(os.environ.get('IB_WEB_COOKIES', ''))
    if cookie_source.startswith('file:'):
        file_path = cookie_source[5:]
        if file_path.endswith('.txt'):
            return get_cookies_from_netscape(file_path)
        return get_cookies_from_file(file_path)
    return extract_cookie_string(cookie_source)


def save_cookies_to_file(cookies: dict[str, str], file_path: str) -> None:
    """Persist validated cookies atomically with owner-only (0o600) permissions."""
    validated: dict[str, str] = {}
    for key, value in cookies.items():
        if not isinstance(key, str) or not _is_valid_cookie_name(key):
            raise ValueError('Invalid cookie name')
        if not isinstance(value, str) or not _is_valid_cookie_value(value):
            raise ValueError('Invalid cookie value')
        validated[key] = value

    path = Path(file_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix='.ibkr_cookies_',
        suffix='.tmp',
        dir=str(path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(validated, handle, indent=2)
        with contextlib.suppress(OSError):
            os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
        with contextlib.suppress(OSError):
            os.chmod(path, 0o600)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise

"""Regression tests for IBW-01 cookie file permissions and format parsing."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from bt_api_ib_web.runtime.browser_cookies import (
    _extract_domain_hostname,
    extract_cookie_string,
    get_cookies_from_file,
    get_cookies_from_netscape,
    save_cookies_to_file,
)


def test_tracked_cookie_artifact_is_not_present() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    tracked_file = repo_root / 'src' / 'bt_api_ib_web' / 'configs' / 'ibkr_cookies.json'
    assert not tracked_file.exists()


@pytest.mark.skipif(os.name == 'nt', reason='POSIX file mode check')
def test_save_cookies_to_file_uses_owner_only_permissions(tmp_path: Path) -> None:
    target = tmp_path / 'nested' / 'state.json'
    save_cookies_to_file({'DEMO_KEY': 'demo_val'}, str(target))

    assert target.exists()
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert json.loads(target.read_text(encoding='utf-8')) == {'DEMO_KEY': 'demo_val'}


def test_save_cookies_to_file_rejects_invalid_entries(tmp_path: Path) -> None:
    target = tmp_path / 'state.json'
    with pytest.raises(ValueError, match='Invalid cookie name'):
        save_cookies_to_file({'': 'v'}, str(target))
    with pytest.raises(ValueError, match='Invalid cookie value'):
        save_cookies_to_file({'K': 'a;b'}, str(target))
    assert not target.exists()


def test_netscape_parser_handles_httponly_and_empty_values(tmp_path: Path) -> None:
    cookie_txt = tmp_path / 'netscape.txt'
    cookie_txt.write_text(
        '\n'.join(
            [
                '# Comment header',
                '#HttpOnly_localhost\tFALSE\t/sso\tTRUE\t0\tFIRST_KEY\tval_one',
                'localhost\tFALSE\t/\tTRUE\t0\tEMPTY_KEY\t',
                'localhost\tFALSE\t/\tTRUE\t0\tSECOND_KEY\tval_two',
            ]
        )
        + '\n',
        encoding='utf-8',
    )

    assert get_cookies_from_netscape(str(cookie_txt)) == {
        'FIRST_KEY': 'val_one',
        'EMPTY_KEY': '',
        'SECOND_KEY': 'val_two',
    }


def test_json_file_and_header_parsers_skip_missing_keys_and_nulls(
    tmp_path: Path,
) -> None:
    dict_path = tmp_path / 'dict.json'
    dict_path.write_text(
        json.dumps({'A': '1', 'B': None, '': 'skip'}),
        encoding='utf-8',
    )
    assert get_cookies_from_file(str(dict_path)) == {'A': '1', 'B': ''}

    list_path = tmp_path / 'list.json'
    list_path.write_text(
        json.dumps(
            [
                {'name': 'N1', 'value': 'v1'},
                {'key': 'K1', 'value': None},
                {'value': 'missing_name'},
            ]
        ),
        encoding='utf-8',
    )
    assert get_cookies_from_file(str(list_path)) == {'N1': 'v1', 'K1': ''}

    assert extract_cookie_string('X=1; Y = two ; =skip; Z=') == {
        'X': '1',
        'Y': 'two',
        'Z': '',
    }
    assert _extract_domain_hostname('https://localhost:5000') == 'localhost'
    assert _extract_domain_hostname('[::1]:5000') == '::1'
    assert _extract_domain_hostname('127.0.0.1:5000') == '127.0.0.1'

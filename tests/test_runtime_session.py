"""Regression tests for IBW-02 session TLS defaults, transport safety, and paths."""
from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any

import pytest
import urllib3

import bt_api_ib_web.runtime.session as session_mod


class _DummyResponse:
    def __init__(
        self,
        status_code: int = 200,
        payload: Any = None,
        raise_json: bool = False,
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self._raise_json = raise_json
        self.closed = False

    def json(self) -> Any:
        if self._raise_json:
            raise ValueError('not valid json')
        return self._payload

    def close(self) -> None:
        self.closed = True


def test_load_ib_web_settings_defaults_verify_ssl_true_and_allows_opt_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv('IB_WEB_VERIFY_SSL', raising=False)
    monkeypatch.delenv('IB_WEB_BASE_URL', raising=False)
    monkeypatch.delenv('IB_WEB_TIMEOUT', raising=False)

    settings = session_mod.load_ib_web_settings(
        base_dir=tmp_path,
        env_file=tmp_path / 'missing.env',
    )
    assert settings['verify_ssl'] is True
    assert settings['base_url'] == 'https://localhost:5000'
    assert settings['timeout'] == 10

    monkeypatch.setenv('IB_WEB_VERIFY_SSL', 'false')
    monkeypatch.setenv('IB_WEB_TIMEOUT', '-5')
    opted_out = session_mod.load_ib_web_settings(
        base_dir=tmp_path,
        env_file=tmp_path / 'missing.env',
    )
    assert opted_out['verify_ssl'] is False
    assert opted_out['timeout'] == 10


def test_load_ib_web_settings_rejects_non_http_scheme(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match='Invalid IB Web base_url'):
        session_mod.load_ib_web_settings(
            overrides={'base_url': 'ftp://localhost:5000'},
            base_dir=tmp_path,
            env_file=tmp_path / 'missing.env',
        )


def test_project_root_falls_back_to_cwd_when_not_in_source_checkout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_installed = (
        tmp_path
        / 'prefix'
        / 'lib'
        / 'python3.12'
        / 'site-packages'
        / 'bt_api_ib_web'
        / 'runtime'
        / 'session.py'
    )
    fake_installed.parent.mkdir(parents=True, exist_ok=True)
    fake_installed.write_text('# stub\n', encoding='utf-8')
    work_dir = tmp_path / 'workdir'
    work_dir.mkdir()

    monkeypatch.setattr(session_mod, '__file__', str(fake_installed))
    monkeypatch.chdir(work_dir)

    assert session_mod.project_root() == work_dir.resolve()


def test_session_module_does_not_globally_disable_insecure_request_warnings() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('default')
        warnings.warn(
            'test insecure warning',
            urllib3.exceptions.InsecureRequestWarning,
            stacklevel=1,
        )
    assert len(caught) == 1


def test_auth_and_fetch_accounts_disable_redirects_close_responses_and_handle_non_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str, dict[str, Any]]] = []
    auth_resp = _DummyResponse(200, {'authenticated': True})
    non_json_resp = _DummyResponse(200, raise_json=True)
    accounts_resp = _DummyResponse(
        200,
        ['skip-non-dict', {'accountId': 'U111111'}, {'accountId': 'DU999999'}],
    )

    def fake_post(url: str, **kwargs: Any) -> _DummyResponse:
        calls.append(('POST', url, kwargs))
        return auth_resp

    get_queue = [non_json_resp, accounts_resp]

    def fake_get(url: str, **kwargs: Any) -> _DummyResponse:
        calls.append(('GET', url, kwargs))
        return get_queue.pop(0)

    monkeypatch.setattr(session_mod.requests, 'post', fake_post)
    monkeypatch.setattr(session_mod.requests, 'get', fake_get)

    ok = session_mod.cookies_are_authenticated(
        {'base_url': 'https://localhost:5000/', 'verify_ssl': True, 'timeout': 8},
        {'DEMO': '1'},
    )
    assert ok is True
    assert auth_resp.closed is True

    empty_accounts = session_mod.fetch_accounts(
        'https://localhost:5000/', {'DEMO': '1'}
    )
    assert empty_accounts == []
    assert non_json_resp.closed is True

    valid_accounts = session_mod.fetch_accounts(
        'https://localhost:5000/v1/api/', {'DEMO': '1'}
    )
    assert session_mod.pick_account_id(valid_accounts, 'paper') == 'DU999999'
    assert accounts_resp.closed is True

    assert calls[0][1] == 'https://localhost:5000/v1/api/iserver/auth/status'
    assert calls[0][2]['allow_redirects'] is False
    assert calls[0][2]['verify'] is True
    assert calls[1][2]['allow_redirects'] is False
    assert calls[2][1] == 'https://localhost:5000/v1/api/portfolio/accounts'

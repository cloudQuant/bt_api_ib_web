"""Session, SSO, keepalive, and OAuth 1.0a/2.0 endpoints for IBKR Web API."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


class SessionMixin:
    """Official IBKR Web API Session & OAuth endpoints."""

    _authenticated: bool
    _get: Callable[..., Any]
    _post: Callable[..., Any]
    _request: Callable[..., Any]

    def tickle(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Ping /tickle to keep the Web API session alive and fetch session metadata."""
        return self._post('/tickle')

    def get_server_time(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Query server/session status and timestamps via /tickle."""
        return self.tickle(extra_data=extra_data, **kwargs)

    def init_brokerage_session(
        self,
        publish: bool = True,
        compete: bool = True,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Initialize an IServer brokerage trading session via /iserver/auth/ssodh/init."""
        payload = {'publish': bool(publish), 'compete': bool(compete)}
        return self._post('/iserver/auth/ssodh/init', json_data=payload)

    def sso_validate(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Validate the current SSO session via /sso/validate."""
        return self._get('/sso/validate')

    def logout(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Log out of the current Web API session via /logout."""
        self._authenticated = False
        return self._post('/logout')

    def get_oauth2_token(
        self,
        grant_type: str = 'client_credentials',
        client_assertion: str | None = None,
        client_assertion_type: str = (
            'urn:ietf:params:oauth:client-assertion-type:jwt-bearer'
        ),
        scope: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Request an OAuth 2.0 access token via POST /oauth2/api/v1/token."""
        form_data: dict[str, Any] = {'grant_type': str(grant_type).strip()}
        if client_assertion not in (None, ''):
            form_data['client_assertion'] = str(client_assertion)
            form_data['client_assertion_type'] = str(client_assertion_type)
        if scope not in (None, ''):
            form_data['scope'] = str(scope)
        return self._request(
            'POST',
            '/oauth2/api/v1/token',
            data=form_data,
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
        )

    def oauth_request_token(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Begin OAuth 1.0a flow via POST /oauth/request_token."""
        return self._post('/oauth/request_token', json_data=kwargs.get('json_data'))

    def oauth_access_token(self, extra_data: Any = None, **kwargs: Any) -> Any:
        """Exchange OAuth 1.0a token via POST /oauth/access_token."""
        return self._post('/oauth/access_token', json_data=kwargs.get('json_data'))

    def oauth_live_session_token(
        self,
        diffie_hellman_challenge: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Generate an OAuth 1.0a Live Session Token via POST /oauth/live_session_token."""
        payload: dict[str, Any] | None = None
        if diffie_hellman_challenge not in (None, ''):
            payload = {'diffie_hellman_challenge': str(diffie_hellman_challenge)}
        return self._post('/oauth/live_session_token', json_data=payload)

    def create_sso_session(
        self,
        credential: str,
        ip: str | None = None,
        extra_data: Any = None,
        **kwargs: Any,
    ) -> Any:
        """Create an end-user SSO session via POST /gw/api/v1/sso-sessions."""
        cred = str(credential or '').strip()
        if not cred:
            raise ValueError('credential is required')
        payload: dict[str, Any] = {'credential': cred}
        if ip not in (None, ''):
            payload['ip'] = str(ip).strip()
        return self._post('/gw/api/v1/sso-sessions', json_data=payload)

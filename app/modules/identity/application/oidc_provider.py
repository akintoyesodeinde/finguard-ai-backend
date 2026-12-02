"""Backend-mediated OAuth 2.0 / OIDC Authorization Code Flow with PKCE (Keycloak & Cognito)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import get_settings
from app.core.exceptions import UnauthorizedError
from app.core.security import generate_opaque_token, generate_pkce_pair, verify_oidc_jwt


@dataclass(frozen=True)
class OIDCAuthorizationRequest:
    authorization_url: str
    state: str
    nonce: str
    code_verifier: str


class OIDCProviderClient:
    """Standards-based OIDC client supporting Keycloak (local) and Amazon Cognito (AWS sandbox)."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def _public_endpoints(self) -> dict[str, str]:
        issuer = self.settings.OIDC_ISSUER_URL.rstrip("/")
        if self.settings.OIDC_PROVIDER == "cognito":
            return {
                "authorization_endpoint": f"{issuer}/oauth2/authorize",
                "end_session_endpoint": f"{issuer}/logout",
            }
        return {
            "authorization_endpoint": f"{issuer}/protocol/openid-connect/auth",
            "end_session_endpoint": f"{issuer}/protocol/openid-connect/logout",
        }

    def _internal_endpoints(self) -> dict[str, str]:
        issuer = (self.settings.OIDC_INTERNAL_ISSUER_URL or self.settings.OIDC_ISSUER_URL).rstrip(
            "/"
        )
        if self.settings.OIDC_PROVIDER == "cognito":
            return {
                "token_endpoint": f"{issuer}/oauth2/token",
                "jwks_uri": f"{issuer}/.well-known/jwks.json",
                "userinfo_endpoint": f"{issuer}/oauth2/userInfo",
            }
        return {
            "token_endpoint": f"{issuer}/protocol/openid-connect/token",
            "jwks_uri": f"{issuer}/protocol/openid-connect/certs",
            "userinfo_endpoint": f"{issuer}/protocol/openid-connect/userinfo",
        }

    def create_authorization_request(self) -> OIDCAuthorizationRequest:
        state = generate_opaque_token(24)
        nonce = generate_opaque_token(24)
        code_verifier, code_challenge = generate_pkce_pair()
        params = {
            "client_id": self.settings.OIDC_CLIENT_ID,
            "response_type": "code",
            "scope": "openid profile email",
            "redirect_uri": self.settings.OIDC_REDIRECT_URI,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        url = f"{self._public_endpoints()['authorization_endpoint']}?{urlencode(params)}"
        return OIDCAuthorizationRequest(
            authorization_url=url,
            state=state,
            nonce=nonce,
            code_verifier=code_verifier,
        )

    async def exchange_code(
        self, *, code: str, code_verifier: str, expected_nonce: str | None = None
    ) -> dict[str, Any]:
        endpoints = self._internal_endpoints()
        form_data = {
            "grant_type": "authorization_code",
            "client_id": self.settings.OIDC_CLIENT_ID,
            "client_secret": self.settings.OIDC_CLIENT_SECRET,
            "code": code,
            "redirect_uri": self.settings.OIDC_REDIRECT_URI,
            "code_verifier": code_verifier,
        }
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(endpoints["token_endpoint"], data=form_data)
                resp.raise_for_status()
                token_payload = resp.json()
        except Exception as exc:
            raise UnauthorizedError(f"OIDC authorization code exchange failed: {exc}") from exc

        id_token = token_payload.get("id_token")
        if not id_token:
            raise UnauthorizedError("OIDC provider did not return an ID token.")

        try:
            claims = verify_oidc_jwt(
                token=id_token,
                jwks_uri=endpoints["jwks_uri"],
                issuer=self.settings.OIDC_ISSUER_URL,
                audience=self.settings.OIDC_AUDIENCE,
            )
        except Exception as exc:
            raise UnauthorizedError(f"OIDC ID token verification failed: {exc}") from exc

        if expected_nonce and claims.get("nonce") != expected_nonce:
            raise UnauthorizedError("OIDC nonce validation failed.")

        return {"claims": claims, "id_token": id_token}

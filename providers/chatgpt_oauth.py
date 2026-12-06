"""Official Sign in with ChatGPT OAuth for MINDER's local desktop runtime.

This implements the documented open-source dynamic-client PKCE flow. It never
uses browser cookies, private ChatGPT endpoints, FCC, or API-key substitution.
Long-lived credentials are stored only in the approved OS keyring backend.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlencode, urlsplit, parse_qs

from memory import secure_store

ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = f"{ISSUER}/api/accounts/authorize"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
DISCOVERY_URL = f"{ISSUER}/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
IDENTITY_SCOPES = frozenset({"openid", "profile", "email"})
PLAN_USAGE_SCOPES = frozenset({
    "offline_access", "resource.invoke", "chatgpt.tokens.use.direct",
})
REQUIRED_SCOPES = IDENTITY_SCOPES | PLAN_USAGE_SCOPES
HOST_SERVICE = "chatgpt-host"
HOST_ACCOUNT = "ext-agent-host-id"
PROFILE_SERVICE = "chatgpt-oauth"
PROFILE_ACCOUNT = "default"
CALLBACK_PATH = "/auth/callback"
CALLBACK_TIMEOUT = 180
_REFRESH_LOCK = threading.RLock()


class ChatGPTOAuthError(RuntimeError):
    """A safe-to-display OAuth failure with secrets removed."""


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def create_pkce_pair() -> tuple[str, str]:
    """Return a cryptographically random PKCE verifier and S256 challenge."""
    verifier = _b64url(secrets.token_bytes(48))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def create_host_id() -> str:
    """Create an opaque host identifier in the documented UUID URN form."""
    return f"urn:uuid:{uuid.uuid4()}"


def get_or_create_host_id() -> str:
    """Persist one stable host ID in the OS credential vault, never in plain config."""
    saved = secure_store.get_secret(HOST_SERVICE, HOST_ACCOUNT)
    if saved:
        if not saved.startswith("urn:uuid:"):
            raise ChatGPTOAuthError(
                "MINDER's saved ChatGPT host identifier is invalid."
            )
        try:
            uuid.UUID(saved.removeprefix("urn:uuid:"))
        except (ValueError, AttributeError):
            raise ChatGPTOAuthError(
                "MINDER's saved ChatGPT host identifier is invalid."
            ) from None
        return saved
    created = create_host_id()
    secure_store.set_secret(HOST_SERVICE, HOST_ACCOUNT, created)
    return created


def _validate_host_id(value: str) -> str:
    host_id = str(value or "").strip()
    if not host_id.startswith("urn:uuid:"):
        raise ValueError("ext_agent_host_id must be a persistent UUID URN.")
    try:
        uuid.UUID(host_id.removeprefix("urn:uuid:"))
    except ValueError:
        raise ValueError("ext_agent_host_id must contain a valid UUID.") from None
    return host_id


def _httpx():
    try:
        import httpx
        return httpx
    except Exception:
        raise ChatGPTOAuthError(
            "MINDER's HTTP dependency is missing. Run setup.py again."
        ) from None


def _jwt_module():
    try:
        import jwt
        return jwt
    except Exception:
        raise ChatGPTOAuthError(
            "The JWT verification dependency is missing. Run setup.py again."
        ) from None


def _safe_https_url(value: str, expected_host: str) -> str:
    parsed = urlsplit(str(value or ""))
    if (parsed.scheme != "https" or parsed.hostname != expected_host
            or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.query or parsed.fragment):
        raise ChatGPTOAuthError("OpenAI returned an invalid OAuth metadata URL.")
    return value


def _openid_metadata(client) -> dict:
    try:
        response = client.get(DISCOVERY_URL)
        response.raise_for_status()
        data = response.json()
    except Exception:
        raise ChatGPTOAuthError(
            "Could not retrieve OpenAI's identity-provider metadata."
        ) from None
    if not isinstance(data, dict) or data.get("issuer") != ISSUER:
        raise ChatGPTOAuthError("OpenAI identity-provider issuer did not match.")
    _safe_https_url(data.get("jwks_uri"), "auth.openai.com")
    if data.get("token_endpoint") != TOKEN_URL:
        raise ChatGPTOAuthError("OpenAI token endpoint metadata did not match.")
    revocation = data.get("revocation_endpoint")
    if revocation:
        _safe_https_url(revocation, "auth.openai.com")
    return data


def verify_id_token(
    token: str,
    client_id: str,
    nonce: str = "",
    *,
    http_client=None,
) -> dict:
    """Verify an OpenAI ID token's signature and required OIDC claims."""
    if not isinstance(token, str) or not token or not client_id:
        raise ChatGPTOAuthError("OpenAI did not return a valid identity token.")
    jwt = _jwt_module()
    httpx = _httpx()
    client = http_client or httpx.Client(timeout=15.0, follow_redirects=False)
    close_client = http_client is None
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise ChatGPTOAuthError("OpenAI identity token used an unsupported signature.")
        metadata = _openid_metadata(client)
        response = client.get(metadata["jwks_uri"])
        response.raise_for_status()
        jwks = response.json()
        keys = jwks.get("keys") if isinstance(jwks, dict) else None
        jwk = next(
            (item for item in (keys or [])
             if isinstance(item, dict) and item.get("kid") == header["kid"]),
            None,
        )
        if not jwk:
            raise ChatGPTOAuthError("OpenAI identity signing key was not found.")
        key = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(jwk))
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=ISSUER,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except ChatGPTOAuthError:
        raise
    except Exception:
        raise ChatGPTOAuthError(
            "OpenAI identity token signature or claims could not be verified."
        ) from None
    finally:
        if close_client:
            client.close()

    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise ChatGPTOAuthError("OpenAI identity token did not contain a subject.")
    if nonce and not hmac.compare_digest(str(claims.get("nonce") or ""), nonce):
        raise ChatGPTOAuthError("OpenAI identity token nonce did not match this sign-in.")
    return claims


class _CallbackServer(HTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _CallbackHandler)
        self.timeout = 2
        self.callback = None
        self.callback_error = ""


class _CallbackHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args) -> None:
        # OAuth query strings contain single-use authorization codes.
        return

    def do_GET(self):
        server = self.server
        if self.client_address[0] != "127.0.0.1":
            self.send_error(403)
            return
        parsed = urlsplit(self.path)
        if parsed.path != CALLBACK_PATH or len(self.path) > 8192:
            self.send_error(404)
            return
        params = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=20)
        if any(len(values) != 1 for values in params.values()):
            server.callback_error = "OAuth callback contained repeated parameters."
        else:
            server.callback = {key: values[0] for key, values in params.items()}
        body = b"MINDER sign-in response received. Return to the MINDER window."
        self.send_response(200 if server.callback else 400)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _receive_callback(server: _CallbackServer) -> dict:
    deadline = time.monotonic() + CALLBACK_TIMEOUT
    try:
        while time.monotonic() < deadline:
            server.handle_request()
            if server.callback_error:
                raise ChatGPTOAuthError(server.callback_error)
            if server.callback is not None:
                return server.callback
    finally:
        server.server_close()
    raise ChatGPTOAuthError(
        "Sign-in timed out. Start the ChatGPT connection again from MINDER."
    )


class ChatGPTOAuth:
    """Single-profile ChatGPT OAuth manager for a local MINDER installation.

    A future UI may add multiple isolated profiles; this first adapter keeps one
    default registration and never overwrites its credentials on failed sign-in.
    """

    def __init__(self, host_id: str = ""):
        # A host ID is generated once per installation and then re-used across
        # all sign-ins. It is an identifier, not a credential.
        self.host_id = _validate_host_id(host_id) if host_id else get_or_create_host_id()

    def _load(self) -> dict | None:
        raw = secure_store.get_secret(PROFILE_SERVICE, PROFILE_ACCOUNT)
        if not raw:
            return None
        try:
            record = json.loads(raw)
        except (TypeError, ValueError):
            raise ChatGPTOAuthError(
                "The saved ChatGPT connection record is invalid. Reconnect it."
            ) from None
        if not isinstance(record, dict):
            raise ChatGPTOAuthError(
                "The saved ChatGPT connection record is invalid. Reconnect it."
            )
        return record

    def _save(self, record: dict) -> None:
        secure_store.set_secret(
            PROFILE_SERVICE, PROFILE_ACCOUNT,
            json.dumps(record, ensure_ascii=False, separators=(",", ":")),
        )

    def status(self) -> dict:
        record = self._load()
        if not record:
            return {"connected": False, "sharing": False}
        scopes = set(record.get("scopes") or [])
        return {
            "connected": True,
            "sharing": PLAN_USAGE_SCOPES.issubset(scopes),
            "email": str(record.get("email") or ""),
            "expires_at": float(record.get("expires_at") or 0),
        }

    def sign_in(self, *, timeout: int = CALLBACK_TIMEOUT) -> dict:
        """Open the system browser and complete the documented loopback PKCE flow."""
        if not 30 <= int(timeout) <= 600:
            raise ValueError("OAuth timeout must be between 30 and 600 seconds.")
        # The callback server is bound before opening the browser.
        server = _CallbackServer()
        redirect_uri = f"http://127.0.0.1:{server.server_port}{CALLBACK_PATH}"
        verifier, challenge = create_pkce_pair()
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        previous = self._load()
        returning = bool(previous and previous.get("client_id"))
        client_id = str(previous.get("client_id")) if returning else "dynamic_agent_client"

        params = {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "scope": "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct",
            "resource": RESOURCE,
            "state": state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
            "ext_agent_host_id": self.host_id,
        }
        if not returning:
            params["agent_name_hint"] = "MINDER"
        else:
            if previous.get("id_token"):
                params["id_token_hint"] = previous["id_token"]
            if previous.get("email"):
                params["login_hint"] = previous["email"]

        auth_url = AUTHORIZE_URL + "?" + urlencode(params)
        try:
            opened = webbrowser.open(auth_url, new=1, autoraise=True)
            if not opened:
                raise ChatGPTOAuthError(
                    "MINDER could not open the system browser for ChatGPT sign-in."
                )
            # Use the caller-selected timeout rather than a hard-coded server timeout.
            server.timeout = 2
            deadline = time.monotonic() + int(timeout)
            callback = None
            try:
                while time.monotonic() < deadline:
                    server.handle_request()
                    if server.callback_error:
                        raise ChatGPTOAuthError(server.callback_error)
                    if server.callback is not None:
                        callback = server.callback
                        break
            finally:
                server.server_close()
            if callback is None:
                raise ChatGPTOAuthError("ChatGPT sign-in timed out.")
        except ChatGPTOAuthError:
            raise
        except Exception:
            raise ChatGPTOAuthError(
                "MINDER could not complete the local ChatGPT sign-in callback."
            ) from None

        returned_state = str(callback.get("state") or "")
        if not hmac.compare_digest(returned_state, state):
            raise ChatGPTOAuthError("ChatGPT sign-in state did not match.")
        if callback.get("error"):
            error = str(callback.get("error"))
            if error == "access_denied":
                raise ChatGPTOAuthError("ChatGPT sign-in was cancelled.")
            raise ChatGPTOAuthError("ChatGPT sign-in was not authorized.")

        code = str(callback.get("code") or "")
        if not code:
            raise ChatGPTOAuthError("ChatGPT did not return an authorization code.")
        returned_client = str(callback.get("client_id") or "")
        if returning:
            if returned_client and returned_client != client_id:
                raise ChatGPTOAuthError(
                    "ChatGPT returned a different registration. Saved account was not changed."
                )
        elif not returned_client or returned_client == "dynamic_agent_client":
            raise ChatGPTOAuthError(
                "ChatGPT did not return the issued MINDER registration ID."
            )
        else:
            client_id = returned_client

        httpx = _httpx()
        try:
            with httpx.Client(timeout=30.0, follow_redirects=False) as client:
                response = client.post(TOKEN_URL, data={
                    "grant_type": "authorization_code",
                    "client_id": client_id,
                    "code": code,
                    "code_verifier": verifier,
                    "redirect_uri": redirect_uri,
                    "resource": RESOURCE,
                })
                response.raise_for_status()
                token_data = response.json()
        except Exception:
            raise ChatGPTOAuthError(
                "ChatGPT authorization-code exchange failed. Start a fresh sign-in."
            ) from None

        scopes = set(str(token_data.get("scope") or "").split())
        if not IDENTITY_SCOPES.issubset(scopes):
            raise ChatGPTOAuthError(
                "ChatGPT did not return the required verified identity permissions. "
                "No credentials were saved."
            )
        access_token = str(token_data.get("access_token") or "")
        refresh_token = str(token_data.get("refresh_token") or "")
        id_token = str(token_data.get("id_token") or "")
        token_type = str(token_data.get("token_type") or "")
        if not access_token or not refresh_token or token_type.lower() != "bearer":
            raise ChatGPTOAuthError(
                "ChatGPT did not return a renewable Bearer session. No credentials were saved."
            )
        claims = verify_id_token(id_token, client_id, nonce)
        if returning and claims.get("sub") != previous.get("subject"):
            raise ChatGPTOAuthError(
                "The ChatGPT account did not match the saved registration. Credentials unchanged."
            )
        expires_in = int(token_data.get("expires_in") or 0)
        if not 60 <= expires_in <= 86400:
            raise ChatGPTOAuthError("ChatGPT returned an invalid access-token lifetime.")
        record = {
            "client_id": client_id,
            "ext_agent_host_id": self.host_id,
            "issuer": ISSUER,
            "subject": str(claims["sub"]),
            "email": str(claims.get("email") or ""),
            "id_token": id_token,
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "Bearer",
            "expires_at": time.time() + expires_in,
            "scopes": sorted(scopes),
        }
        self._save(record)
        return self.status()

    def get_access_token(self, *, min_validity: int = 90) -> str:
        """Return a valid token, refreshing under a process-wide lock if needed."""
        with _REFRESH_LOCK:
            record = self._load()
            if not record:
                raise ChatGPTOAuthError("Connect ChatGPT in MINDER before using this provider.")
            if not PLAN_USAGE_SCOPES.issubset(set(record.get("scopes") or [])):
                raise ChatGPTOAuthError(
                    "ChatGPT identity is connected, but plan usage was not authorized. "
                    "Reconnect and grant the optional ChatGPT plan-usage permission."
                )
            if float(record.get("expires_at") or 0) > time.time() + min_validity:
                return str(record.get("access_token") or "")
            self._refresh_record(record)
            refreshed = self._load()
            if not refreshed or float(refreshed.get("expires_at") or 0) <= time.time():
                raise ChatGPTOAuthError("ChatGPT token refresh did not produce a valid session.")
            return str(refreshed.get("access_token") or "")

    def _refresh_record(self, record: dict) -> None:
        httpx = _httpx()
        try:
            with httpx.Client(timeout=30.0, follow_redirects=False) as client:
                response = client.post(TOKEN_URL, data={
                    "grant_type": "refresh_token",
                    "client_id": str(record["client_id"]),
                    "refresh_token": str(record["refresh_token"]),
                    "resource": RESOURCE,
                })
                response.raise_for_status()
                data = response.json()
        except Exception:
            raise ChatGPTOAuthError(
                "ChatGPT session renewal failed. Reconnect the account in MINDER."
            ) from None

        access_token = str(data.get("access_token") or "")
        rotated_refresh = str(data.get("refresh_token") or "")
        expires_in = int(data.get("expires_in") or 0)
        if not access_token or not rotated_refresh or not 60 <= expires_in <= 86400:
            raise ChatGPTOAuthError(
                "ChatGPT returned an incomplete rotating-token response. Saved session was retained."
            )
        if data.get("scope"):
            scopes = set(str(data["scope"]).split())
            if not IDENTITY_SCOPES.issubset(scopes):
                raise ChatGPTOAuthError("Refreshed ChatGPT session lost identity permissions.")
            record["scopes"] = sorted(scopes)
        if data.get("id_token"):
            claims = verify_id_token(str(data["id_token"]), str(record["client_id"]))
            if claims.get("sub") != record.get("subject"):
                raise ChatGPTOAuthError("Refreshed ChatGPT identity changed; saved session retained.")
            record["id_token"] = str(data["id_token"])
        record.update({
            "access_token": access_token,
            "refresh_token": rotated_refresh,
            "token_type": "Bearer",
            "expires_at": time.time() + expires_in,
        })
        self._save(record)

    def sign_out(self) -> bool:
        """Always clear local tokens; return whether remote revocation was confirmed."""
        record = self._load()
        if not record:
            return True
        revoked = False
        httpx = _httpx()
        try:
            with httpx.Client(timeout=15.0, follow_redirects=False) as client:
                metadata = _openid_metadata(client)
                endpoint = _safe_https_url(
                    metadata.get("revocation_endpoint"), "auth.openai.com")
                response = client.post(endpoint, data={
                    "token": str(record.get("refresh_token") or ""),
                    "token_type_hint": "refresh_token",
                    "client_id": str(record.get("client_id") or ""),
                })
                revoked = response.status_code == 200
        except Exception:
            revoked = False
        # Local disconnect is unconditional; the caller must tell the user if
        # remote revocation could not be confirmed.
        secure_store.delete_secret(PROFILE_SERVICE, PROFILE_ACCOUNT)
        return revoked

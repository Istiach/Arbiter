"""OAuth 2.0 (DCR + PKCE S256) manager for the official Arbvantage MCP server."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx

DEFAULT_MCP_URL = "https://api.arbvantage.com/mcp"
DEFAULT_AUTH_PATH = Path("data/mcp_auth.json")
_PENDING_TTL_SEC = 15 * 60
_REFRESH_SKEW_SEC = 60
_RESOURCE_METADATA_RE = re.compile(r'resource_metadata="([^"]+)"', re.IGNORECASE)


class McpAuthRequiredError(RuntimeError):
    """Raised when MCP access token is missing, expired, or revoked."""


def generate_pkce_pair() -> tuple[str, str]:
    """Generates a (code_verifier, code_challenge) pair for PKCE S256."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _extract_resource_metadata_url(www_authenticate: str | None) -> str | None:
    if not www_authenticate:
        return None
    match = _RESOURCE_METADATA_RE.search(www_authenticate)
    return match.group(1) if match else None


def _origin_of(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


class McpOAuthManager:
    """Manages OAuth discovery, DCR registration, PKCE flow, and token persistence."""

    def __init__(
        self,
        mcp_url: str = DEFAULT_MCP_URL,
        auth_path: Path | str = DEFAULT_AUTH_PATH,
        client_name: str = "ArbAI Arbiter",
        scope: str = "connect",
    ) -> None:
        self.mcp_url = mcp_url.rstrip("/")
        self.auth_path = Path(auth_path)
        self.client_name = client_name
        self.scope = scope
        self._state: dict[str, Any] = self._load()
        self._pending: dict[str, dict[str, Any]] = {}
        self._refresh_lock: asyncio.Lock | None = None

    def _get_refresh_lock(self) -> asyncio.Lock:
        if self._refresh_lock is None:
            self._refresh_lock = asyncio.Lock()
        return self._refresh_lock

    def _load(self) -> dict[str, Any]:
        if not self.auth_path.exists():
            return {}
        try:
            raw = self.auth_path.read_text(encoding="utf-8")
            if not raw.strip():
                return {}
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save(self) -> None:
        self.auth_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.auth_path.with_suffix(f"{self.auth_path.suffix}.tmp")
        tmp_path.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.auth_path)

    def _prune_pending(self, now: float | None = None) -> None:
        ts = time.time() if now is None else now
        expired = [
            key
            for key, item in self._pending.items()
            if ts - float(item.get("created_at") or 0.0) > _PENDING_TTL_SEC
        ]
        for key in expired:
            self._pending.pop(key, None)

    def is_connected(self) -> bool:
        """Returns True when an access token or refresh token is stored."""
        access = self._state.get("access_token")
        refresh = self._state.get("refresh_token")
        return bool(access or refresh)

    def get_status(self) -> dict[str, Any]:
        """Returns non-sensitive OAuth connection status."""
        expires_at = self._state.get("expires_at")
        parsed_expires = float(expires_at) if expires_at is not None else None
        return {
            "connected": self.is_connected(),
            "expires_at": parsed_expires,
            "has_refresh_token": bool(self._state.get("refresh_token")),
            "mcp_url": self.mcp_url,
        }

    def disconnect(self) -> None:
        """Deletes persisted OAuth credentials and clears in-memory state."""
        self._state = {}
        self._pending.clear()
        if self.auth_path.exists():
            try:
                self.auth_path.unlink()
            except OSError:
                pass

    async def discover_oauth_metadata(
        self, client: httpx.AsyncClient
    ) -> dict[str, Any]:
        """Discovers RFC 9728 protected resource and RFC 8414 auth server metadata."""
        resource_meta_candidates: list[str] = []
        try:
            probe = await client.post(
                self.mcp_url,
                json={"jsonrpc": "2.0", "id": 0, "method": "ping"},
                headers={"Accept": "application/json, text/event-stream"},
            )
            hint = _extract_resource_metadata_url(probe.headers.get("www-authenticate"))
            if hint:
                resource_meta_candidates.append(hint)
        except httpx.HTTPError:
            pass

        origin = _origin_of(self.mcp_url)
        path = urlparse(self.mcp_url).path.rstrip("/")
        if path:
            resource_meta_candidates.append(
                f"{origin}/.well-known/oauth-protected-resource{path}"
            )
        resource_meta_candidates.append(f"{origin}/.well-known/oauth-protected-resource")

        resource_meta: dict[str, Any] = {}
        seen: set[str] = set()
        for url in resource_meta_candidates:
            if url in seen:
                continue
            seen.add(url)
            try:
                resp = await client.get(url)
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict):
                        resource_meta = data
                        break
            except (httpx.HTTPError, ValueError):
                continue

        auth_servers = resource_meta.get("authorization_servers") or [origin]
        auth_server = str(auth_servers[0]).rstrip("/")
        resource = str(resource_meta.get("resource") or self.mcp_url)

        as_meta_candidates = [
            f"{auth_server}/.well-known/oauth-authorization-server",
            f"{auth_server}/.well-known/openid-configuration",
        ]
        as_meta: dict[str, Any] = {}
        for url in as_meta_candidates:
            try:
                resp = await client.get(url)
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict):
                        as_meta = data
                        break
            except (httpx.HTTPError, ValueError):
                continue

        auth_endpoint = as_meta.get("authorization_endpoint")
        token_endpoint = as_meta.get("token_endpoint")
        reg_endpoint = as_meta.get("registration_endpoint")
        if not auth_endpoint or not token_endpoint:
            raise RuntimeError(
                "Nepodarilo sa získať OAuth metadata z Arbvantage MCP servera."
            )

        return {
            "resource": resource,
            "authorization_endpoint": str(auth_endpoint),
            "token_endpoint": str(token_endpoint),
            "registration_endpoint": str(reg_endpoint) if reg_endpoint else None,
        }

    async def ensure_registered_client(
        self,
        client: httpx.AsyncClient,
        metadata: dict[str, Any],
        redirect_uri: str,
    ) -> dict[str, Any]:
        """Reuses matching stored DCR client_id or registers a new public client."""
        if (
            self._state.get("client_id")
            and self._state.get("redirect_uri") == redirect_uri
        ):
            return {
                "client_id": str(self._state["client_id"]),
                "client_secret": self._state.get("client_secret"),
            }

        reg_endpoint = metadata.get("registration_endpoint")
        if not reg_endpoint:
            raise RuntimeError(
                "Arbvantage OAuth server nevrátil registration_endpoint (DCR)."
            )

        payload = {
            "client_name": self.client_name,
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": self.scope,
        }
        resp = await client.post(str(reg_endpoint), json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Registrácia OAuth klienta zlyhala (HTTP {resp.status_code})."
            )
        data = resp.json()
        client_id = data.get("client_id")
        if not client_id:
            raise RuntimeError("OAuth DCR odpoveď neobsahuje client_id.")
        client_secret = data.get("client_secret")

        self._state.update(
            {
                "client_id": str(client_id),
                "client_secret": str(client_secret) if client_secret else None,
                "redirect_uri": redirect_uri,
                "resource": metadata["resource"],
                "authorization_endpoint": metadata["authorization_endpoint"],
                "token_endpoint": metadata["token_endpoint"],
            }
        )
        self._save()
        return {
            "client_id": str(client_id),
            "client_secret": str(client_secret) if client_secret else None,
        }

    async def start_auth_flow(self, redirect_uri: str) -> str:
        """Starts a PKCE S256 OAuth authorization flow and returns the consent URL."""
        self._prune_pending()
        async with httpx.AsyncClient(timeout=20.0) as client:
            metadata = await self.discover_oauth_metadata(client)
            reg = await self.ensure_registered_client(client, metadata, redirect_uri)

        verifier, challenge = generate_pkce_pair()
        state = secrets.token_urlsafe(32)
        self._pending[state] = {
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
            "client_id": reg["client_id"],
            "client_secret": reg["client_secret"],
            "resource": metadata["resource"],
            "authorization_endpoint": metadata["authorization_endpoint"],
            "token_endpoint": metadata["token_endpoint"],
            "created_at": time.time(),
        }

        params = {
            "response_type": "code",
            "client_id": reg["client_id"],
            "redirect_uri": redirect_uri,
            "scope": self.scope,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "resource": metadata["resource"],
        }
        sep = "&" if "?" in metadata["authorization_endpoint"] else "?"
        return f"{metadata['authorization_endpoint']}{sep}{urlencode(params)}"

    async def complete_auth_flow(self, code: str, state: str) -> dict[str, Any]:
        """Exchanges the OAuth authorization code for tokens and persists them."""
        self._prune_pending()
        pending = self._pending.pop(state, None)
        if pending is None:
            raise ValueError("Neplatný alebo expirovaný OAuth state parameter.")

        form: dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": str(pending["redirect_uri"]),
            "client_id": str(pending["client_id"]),
            "code_verifier": str(pending["code_verifier"]),
            "resource": str(pending["resource"]),
        }
        if pending.get("client_secret"):
            form["client_secret"] = str(pending["client_secret"])

        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(str(pending["token_endpoint"]), data=form)
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Výmena OAuth kódu za token zlyhala (HTTP {resp.status_code})."
            )
        token_data = resp.json()
        access_token = token_data.get("access_token")
        if not access_token:
            raise RuntimeError("Token endpoint nevrátil access_token.")

        expires_in = token_data.get("expires_in")
        expires_at = (
            time.time() + int(expires_in) if expires_in is not None else None
        )

        self._state.update(
            {
                "client_id": pending["client_id"],
                "client_secret": pending.get("client_secret"),
                "redirect_uri": pending["redirect_uri"],
                "resource": pending["resource"],
                "authorization_endpoint": pending["authorization_endpoint"],
                "token_endpoint": pending["token_endpoint"],
                "access_token": str(access_token),
                "refresh_token": (
                    str(token_data["refresh_token"])
                    if token_data.get("refresh_token")
                    else self._state.get("refresh_token")
                ),
                "expires_at": expires_at,
            }
        )
        self._save()
        return self.get_status()

    async def get_valid_access_token(
        self,
        client: httpx.AsyncClient,
        *,
        force_refresh: bool = False,
    ) -> str:
        """Returns a valid access token, refreshing automatically when needed."""
        access_token = self._state.get("access_token")
        refresh_token = self._state.get("refresh_token")
        expires_at = self._state.get("expires_at")

        if not access_token and not refresh_token:
            raise McpAuthRequiredError("Chýba OAuth pripojenie k Arbvantage MCP.")

        is_expiring = (
            expires_at is not None
            and (float(expires_at) - time.time()) <= _REFRESH_SKEW_SEC
        )
        if access_token and not force_refresh and not is_expiring:
            return str(access_token)

        token_before = access_token
        async with self._get_refresh_lock():
            access_token = self._state.get("access_token")
            refresh_token = self._state.get("refresh_token")
            expires_at = self._state.get("expires_at")
            is_expiring = (
                expires_at is not None
                and (float(expires_at) - time.time()) <= _REFRESH_SKEW_SEC
            )
            if access_token and not is_expiring and (
                not force_refresh or access_token != token_before
            ):
                return str(access_token)

            if not refresh_token:
                self._state.pop("access_token", None)
                self._state.pop("expires_at", None)
                self._save()
                raise McpAuthRequiredError(
                    "OAuth token vypršal a chýba refresh_token. Pripoj MCP znova."
                )

            token_endpoint = self._state.get("token_endpoint")
            client_id = self._state.get("client_id")
            if not token_endpoint or not client_id:
                raise McpAuthRequiredError("Chýbajú OAuth údaje pre obnovu tokenu.")

            form: dict[str, str] = {
                "grant_type": "refresh_token",
                "refresh_token": str(refresh_token),
                "client_id": str(client_id),
                "resource": str(self._state.get("resource") or self.mcp_url),
            }
            if self._state.get("client_secret"):
                form["client_secret"] = str(self._state["client_secret"])

            try:
                resp = await client.post(str(token_endpoint), data=form)
            except httpx.HTTPError as exc:
                raise McpAuthRequiredError(f"Obnova OAuth tokenu zlyhala: {exc}") from exc

            if resp.status_code >= 400:
                self._state.pop("access_token", None)
                self._state.pop("expires_at", None)
                self._save()
                raise McpAuthRequiredError(
                    f"OAuth prístup vypršal alebo bol zrušený (HTTP {resp.status_code})."
                )

            token_data = resp.json()
            new_access = token_data.get("access_token")
            if not new_access:
                raise McpAuthRequiredError("Refresh odpoveď neobsahuje access_token.")

            expires_in = token_data.get("expires_in")
            self._state["access_token"] = str(new_access)
            if token_data.get("refresh_token"):
                self._state["refresh_token"] = str(token_data["refresh_token"])
            self._state["expires_at"] = (
                time.time() + int(expires_in) if expires_in is not None else None
            )
            self._save()
            return str(new_access)

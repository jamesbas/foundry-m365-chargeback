"""Auth and REST helpers for the Foundry project data plane (BUILD-SPEC 7.1 and 8).

Every script that calls the project endpoint first checks it can reach it. With public network
access disabled, calls from outside the VNet return 403 "Public access is disabled" (seen from a
laptop in M4), and DNS can fail or time out on networks without the public record.
"""

from __future__ import annotations

import time
from typing import Any

import requests

FOUNDRY_SCOPE = "https://ai.azure.com/.default"
API_VERSION = "v1"
NOT_IN_VNET_MESSAGE = "Run this from inside the VNet (jump box, VPN or ExpressRoute)"


def default_credential() -> Any:
    """DefaultAzureCredential without managed identity, imported lazily.

    Scripts always run as an operator (laptop or jump box). The jump box VM has a system-assigned
    identity with no Foundry roles, and DefaultAzureCredential tries managed identity before the
    Azure CLI, so without the exclusion `az login` on the jump box is ignored and calls get 403.
    """
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential(exclude_managed_identity_credential=True)


class FoundryClient:
    """Minimal REST client for `{project_endpoint}/...?api-version=v1`."""

    def __init__(self, endpoint: str, credential: Any, timeout: float = 60.0) -> None:
        self.endpoint = endpoint.rstrip("/")
        self._credential = credential
        self._timeout = timeout
        self._token: str | None = None
        self._expires_on = 0
        self._session = requests.Session()

    def _bearer(self) -> str:
        if self._token is None or self._expires_on - time.time() < 120:
            access = self._credential.get_token(FOUNDRY_SCOPE)
            self._token, self._expires_on = access.token, int(access.expires_on)
        return self._token

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any | None = None,
        content_type: str = "application/json",
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> requests.Response:
        query = {"api-version": API_VERSION, **(params or {})}
        headers = {"Authorization": f"Bearer {self._bearer()}"}
        if json_body is not None:
            headers["Content-Type"] = content_type
        return self._session.request(
            method,
            f"{self.endpoint}{path}",
            params=query,
            json=json_body,
            headers=headers,
            timeout=timeout or self._timeout,
        )


def ensure_project_reachable(client: FoundryClient) -> None:
    """Exit with the VNet message unless the project endpoint is reachable from here."""
    try:
        response = client.request("GET", "/agents", params={"limit": 1}, timeout=20)
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise SystemExit(
            f"{NOT_IN_VNET_MESSAGE}. Couldn't connect to {client.endpoint}: "
            f"{type(exc).__name__}."
        ) from None
    if (
        response.status_code == 403
        and "public access is disabled" in response.text.lower()
    ):
        raise SystemExit(f"{NOT_IN_VNET_MESSAGE}. The project endpoint is private.")
    if response.status_code in (401, 403):
        raise SystemExit(
            f"Reached the project endpoint but got HTTP {response.status_code}. "
            "Check that you hold Foundry User on the project."
        )
    if response.status_code >= 400:
        raise SystemExit(
            f"Project endpoint check failed with HTTP {response.status_code}: "
            f"{response.text[:300]}"
        )


def raise_for_status(response: requests.Response, action: str) -> None:
    """Fail with the service's error message (never the request headers or token)."""
    if response.status_code >= 400:
        raise SystemExit(
            f"{action} failed with HTTP {response.status_code}: {response.text[:800]}"
        )

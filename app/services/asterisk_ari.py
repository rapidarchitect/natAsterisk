from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.settings import Settings, get_settings

logger = logging.getLogger(__name__)


class AriClient:
    """Thin ARI HTTP client with reconnect-friendly helpers."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._client: httpx.AsyncClient | None = None

    @property
    def base(self) -> str:
        return self.settings.ari_url.rstrip("/")

    def _auth(self) -> tuple[str, str]:
        return (self.settings.ari_user, self.settings.ari_password)

    async def start(self) -> None:
        self._client = httpx.AsyncClient(
            base_url=self.base,
            auth=self._auth(),
            timeout=httpx.Timeout(25.0, connect=5.0),
        )

    async def stop(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    async def _req(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        if not self._client:
            await self.start()
        assert self._client is not None
        for attempt in range(3):
            try:
                resp = await self._client.request(method, path, **kwargs)
                return resp
            except httpx.HTTPError as exc:
                logger.warning("ARI %s %s failed (%s); backoff %s", method, path, exc, attempt)
                await asyncio.sleep(0.5 * (attempt + 1))
                await self.start()
        raise RuntimeError(f"ARI request failed: {method} {path}")

    async def ping(self) -> bool:
        try:
            resp = await self._req("GET", "/asterisk/info")
            return resp.status_code == 200
        except Exception:
            return False

    async def list_endpoints(self) -> list[dict[str, Any]]:
        resp = await self._req("GET", "/endpoints")
        if resp.status_code != 200:
            return []
        return resp.json()

    async def originate(
        self,
        endpoint: str,
        *,
        app: str | None = None,
        extension: str | None = None,
        context: str = "from-internal",
        caller_id: str | None = None,
        variables: dict[str, str] | None = None,
        timeout: int = 25,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"endpoint": endpoint, "timeout": timeout}
        if app:
            params["app"] = app
        else:
            params["extension"] = extension or "s"
            params["context"] = context
        if caller_id:
            params["callerId"] = caller_id
        if variables:
            params["variables"] = variables
        resp = await self._req("POST", "/channels", params=params)
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"originate failed: {resp.status_code} {resp.text}")
        return resp.json()

    async def hangup(self, channel_id: str, reason: str = "normal") -> None:
        await self._req("DELETE", f"/channels/{channel_id}", params={"reason": reason})

    async def answer(self, channel_id: str) -> None:
        await self._req("POST", f"/channels/{channel_id}/answer")

    async def create_bridge(self, bridge_type: str = "mixing", name: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"type": bridge_type}
        if name:
            params["name"] = name
        resp = await self._req("POST", "/bridges", params=params)
        resp.raise_for_status()
        return resp.json()

    async def add_to_bridge(self, bridge_id: str, channel_id: str) -> None:
        await self._req("POST", f"/bridges/{bridge_id}/addChannel", params={"channel": channel_id})

    async def start_moh(self, bridge_id: str, moh_class: str = "national") -> None:
        await self._req("POST", f"/bridges/{bridge_id}/moh", params={"mohClass": moh_class})

    async def stop_moh(self, bridge_id: str) -> None:
        await self._req("DELETE", f"/bridges/{bridge_id}/moh")

    async def play(self, channel_id: str, media: str) -> dict[str, Any]:
        resp = await self._req("POST", f"/channels/{channel_id}/play", params={"media": media})
        resp.raise_for_status()
        return resp.json()

    async def continue_in_dialplan(
        self, channel_id: str, context: str, extension: str, priority: int = 1
    ) -> None:
        await self._req(
            "POST",
            f"/channels/{channel_id}/continue",
            params={"context": context, "extension": extension, "priority": priority},
        )

    async def redirect(self, channel_id: str, endpoint: str) -> None:
        await self._req("POST", f"/channels/{channel_id}/redirect", params={"endpoint": endpoint})

    async def get_channel(self, channel_id: str) -> dict[str, Any] | None:
        resp = await self._req("GET", f"/channels/{channel_id}")
        if resp.status_code != 200:
            return None
        return resp.json()

    async def list_channels(self) -> list[dict[str, Any]]:
        resp = await self._req("GET", "/channels")
        if resp.status_code != 200:
            return []
        return resp.json()


_ari: AriClient | None = None


def get_ari() -> AriClient:
    global _ari
    if _ari is None:
        _ari = AriClient()
    return _ari

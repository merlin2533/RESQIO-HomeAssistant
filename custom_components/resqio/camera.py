"""Kameras aus dem RESQIO-Alarmmonitor (Datengruppe „Kameras“).

RESQIO veroeffentlicht nur Name, Typ und Adresse; HA ruft den Stream selbst ab. MJPEG liefert
Einzelbilder (erstes JPEG im Stream), HLS wird ueber die Stream-Integration von HA wiedergegeben.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ResqioEntity, async_setup_dynamic
from .hub import ResqioHub
from .parsing import Kind, first_jpeg, is_blocked_camera_address, is_blocked_camera_url

FRAME_TIMEOUT_SECONDS = 10
MAX_FRAME_BYTES = 2_000_000


async def resolves_to_blocked(url: str) -> bool:
    """True, wenn der Hostname der Adresse auf eine gesperrte Adresse aufloest (DNS-Umgehung der Sperrliste)."""
    host = urlsplit(url).hostname
    if not host:
        return True
    try:
        ipaddress.ip_address(host)
        return False  # Literale Adressen prueft is_blocked_camera_url bereits.
    except ValueError:
        pass
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return True
    return any(is_blocked_camera_address(ipaddress.ip_address(info[4][0])) for info in infos)


class ResqioCamera(ResqioEntity, Camera):
    _attr_icon = "mdi:cctv"

    def __init__(self, hub: ResqioHub, slug: str, key: str, slot: str) -> None:
        ResqioEntity.__init__(self, hub, slug, key, translation_key="camera")
        Camera.__init__(self)
        self._slot = slot
        self._last_type: str | None = None

    def _info(self) -> dict[str, Any] | None:
        value = self._raw
        return value if isinstance(value, dict) else None

    @property
    def name(self) -> str:
        info = self._info()
        return str(info["name"]) if info else f"Kamera {self._slot}"

    @property
    def supported_features(self) -> CameraEntityFeature:
        info = self._info()
        return CameraEntityFeature.STREAM if info and info["type"] == "hls" else CameraEntityFeature(0)

    async def stream_source(self) -> str | None:
        info = self._info()
        if (
            not info
            or info["type"] != "hls"
            or is_blocked_camera_url(info["url"])
            or await resolves_to_blocked(info["url"])
        ):
            return None
        return str(info["url"])

    @callback
    def _handle_update(self, slug: str | None, key: str | None) -> None:
        info = self._info()
        kind = info["type"] if info else None
        if kind != self._last_type and hasattr(self, "async_refresh_providers"):
            # Typ (z. B. nach dem Neustart: erst unbekannt, dann HLS) geaendert: Stream-Faehigkeit neu bestimmen.
            self._last_type = kind
            self.hass.async_create_task(self.async_refresh_providers())
        super()._handle_update(slug, key)

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        info = self._info()
        if not info or info["type"] != "mjpeg":
            return None
        if is_blocked_camera_url(info["url"]) or await resolves_to_blocked(info["url"]):
            return None
        session = async_get_clientsession(self.hass)
        try:
            async with asyncio.timeout(FRAME_TIMEOUT_SECONDS):
                # Keine Weiterleitungen: eine Kamera-Adresse darf nicht auf interne Dienste umleiten.
                async with session.get(info["url"], allow_redirects=False) as response:
                    response.raise_for_status()
                    if "image/jpeg" in response.headers.get("Content-Type", ""):
                        data = await response.content.read(MAX_FRAME_BYTES + 1)
                        return data if len(data) <= MAX_FRAME_BYTES else None
                    buffer = bytearray()
                    scanned = 0
                    async for chunk in response.content.iter_chunked(8192):
                        buffer += chunk
                        frame = first_jpeg(buffer, scanned)
                        if frame is not None:
                            return frame
                        scanned = max(0, len(buffer) - 1)
                        if len(buffer) > MAX_FRAME_BYTES:
                            return None
        except (TimeoutError, aiohttp.ClientError):
            return None
        return None


def _build(hub: ResqioHub, slug: str, key: str, kind: Kind, ident: str) -> list[Entity]:
    if kind is Kind.CAMERA:
        return [ResqioCamera(hub, slug, key, ident)]
    return []


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    await async_setup_dynamic(hass, entry, "camera", async_add_entities, _build)

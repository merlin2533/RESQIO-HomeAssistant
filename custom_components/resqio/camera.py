"""Kameras aus dem RESQIO-Alarmmonitor (Datengruppe „Kameras“).

RESQIO veroeffentlicht nur Name, Typ und Adresse; HA ruft den Stream selbst ab. MJPEG liefert
Einzelbilder (erstes JPEG im Stream), HLS wird ueber die Stream-Integration von HA wiedergegeben.
"""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp
from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ResqioEntity, async_setup_dynamic
from .hub import ResqioHub
from .parsing import Kind

FRAME_TIMEOUT_SECONDS = 10
MAX_FRAME_BYTES = 2_000_000
_JPEG_START = b"\xff\xd8"
_JPEG_END = b"\xff\xd9"


def first_jpeg(buffer: bytes) -> bytes | None:
    """Schneidet das erste vollstaendige JPEG aus einem MJPEG-Datenstrom (None = noch unvollstaendig)."""
    start = buffer.find(_JPEG_START)
    if start < 0:
        return None
    end = buffer.find(_JPEG_END, start + 2)
    return buffer[start : end + 2] if end >= 0 else None


class ResqioCamera(ResqioEntity, Camera):
    _attr_icon = "mdi:cctv"

    def __init__(self, hub: ResqioHub, slug: str, key: str, slot: str) -> None:
        ResqioEntity.__init__(self, hub, slug, key, translation_key="camera")
        Camera.__init__(self)
        self._slot = slot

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
        return str(info["url"]) if info and info["type"] == "hls" else None

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        info = self._info()
        if not info or info["type"] != "mjpeg":
            return None
        session = async_get_clientsession(self.hass)
        try:
            async with asyncio.timeout(FRAME_TIMEOUT_SECONDS):
                async with session.get(info["url"]) as response:
                    response.raise_for_status()
                    if "image/jpeg" in response.headers.get("Content-Type", ""):
                        return await response.read()
                    buffer = b""
                    async for chunk in response.content.iter_chunked(8192):
                        buffer += chunk
                        frame = first_jpeg(buffer)
                        if frame is not None:
                            return frame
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

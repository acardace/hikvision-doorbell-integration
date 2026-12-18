"""Data coordinator for Hikvision Doorbell."""
from __future__ import annotations

import asyncio
import logging

import aiohttp
import async_timeout

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DEFAULT_TIMEOUT

_LOGGER = logging.getLogger(__name__)


def _read_file_bytes(path: str) -> bytes:
    """Read file contents synchronously (intended for executor)."""
    with open(path, "rb") as f:
        return f.read()


class HikvisionDoorbellCoordinator:
    """Class to manage communication with the Hikvision Doorbell Server."""

    def __init__(self, hass: HomeAssistant, server_url: str) -> None:
        """Initialize."""
        self.hass = hass
        self.server_url = server_url.rstrip("/")
        self._session = async_get_clientsession(hass)

    async def async_test_connection(self) -> bool:
        """Test connection to server."""
        try:
            async with async_timeout.timeout(DEFAULT_TIMEOUT):
                async with self._session.get(
                    f"{self.server_url}/healthz"
                ) as response:
                    return response.status == 200
        except (asyncio.TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error connecting to server: %s", err)
            raise

    async def async_send_audio_bytes(self, audio_data: bytes) -> bool:
        """Send raw G.711 µ-law audio bytes to doorbell via play-file endpoint.

        The server blocks until playback completes, so the request timeout scales
        with the audio duration (8000 bytes/sec for G.711 µ-law).
        """
        try:
            form_data = aiohttp.FormData()
            form_data.add_field(
                "audio",
                audio_data,
                filename="audio.ulaw",
                content_type="application/octet-stream",
            )

            playback_seconds = len(audio_data) / 8000
            request_timeout = max(DEFAULT_TIMEOUT, playback_seconds + 30)

            async with async_timeout.timeout(request_timeout):
                async with self._session.post(
                    f"{self.server_url}/api/audio/play-file",
                    data=form_data,
                ) as response:
                    if response.status == 200:
                        _LOGGER.info("Audio file sent successfully")
                        return True
                    else:
                        body = await response.text()
                        _LOGGER.error(
                            "Failed to send audio file: %s - %s", response.status, body
                        )
                        return False
        except (asyncio.TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error sending audio file: %s", err)
            return False

    async def async_send_audio_file(self, audio_file_path: str) -> bool:
        """Read an audio file off the event loop and send it via play-file endpoint."""
        try:
            audio_data = await self.hass.async_add_executor_job(
                _read_file_bytes, audio_file_path
            )
        except OSError as err:
            _LOGGER.error("Error reading audio file %s: %s", audio_file_path, err)
            return False

        return await self.async_send_audio_bytes(audio_data)

    async def async_abort_operations(self) -> bool:
        """Abort all active operations (play-file and WebRTC sessions).

        This will:
        - Cancel any ongoing play-file operations
        - Close all WebRTC sessions
        - Release all audio channels on the doorbell
        """
        try:
            async with async_timeout.timeout(DEFAULT_TIMEOUT):
                async with self._session.post(
                    f"{self.server_url}/api/abort"
                ) as response:
                    if response.status == 200:
                        _LOGGER.info("All operations aborted successfully")
                        return True
                    else:
                        body = await response.text()
                        _LOGGER.error(
                            "Failed to abort operations: %s - %s", response.status, body
                        )
                        return False
        except (asyncio.TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error aborting operations: %s", err)
            return False

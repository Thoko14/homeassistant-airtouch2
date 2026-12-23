"""Keep the AirTouch 2 connection alive.

The airtouch2 library (0.9.3) gives up for good when the AirTouch resets a
reconnect attempt, and waits forever when the AirTouch keeps a connection open
without sending anything. In both cases the entities keep their last state and
commands are lost. This module

- treats a reset or any other network error while connecting as "try again";
- closes the previous connection before opening a new one;
- drops the connection when nothing has been received for 10 minutes, so the
  library reconnects (the AirTouch normally sends at least every 5 minutes).
"""
from __future__ import annotations

import asyncio
import logging
import time

from airtouch2.at2 import At2Client

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 20
SILENCE_SECONDS = 600


async def close_writer(writer: asyncio.StreamWriter | None) -> None:
    """Close a connection, ignoring errors from one that is already dead."""
    if writer is None:
        return
    try:
        writer.close()
        await asyncio.wait_for(writer.wait_closed(), timeout=2)
    except (OSError, TimeoutError):
        pass


class ConnectionGuard:
    """Wrap the network client of one At2Client."""

    def __init__(self, client: At2Client) -> None:
        """Install the guard on the client."""
        self._net = client._client
        self._connect = self._net.connect
        self._read_bytes = self._net.read_bytes
        self._last_data = time.monotonic()
        self._net.connect = self._guarded_connect
        self._net.read_bytes = self._guarded_read_bytes

    async def _guarded_connect(self) -> bool:
        await close_writer(self._net._writer)
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT_SECONDS):
                connected = await self._connect()
        except (OSError, TimeoutError) as err:
            _LOGGER.debug("Connecting failed, will retry: %r", err)
            return False
        if connected:
            self._last_data = time.monotonic()
        return connected

    async def _guarded_read_bytes(self, size: int) -> bytes | None:
        data = await self._read_bytes(size)
        if data:
            self._last_data = time.monotonic()
        return data

    def check_silence(self) -> bool:
        """Drop a connection that has been silent for too long."""
        silent = time.monotonic() - self._last_data
        if silent < SILENCE_SECONDS or self._net._writer is None:
            return False
        _LOGGER.warning(
            "No data from the AirTouch for %d seconds, reconnecting", silent
        )
        self._last_data = time.monotonic()
        self._net._writer.close()
        return True

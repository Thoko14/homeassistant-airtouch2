"""Keep the AirTouch 2 connection alive.

The airtouch2 library (0.9.3) gives up for good when the AirTouch resets a
reconnect attempt, and waits forever when the AirTouch keeps a connection open
without sending anything. In both cases the entities keep their last state and
commands are lost. This module

- treats a reset or any other network error while connecting as "try again";
- closes the previous connection before opening a new one;
- drops the connection when nothing has been received for 10 minutes, so the
  library reconnects (the AirTouch normally sends at least every 5 minutes);
- gives the AirTouch 60 seconds to answer instead of the library's 10, which can
  drop a working connection on weak Wi-Fi.
"""
from __future__ import annotations

import asyncio
import logging
import socket
import time

from airtouch2.at2 import At2Client

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 20
SILENCE_SECONDS = 600

# Together 60 seconds without an answer before the connection counts as dead.
KEEPALIVE_IDLE_SECONDS = 30
KEEPALIVE_INTERVAL_SECONDS = 10
KEEPALIVE_COUNT = 3


def relax_keepalive(writer: asyncio.StreamWriter) -> None:
    """Replace the library's 10 second limit on an open connection."""
    sock = writer.get_extra_info("socket")
    if sock is None:
        return
    options = {
        "TCP_KEEPIDLE": KEEPALIVE_IDLE_SECONDS,
        "TCP_KEEPINTVL": KEEPALIVE_INTERVAL_SECONDS,
        "TCP_KEEPCNT": KEEPALIVE_COUNT,
        "TCP_USER_TIMEOUT": 1000
        * (KEEPALIVE_IDLE_SECONDS + KEEPALIVE_INTERVAL_SECONDS * KEEPALIVE_COUNT),
    }
    try:
        for name, value in options.items():
            if hasattr(socket, name):
                sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
    except OSError as err:
        _LOGGER.debug("Could not change the keepalive settings: %r", err)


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
            relax_keepalive(self._net._writer)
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

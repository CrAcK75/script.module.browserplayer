"""Client of the DevTools protocol, with which a browser started by the addon is controlled from this PC.

It speaks only with ``127.0.0.1``, through a small WebSocket client: the browser answers each command with one JSON message.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import struct
from typing import Any

LOCAL_HOST = "127.0.0.1"
# Who asks also waits for the keys of the user meanwhile
TIMEOUT_SECONDS = 1
SWITCHING_PROTOCOLS = b" 101 "
# WebSocket frames (RFC 6455)
TEXT_FRAME = 0x81
OPCODE_MASK = 0x0F
TEXT_OPCODE = 0x1
CLOSE_OPCODE = 0x8
MASKED = 0x80
LENGTH_MASK = 0x7F
LENGTH_16_BITS = 126
LENGTH_64_BITS = 127
MAX_16_BITS_LENGTH = 0xFFFF


class DevToolsError(OSError):
    """The browser refused the connection or a command."""


class PageConnection:
    """Connection to the page shown by a browser. After an error it can no longer be used."""

    def __init__(self, port: int, path: str) -> None:
        """Connect to the browser and to its page.

        Args:
            port: DevTools port of the browser.
            path: Path of the WebSocket of the browser.

        Raises:
            OSError: If the browser does not answer or shows no page yet.
            ValueError: If an answer cannot be read.
        """
        self._last_id = 0
        self._session_id = ""
        self._socket = socket.create_connection((LOCAL_HOST, port), TIMEOUT_SECONDS)
        self._answers = self._socket.makefile("rb")
        try:
            self._shake_hands(port, path)
            self._session_id = self._attach_to_page()
        except (OSError, ValueError):
            self.close()
            raise

    def close(self) -> None:
        """Close the connection; the browser stays open."""
        self._answers.close()
        self._socket.close()

    def call(self, method: str, **parameters: Any) -> dict[str, Any]:
        """Send a command and wait for its answer.

        Args:
            method: Name of the command, for example ``Runtime.evaluate``.
            **parameters: Parameters of the command.

        Returns:
            The result of the command.

        Raises:
            OSError: If the browser refuses the command, does not answer in time or closes the connection.
        """
        self._last_id += 1
        message = {"id": self._last_id, "method": method, "params": parameters}
        if self._session_id:
            message["sessionId"] = self._session_id
        self._send(json.dumps(message).encode("utf-8"))
        while True:
            answer = json.loads(self._receive())
            if answer.get("id") != self._last_id:
                continue  # An event, or the answer to nobody
            if "error" in answer:
                raise DevToolsError(f"{method} refused: {answer['error'].get('message')}")
            return answer.get("result", {})

    def evaluate(self, expression: str) -> Any:
        """Run JavaScript in the page as if the user had asked for it.

        Args:
            expression: Expression whose value can be written in JSON.

        Returns:
            The value, None when the expression fails.

        Raises:
            OSError: If the page does not answer.
        """
        return self.call("Runtime.evaluate", expression=expression, userGesture=True, returnByValue=True).get("result", {}).get("value")

    def _attach_to_page(self) -> str:
        """Return the id of the session with the page of the browser."""
        targets = self.call("Target.getTargets").get("targetInfos", [])
        page_id = next((target["targetId"] for target in targets if target["type"] == "page"), "")
        if not page_id:
            raise DevToolsError("The browser shows no page")
        return self.call("Target.attachToTarget", targetId=page_id, flatten=True)["sessionId"]

    def _shake_hands(self, port: int, path: str) -> None:
        """Turn the HTTP connection into a WebSocket."""
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        lines = (
            f"GET {path} HTTP/1.1",
            f"Host: {LOCAL_HOST}:{port}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {key}",
            "Sec-WebSocket-Version: 13",
        )
        self._socket.sendall("\r\n".join((*lines, "", "")).encode("ascii"))
        status = self._answers.readline()
        if SWITCHING_PROTOCOLS not in status:
            raise DevToolsError("The browser refused the connection")
        while self._answers.readline().strip():
            pass

    def _send(self, data: bytes) -> None:
        """Send a text message, masked as the protocol asks to the clients."""
        if len(data) < LENGTH_16_BITS:
            length = struct.pack(">B", MASKED | len(data))
        elif len(data) <= MAX_16_BITS_LENGTH:
            length = struct.pack(">BH", MASKED | LENGTH_16_BITS, len(data))
        else:
            length = struct.pack(">BQ", MASKED | LENGTH_64_BITS, len(data))
        mask = os.urandom(4)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
        self._socket.sendall(bytes([TEXT_FRAME]) + length + mask + masked)

    def _receive(self) -> bytes:
        """Return the next text message; the browser never divides its messages."""
        while True:
            first, second = self._read(2)
            length = second & LENGTH_MASK
            if length == LENGTH_16_BITS:
                (length,) = struct.unpack(">H", self._read(2))
            elif length == LENGTH_64_BITS:
                (length,) = struct.unpack(">Q", self._read(8))
            data = self._read(length)
            opcode = first & OPCODE_MASK
            if opcode == CLOSE_OPCODE:
                raise DevToolsError("The browser closed the connection")
            if opcode == TEXT_OPCODE:
                return data

    def _read(self, length: int) -> bytes:
        """Read exactly some bytes."""
        data = self._answers.read(length)
        if len(data) != length:
            raise DevToolsError("The browser closed the connection")
        return data

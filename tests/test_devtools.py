"""Tests of the DevTools client against a small server that speaks the protocol of the browser."""

from __future__ import annotations

import io
import json
import socket
import struct
import threading

import pytest

from browserplayer import devtools
from browserplayer.devtools import DevToolsError, PageConnection

PAGE = {"targetId": "P", "type": "page"}
WORKER = {"targetId": "W", "type": "service_worker"}


class FakeBrowser:
    """Accepts one connection and answers the commands."""

    def __init__(self, targets, status="101 Switching Protocols"):
        self.received: list[dict] = []
        self.answers = {"Target.getTargets": {"result": {"targetInfos": targets}}, "Target.attachToTarget": {"result": {"sessionId": "S"}}}
        self.status = status
        self.path = ""
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port = self._server.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        connection, _ = self._server.accept()
        with connection, connection.makefile("rb") as stream:
            self.path = stream.readline().split()[1].decode()
            while stream.readline().strip():
                pass
            connection.sendall(f"HTTP/1.1 {self.status}\r\nUpgrade: websocket\r\n\r\n".encode())
            while True:
                header = stream.read(2)
                if len(header) < 2:
                    return
                assert header[1] & 0x80, "a client must mask its messages"
                length = header[1] & 0x7F
                if length == 126:
                    (length,) = struct.unpack(">H", stream.read(2))
                elif length == 127:
                    (length,) = struct.unpack(">Q", stream.read(8))
                mask = stream.read(4)
                message = json.loads(bytes(byte ^ mask[i % 4] for i, byte in enumerate(stream.read(length))))
                self.received.append(message)
                answer = self.answers.get(message["method"])
                if answer is None:
                    return
                self._send(connection, {"method": "Some.event", "params": {}})
                self._send(connection, {"id": message["id"], **answer})

    @staticmethod
    def _send(connection, message):
        data = json.dumps(message).encode()
        if len(data) < 126:
            header = struct.pack(">BB", 0x81, len(data))
        elif len(data) < 65536:
            header = struct.pack(">BBH", 0x81, 126, len(data))
        else:
            header = struct.pack(">BBQ", 0x81, 127, len(data))
        connection.sendall(header + data)

    def close(self):
        self._server.close()
        self._thread.join(5)


@pytest.fixture
def browser():
    fake = FakeBrowser([WORKER, PAGE])
    yield fake
    fake.close()


@pytest.mark.parametrize("length", [1, 200, 70000])
def test_script_runs_in_the_page_whatever_its_length(browser, length):
    browser.answers["Runtime.evaluate"] = {"result": {"result": {"value": "v" * length}}}
    connection = PageConnection(browser.port, "/devtools/browser/x")

    assert connection.evaluate("e" * length) == "v" * length
    connection.close()

    attach, evaluate = browser.received[1:]
    assert browser.path == "/devtools/browser/x"
    assert attach["params"] == {"targetId": "P", "flatten": True}
    assert (evaluate["sessionId"], evaluate["params"]["expression"]) == ("S", "e" * length)


def test_failed_script_has_no_value(browser):
    browser.answers["Runtime.evaluate"] = {"result": {"result": {"type": "object"}, "exceptionDetails": {}}}
    connection = PageConnection(browser.port, "/x")

    assert connection.evaluate("nothing.here") is None
    connection.close()


def test_refused_command_and_closed_connection_are_errors(browser):
    browser.answers["Page.reload"] = {"error": {"message": "no"}}
    connection = PageConnection(browser.port, "/x")

    with pytest.raises(DevToolsError, match="no"):
        connection.call("Page.reload")
    with pytest.raises(OSError):
        connection.call("Browser.close")
    connection.close()


def test_browser_that_does_not_answer_is_an_error(browser, monkeypatch):
    connection = PageConnection(browser.port, "/x")
    connection._socket.settimeout(0.05)
    monkeypatch.setattr(connection, "_send", lambda data: None)

    with pytest.raises(OSError):
        connection.evaluate("1")
    connection.close()


@pytest.mark.parametrize(("targets", "status"), [([WORKER], "101 Switching Protocols"), ([PAGE], "403 Forbidden")])
def test_connection_without_a_page_is_an_error(targets, status):
    fake = FakeBrowser(targets, status)

    with pytest.raises(DevToolsError):
        PageConnection(fake.port, "/x")
    fake.close()


def test_connection_refused_or_unreadable_leaves_no_socket_open(monkeypatch):
    opened = []

    class FakeSocket:
        def __init__(self):
            self.closed = False
            opened.append(self)

        def makefile(self, mode):
            return io.BytesIO(b"HTTP/1.1 101 Switching Protocols\r\n\r\n" + b"\x81\x01{")

        def sendall(self, data):
            pass

        def close(self):
            self.closed = True

    addresses = []
    monkeypatch.setattr(devtools.socket, "create_connection", lambda address, timeout: (addresses.append(address), FakeSocket())[1])

    with pytest.raises(ValueError, match="Expecting"):
        PageConnection(9222, "/x")

    assert addresses == [("127.0.0.1", 9222)]
    assert opened[0].closed

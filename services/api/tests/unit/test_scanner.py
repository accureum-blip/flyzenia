"""clamd protocol handling, against a fake daemon."""

import asyncio
import struct

import pytest

from app.core import scanner
from app.core.config import get_settings


async def _fake_clamd(reply: bytes) -> tuple[asyncio.Server, int, list[bytes]]:
    received: list[bytes] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        assert await reader.readexactly(10) == b"zINSTREAM\0"
        body = b""
        while True:
            size = struct.unpack("!L", await reader.readexactly(4))[0]
            if size == 0:
                break
            body += await reader.readexactly(size)
        received.append(body)
        writer.write(reply)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1], received


@pytest.fixture
def clamd(monkeypatch):
    def use(port: int) -> None:
        monkeypatch.setattr(get_settings(), "document_scanner", "clamd")
        monkeypatch.setattr(get_settings(), "clamd_port", port)
    return use


async def test_clean_and_infected(clamd):
    server, port, received = await _fake_clamd(b"stream: OK\0")
    clamd(port)
    data = b"x" * (scanner.CHUNK * 2 + 5)
    async with server:
        result = await scanner.scan(data)
    assert result == scanner.ScanResult(engine="clamd", clean=True, scanned=True) and received == [data]

    server, port, _ = await _fake_clamd(b"stream: Win.Test.EICAR_HDB-1 FOUND\0")
    clamd(port)
    async with server:
        result = await scanner.scan(b"anything")
    assert not result.clean and result.signature == "Win.Test.EICAR_HDB-1"


async def test_errors_fail_closed(clamd):
    server, port, _ = await _fake_clamd(b"INSTREAM size limit exceeded. ERROR\0")
    clamd(port)
    async with server:
        with pytest.raises(scanner.ScannerUnavailable):
            await scanner.scan(b"big")
    clamd(1)  # nothing listens there
    with pytest.raises(scanner.ScannerUnavailable):
        await scanner.scan(b"data")


async def test_mock_detects_eicar(monkeypatch):
    monkeypatch.setattr(get_settings(), "document_scanner", "mock")
    assert (await scanner.scan(b"%PDF-1.4 hello")).clean
    assert not (await scanner.scan(b"%PDF-1.4 " + scanner.EICAR)).clean

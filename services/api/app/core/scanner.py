"""Malware scanning for uploaded files.

DOCUMENT_SCANNER selects the engine:
- clamd: stream the bytes to a ClamAV daemon (CLAMD_HOST / CLAMD_PORT) with the INSTREAM command;
- mock: detect the standard EICAR test signature only (local development and tests);
- off: no scanning (documents are recorded as not scanned).
A scanner that cannot be reached fails the upload: files are never stored unscanned when scanning is on.
"""

import asyncio
import struct
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import get_logger

log = get_logger(__name__)

# The industry-standard antivirus test string, joined at runtime so this source file itself is not flagged.
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
CHUNK = 64 * 1024


class ScannerUnavailable(AppError):
    status_code, code, title = 503, "scanner_unavailable", "Files cannot be checked for viruses right now"


class InfectedFile(AppError):
    status_code, code, title = 422, "infected_file", "The file contains malware and was not stored"


@dataclass(frozen=True, slots=True)
class ScanResult:
    engine: str
    clean: bool
    scanned: bool
    signature: str | None = None


async def scan(data: bytes) -> ScanResult:
    s = get_settings()
    if s.document_scanner == "off":
        return ScanResult(engine="off", clean=True, scanned=False)
    if s.document_scanner == "mock":
        found = EICAR in data
        return ScanResult(engine="mock", clean=not found, scanned=True,
                          signature="Eicar-Test-Signature" if found else None)
    return await _clamd(data, s.clamd_host, s.clamd_port)


async def _clamd(data: bytes, host: str, port: int) -> ScanResult:
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=5)
    except (OSError, TimeoutError) as exc:
        log.warning("clamd_unreachable", host=host, port=port, error=str(exc))
        raise ScannerUnavailable() from exc
    try:
        writer.write(b"zINSTREAM\0")
        for i in range(0, len(data), CHUNK):
            chunk = data[i:i + CHUNK]
            writer.write(struct.pack("!L", len(chunk)) + chunk)
        writer.write(struct.pack("!L", 0))
        await writer.drain()
        reply = (await asyncio.wait_for(reader.read(4096), timeout=60)).rstrip(b"\0").decode(errors="replace")
    except (OSError, TimeoutError) as exc:
        log.warning("clamd_failed", error=str(exc))
        raise ScannerUnavailable() from exc
    finally:
        writer.close()
    # "stream: OK" or "stream: <Signature> FOUND"; anything else (e.g. size limit) is an error.
    if reply.endswith("OK"):
        return ScanResult(engine="clamd", clean=True, scanned=True)
    if reply.endswith("FOUND"):
        return ScanResult(engine="clamd", clean=False, scanned=True,
                          signature=reply.split(":", 1)[-1].removesuffix("FOUND").strip())
    log.warning("clamd_error", reply=reply[:200])
    raise ScannerUnavailable()

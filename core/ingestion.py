"""Bounded, incremental decoders for incoming log transports (no socket I/O)."""
from __future__ import annotations

import re
import time
import zlib
from dataclasses import dataclass, field


class FrameError(ValueError):
    """A malformed or oversized message boundary."""


class StreamFramer:
    """Decode newline, RFC 6587 octet-counted, or GELF NUL-delimited streams."""

    def __init__(self, mode: str, limit: int):
        self.mode = mode
        self.limit = limit
        self.buffer = bytearray()
        self.expected: int | None = None

    def feed(self, payload: bytes):
        """Yield complete frames before reporting any subsequent bad frame."""
        self.buffer.extend(payload)
        if self.mode == "auto" and self.buffer:
            # Only auto-detect a numeric byte count followed by a Syslog PRI.
            # Ordinary timestamp/number-prefixed text remains newline framed.
            prefix = re.match(rb"[1-9][0-9]*", self.buffer)
            if prefix:
                end = prefix.end()
                if end == len(self.buffer) and end <= 10:
                    return
                if end < len(self.buffer) and self.buffer[end] == 32 and end <= 10:
                    if end + 1 == len(self.buffer):
                        return
                    if self.buffer[end + 1] == ord("<"):
                        self.mode = "octet-counted"
            if self.mode == "auto":
                self.mode = "newline"
        while self.buffer:
            if self.mode == "octet-counted":
                if self.expected is None:
                    space = self.buffer.find(b" ")
                    if space < 0:
                        if len(self.buffer) > 10 or not self.buffer.isdigit() or self.buffer.startswith(b"0"):
                            raise FrameError("Invalid octet-counted message length.")
                        return
                    prefix = bytes(self.buffer[:space])
                    if len(prefix) > 10 or not prefix.isdigit() or prefix.startswith(b"0"):
                        raise FrameError("Invalid octet-counted message length.")
                    self.expected = int(prefix)
                    if self.expected > self.limit:
                        raise FrameError("TCP message limit exceeded by octet-counted frame.")
                    del self.buffer[:space + 1]
                if len(self.buffer) < self.expected:
                    return
                frame = bytes(self.buffer[:self.expected])
                del self.buffer[:self.expected]
                self.expected = None
                yield frame
            else:
                delimiter = b"\0" if self.mode == "gelf" else b"\n"
                end = self.buffer.find(delimiter)
                if end < 0:
                    if len(self.buffer) > self.limit:
                        raise FrameError("TCP message limit exceeded.")
                    return
                if end > self.limit:
                    raise FrameError("TCP message limit exceeded.")
                frame = bytes(self.buffer[:end])
                del self.buffer[:end + 1]
                yield frame

    def finish(self) -> bytes:
        """Flush legacy unterminated text, never incomplete counted/GELF frames."""
        if self.mode in ("octet-counted", "gelf") and (self.buffer or self.expected is not None):
            raise FrameError("Incomplete framed message discarded.")
        if len(self.buffer) > self.limit:
            raise FrameError("TCP message limit exceeded.")
        return bytes(self.buffer)


def decodeGelf(payload: bytes, limit: int) -> bytes:
    """Accept uncompressed, gzip or zlib GELF without unbounded expansion."""
    if payload.startswith(b"\x1f\x8b"):
        window = 16 + zlib.MAX_WBITS
    elif len(payload) >= 2 and payload[0] & 15 == 8 and int.from_bytes(payload[:2], "big") % 31 == 0:
        window = zlib.MAX_WBITS
    else:
        if len(payload) > limit:
            raise FrameError("GELF message limit exceeded.")
        return payload
    try:
        decoder = zlib.decompressobj(window)
        result = decoder.decompress(payload, limit + 1)
    except zlib.error as exc:
        raise FrameError("Invalid compressed GELF message.") from exc
    if len(result) > limit or decoder.unconsumed_tail:
        raise FrameError("GELF decompressed message limit exceeded.")
    if not decoder.eof or decoder.unused_data:
        raise FrameError("Incomplete or trailing compressed GELF data.")
    return result


@dataclass
class _Chunks:
    count: int
    expires: float
    parts: dict[int, bytes] = field(default_factory=dict)
    size: int = 0


class GelfDatagrams:
    """Reassemble at most 64 GELF messages, expiring incomplete sets after 5 seconds."""

    def __init__(self, limit: int):
        self.limit = limit
        self.pending: dict[tuple, _Chunks] = {}

    def expire(self, now: float) -> int:
        expired = 0
        for key in list(self.pending):
            if self.pending[key].expires <= now:
                del self.pending[key]
                expired += 1
        return expired

    def feed(self, payload: bytes, peer: tuple, now: float | None = None) -> bytes | None:
        now = time.monotonic() if now is None else now
        self.expire(now)
        if not payload.startswith(b"\x1e\x0f"):
            return decodeGelf(payload, self.limit)
        if len(payload) < 12:
            raise FrameError("Invalid GELF chunk header.")
        key = (peer, payload[2:10])
        sequence, count = payload[10:12]
        if not 1 <= count <= 128 or sequence >= count:
            raise FrameError("Invalid GELF chunk sequence/count.")
        if key not in self.pending:
            if len(self.pending) >= 64:
                raise FrameError("GELF pending-message limit reached.")
            self.pending[key] = _Chunks(count, now + 5)
        item = self.pending[key]
        data = payload[12:]
        if count != item.count or (sequence in item.parts and item.parts[sequence] != data):
            del self.pending[key]
            raise FrameError("Conflicting GELF chunks.")
        if sequence not in item.parts:
            item.size += len(data)
            if item.size > self.limit:
                del self.pending[key]
                raise FrameError("GELF assembled message limit exceeded.")
            item.parts[sequence] = data
        if len(item.parts) != count:
            return None
        del self.pending[key]
        return decodeGelf(b"".join(item.parts[index] for index in range(count)), self.limit)


class HttpError(ValueError):
    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(message)


class HttpPost:
    """One bounded HTTP 1.0/1.1 POST per connection; no routing to the filesystem."""

    HEADER_LIMIT = 16384

    def __init__(self, limit: int):
        self.limit = limit
        self.buffer = bytearray()
        self.length: int | None = None
        self.path = ""
        self.content_encoding = "identity"
        self.content_type = ""

    def feed(self, payload: bytes) -> bytes | None:
        self.buffer.extend(payload)
        if self.length is None:
            end = self.buffer.find(b"\r\n\r\n")
            if end < 0:
                if len(self.buffer) > self.HEADER_LIMIT:
                    raise HttpError(431, "HTTP headers too large.")
                return None
            if end > self.HEADER_LIMIT:
                raise HttpError(431, "HTTP headers too large.")
            lines = bytes(self.buffer[:end]).split(b"\r\n")
            del self.buffer[:end + 4]
            request = re.fullmatch(rb"([A-Z]+) ([^\s]+) HTTP/1\.[01]", lines[0])
            if not request:
                raise HttpError(400, "Invalid HTTP request line.")
            method, path = request.groups()
            if method != b"POST":
                raise HttpError(405, "Only HTTP POST is supported.")
            if path not in (b"/logs", b"/gelf"):
                raise HttpError(404, "Unknown HTTP log endpoint.")
            self.path = path.decode("ascii")
            headers = {}
            for line in lines[1:]:
                name, separator, value = line.partition(b":")
                if not separator or not re.fullmatch(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name) or any(b < 32 and b != 9 or b == 127 for b in value):
                    raise HttpError(400, "Invalid HTTP header.")
                name = name.lower()
                if name in headers:
                    raise HttpError(400, "Duplicate HTTP header.")
                headers[name] = value.strip()
            if b"transfer-encoding" in headers:
                raise HttpError(400, "HTTP transfer encoding is unsupported; use Content-Length.")
            if b"expect" in headers:
                raise HttpError(417, "HTTP Expect is unsupported.")
            length = headers.get(b"content-length")
            if length is None:
                raise HttpError(411, "Content-Length required.")
            if not length.isdigit() or len(length) > 10:
                raise HttpError(400, "Invalid HTTP Content-Length.")
            self.length = int(length)
            if self.length > self.limit:
                raise HttpError(413, "HTTP message limit exceeded.")
            if not self.length:
                raise HttpError(400, "Empty log request.")
            encoding = headers.get(b"content-encoding", b"identity").lower()
            if encoding not in (b"identity", b"gzip", b"deflate") or (encoding != b"identity" and self.path != "/gelf"):
                raise HttpError(415, "Unsupported HTTP content encoding.")
            self.content_encoding = encoding.decode("ascii")
            kind = headers.get(b"content-type", b"text/plain").split(b";", 1)[0].strip().lower()
            if kind not in (b"text/plain", b"application/json", b"application/gelf", b"application/octet-stream"):
                raise HttpError(415, "Unsupported HTTP content type.")
            self.content_type = kind.decode("ascii")
        if len(self.buffer) < self.length:
            return None
        if len(self.buffer) != self.length:
            raise HttpError(400, "Unexpected data after HTTP body.")
        return bytes(self.buffer)


def httpResponse(status: int) -> bytes:
    reasons = {202: "Accepted", 400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed",
               411: "Length Required", 413: "Content Too Large", 415: "Unsupported Media Type",
               417: "Expectation Failed", 431: "Request Header Fields Too Large"}
    return f"HTTP/1.1 {status} {reasons[status]}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode("ascii")

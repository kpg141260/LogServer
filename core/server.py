"""Bounded socket reception and file writing outside the GUI thread."""
from __future__ import annotations
__VERSION__ = "0.9.0.24"
# ruff: noqa: RUF100, UP025, UP004, I001, F401

import copy
import logging
import os
import queue
import selectors
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from common.logger import DIAGNOSTIC_LEVELS, MessageFileWriter, RecordingError
from core.config import ApplicationConfig, validate
from core.ingestion import FrameError, GelfDatagrams, HttpError, HttpPost, StreamFramer, decodeGelf, httpResponse
from core.messages import SEVERITIES, levelEvent, parseMessage, passesSeverity


@dataclass
class Client:
    peer: tuple
    kind: str
    framer: StreamFramer | None = None
    request: HttpPost | None = None
    handshaking: bool = False
    response: bytes = b""
    created: float = field(default_factory=time.monotonic)
    last_seen: float = field(default_factory=time.monotonic)

    @property
    def transport(self) -> str:
        return "tcp" if self.kind == "gelf_tcp" else self.kind

    @property
    def event_peer(self) -> tuple:
        return self.peer if self.transport == "tcp" else (self.peer[0], self.peer[1], self.transport)


class LogScope:
    def __init__(self, config: ApplicationConfig):
        validate(config)
        self.config = copy.deepcopy(config)
        self.events = queue.Queue(maxsize=2000)
        self.audit_events = queue.SimpleQueue()
        self._level_changes = queue.SimpleQueue()
        self._level_lock = threading.Lock()
        self._stop = threading.Event()
        self.thread = None
        self.address = None
        self.addresses = {}
        self.failure = ""
        self.failure_level = ""

    def start(self):
        if self.thread is not None and self.thread.is_alive():
            raise RuntimeError("Server is already running.")
        self._stop.clear()
        self.failure = ""
        self.failure_level = ""
        self.address = None
        self.addresses.clear()
        self.thread = threading.Thread(target=self._run, name="LogScope receiver", daemon=True)
        self.thread.start()

    def stop(self):
        with self._level_lock:
            self._stop.set()

    def updateLevels(self, application: str, received: str) -> bool:
        """Queue a level change for the receiver thread, ordered with log writing."""
        if any(level.upper() not in SEVERITIES or level != level.lower() for level in (application, received)):
            raise ValueError("Invalid Syslog severity level.")
        with self._level_lock:
            if self._stop.is_set() or self.thread is None or not self.thread.is_alive():
                return False
            self._level_changes.put((application, received))
            return True

    def _applyLevelChanges(self, writer):
        settings = self.config.logging
        while True:
            try:
                current = self._level_changes.get_nowait()
            except queue.Empty:
                return
            previous = (settings.level, settings.received_level)
            if current != previous:
                event = levelEvent(current, previous)
                writer.write(event)
                settings.level, settings.received_level = current
                self._emit("audit", event)

    def _fail(self, level: str, text: str, *, exc_info: bool = False) -> None:
        self.failure_level = level
        self.failure = text
        self._emit(level, text, exc_info=exc_info)

    def _emit(self, kind, value, *, exc_info=False):
        # A full display queue at shutdown must not discard diagnostics.
        if kind in DIAGNOSTIC_LEVELS:
            logging.getLogger("LogScope").log(DIAGNOSTIC_LEVELS[kind], "%s", value, exc_info=exc_info)
        elif kind in ("connected", "disconnected"):
            logging.getLogger("LogScope").debug("Client %s %s", value, kind)
        elif kind == "started":
            logging.getLogger("LogScope").info("Listening on %s", self.config.socket.endpointSummary())
        elif kind == "stopped" and not self.failure:
            logging.getLogger("LogScope").info("Capture stopped")
        if self._stop.is_set():
            try:
                self.events.put_nowait((kind, value))
            except queue.Full:
                if kind == "audit":
                    self.audit_events.put(value)
            return
        while not self._stop.is_set():
            try:
                self.events.put((kind, value), timeout=0.1)
                return
            except queue.Full:
                continue
        if kind == "audit":
            self.audit_events.put(value)

    def _deliver(self, payload, peer, transport, writer, *, gelf=False, json_object=False) -> bool:
        if not payload:
            return False
        try:
            encoding = "utf-8" if gelf or transport in ("http", "https") else self.config.socket.encoding
            message = parseMessage(payload, peer, transport, encoding, require_gelf=gelf, require_json=json_object)
        except (ValueError, RecursionError, UnicodeError):
            self._emit("warning", f"Invalid log message from {peer[0]} rejected.")
            return False
        if passesSeverity(message.level, self.config.logging.received_level):
            writer.write(message)
            self._emit("message", message)
        return True

    def _tlsContext(self) -> ssl.SSLContext | None:
        settings = self.config.socket
        if not (settings.syslog_tls_port or settings.https_port):
            return None
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        # Only paths explicitly selected in Preferences are used. Never prompt for key passwords.
        context.load_cert_chain(Path(settings.tls_certificate).expanduser(), Path(settings.tls_key).expanduser(), password=lambda: "")
        if settings.tls_client_ca:
            context.load_verify_locations(cafile=Path(settings.tls_client_ca).expanduser())
            context.verify_mode = ssl.CERT_REQUIRED
        return context

    def _listen(self, selector, family, kind, port):
        settings = self.config.socket
        datagram = kind in ("udp", "gelf_udp")
        sock = socket.socket(family, socket.SOCK_DGRAM if datagram else socket.SOCK_STREAM)
        try:
            if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            elif not datagram:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, settings.receive_buffer)
            sock.bind((settings.host, port))
            sock.setblocking(False)
            if not datagram:
                sock.listen(settings.backlog)
            selector.register(sock, selectors.EVENT_READ, kind)
            self.addresses[kind] = sock.getsockname()
            if self.address is None or kind in ("tcp", "udp"):
                self.address = self.addresses[kind]
        except BaseException:
            sock.close()
            raise

    def _accept(self, sock, kind, clients, selector, tls_context):
        settings = self.config.socket
        try:
            conn, peer = sock.accept()
        except BlockingIOError:
            return
        except ConnectionError as exc:
            self._emit("warning", f"Incoming connection failed: {exc}")
            return
        if len(clients) >= settings.max_clients:
            conn.close()
            self._emit("warning", "Client limit reached; connection refused.")
            return
        try:
            conn.setblocking(False)
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, int(settings.keepalive))
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, settings.receive_buffer)
            encrypted = kind in ("tls", "https")
            if encrypted:
                conn = tls_context.wrap_socket(conn, server_side=True, do_handshake_on_connect=False)
            client = Client(peer, kind, handshaking=encrypted)
            if kind in ("http", "https"):
                client.request = HttpPost(settings.max_message_bytes)
            else:
                mode = "gelf" if kind == "gelf_tcp" else "octet-counted" if kind == "tls" else settings.tcp_framing
                client.framer = StreamFramer(mode, settings.max_message_bytes)
            selector.register(conn, selectors.EVENT_READ, "client")
            clients[conn] = client
        except (OSError, ValueError) as exc:
            conn.close()
            self._emit("error", f"Cannot configure client {peer[0]}: {exc}")
            return
        self._emit("connected", client.event_peer)
        self._emit("clients", len(clients))

    def _datagram(self, sock, kind, writer, gelf):
        settings = self.config.socket
        try:
            payload, peer = sock.recvfrom(min(65535, settings.max_message_bytes + (13 if kind == "gelf_udp" else 1)))
        except BlockingIOError:
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) == 10040:
                self._emit("warning", "Oversized UDP datagram rejected.")
                return
            raise
        if kind == "gelf_udp":
            overhead = 12 if payload.startswith(b"\x1e\x0f") else 0
            if len(payload) > settings.max_message_bytes + overhead:
                self._emit("warning", f"Oversized GELF datagram from {peer[0]} rejected.")
                return
            expired = gelf.expire(time.monotonic())
            if expired:
                self._emit("warning", f"{expired} incomplete GELF message(s) expired.")
            try:
                payload = gelf.feed(payload, peer)
            except FrameError as exc:
                self._emit("warning", f"GELF datagram from {peer[0]} rejected: {exc}")
                return
            if payload is not None:
                self._deliver(payload, peer, "udp", writer, gelf=True)
        elif len(payload) > settings.max_message_bytes:
            self._emit("warning", f"Oversized UDP datagram from {peer[0]} rejected.")
        else:
            self._deliver(payload, peer, "udp", writer)

    def _httpRequest(self, sock, client, payload, selector, writer):
        try:
            body = client.request.feed(payload)
            if body is None:
                return
            gelf = client.request.path == "/gelf"
            if gelf:
                if client.request.content_encoding == "gzip" and not body.startswith(b"\x1f\x8b"):
                    raise HttpError(400, "Invalid gzip content.")
                if client.request.content_encoding == "deflate" and not (len(body) >= 2 and body[0] & 15 == 8 and int.from_bytes(body[:2], "big") % 31 == 0):
                    raise HttpError(400, "Invalid deflate content.")
                body = decodeGelf(body, self.config.socket.max_message_bytes)
            delivered = self._deliver(body, client.peer, client.transport, writer, gelf=gelf,
                                      json_object=client.request.content_type == "application/json")
            status = 202 if delivered else 400
        except HttpError as exc:
            self._emit("warning", f"HTTP request from {client.peer[0]} rejected: {exc}")
            status = exc.status
        except FrameError as exc:
            self._emit("warning", f"HTTP GELF request from {client.peer[0]} rejected: {exc}")
            status = 400
        client.response = httpResponse(status)
        selector.modify(sock, selectors.EVENT_WRITE, "client")

    def _service(self, sock, clients, selector, writer):
        client = clients[sock]
        try:
            if client.handshaking:
                try:
                    sock.do_handshake()
                except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
                    raise
                except OSError as exc:
                    self._emit("warning", f"TLS handshake failed for {client.peer[0]}: {exc}")
                    self._disconnect(sock, clients, selector, writer, flush=False)
                    return
                client.handshaking = False
                selector.modify(sock, selectors.EVENT_READ, "client")
            if client.response:
                try:
                    sent = sock.send(client.response)
                except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
                    raise
                except OSError as exc:
                    self._emit("error", f"HTTP response failed for {client.peer[0]}: {exc}")
                    self._disconnect(sock, clients, selector, writer, flush=False)
                    return
                client.response = client.response[sent:]
                if not client.response or not sent:
                    self._disconnect(sock, clients, selector, writer, flush=False)
                return
            while True:
                try:
                    payload = sock.recv(min(self.config.socket.receive_buffer, 65536))
                except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
                    raise
                except OSError as exc:
                    self._emit("warning", f"Client {client.peer[0]} disconnected: {exc}")
                    self._disconnect(sock, clients, selector, writer)
                    return
                if not payload:
                    self._disconnect(sock, clients, selector, writer)
                    return
                client.last_seen = time.monotonic()
                # TLS recv/send may request the opposite readiness direction.
                selector.modify(sock, selectors.EVENT_READ, "client")
                if client.request is not None:
                    self._httpRequest(sock, client, payload, selector, writer)
                    if client.response:
                        return
                else:
                    for frame in client.framer.feed(payload):
                        self._applyLevelChanges(writer)
                        self._deliver(frame, client.peer, client.transport, writer, gelf=client.kind == "gelf_tcp")
                if self._stop.is_set() or not isinstance(sock, ssl.SSLSocket) or not sock.pending():
                    return
        except ssl.SSLWantReadError:
            selector.modify(sock, selectors.EVENT_READ, "client")
        except ssl.SSLWantWriteError:
            selector.modify(sock, selectors.EVENT_WRITE, "client")
        except BlockingIOError:
            return
        except FrameError as exc:
            self._emit("warning", f"{exc} Client {client.peer[0]} closed.")
            self._disconnect(sock, clients, selector, writer, flush=False)
        except (ssl.SSLError, ConnectionError) as exc:
            self._emit("warning", f"Client {client.peer[0]} disconnected: {exc}")
            self._disconnect(sock, clients, selector, writer, flush=not client.handshaking)

    def _run(self):
        settings = self.config.socket
        clients = {}
        writer = None
        selector = None
        try:
            tls_context = self._tlsContext()
            selector = selectors.DefaultSelector()
            writer = MessageFileWriter(self.config.logging)
            family = socket.AF_INET6 if ":" in settings.host else socket.AF_INET
            gelf = GelfDatagrams(settings.max_message_bytes)
            for kind, port in settings.listeners():
                try:
                    self._listen(selector, family, kind, port)
                except OSError as exc:
                    raise OSError(f"Cannot start {kind.upper()} listener on {settings.host}:{port}: {exc}") from exc
            initial = levelEvent((self.config.logging.level, self.config.logging.received_level))
            writer.write(initial)
            self._emit("started", self.address)
            self._emit("audit", initial)
            while not self._stop.is_set():
                self._applyLevelChanges(writer)
                for key, _ in selector.select(0.1):
                    self._applyLevelChanges(writer)
                    if self._stop.is_set():
                        break
                    sock, kind = key.fileobj, key.data
                    if kind in ("udp", "gelf_udp"):
                        self._datagram(sock, kind, writer, gelf)
                    elif kind == "client":
                        self._service(sock, clients, selector, writer)
                    else:
                        self._accept(sock, kind, clients, selector, tls_context)
                now = time.monotonic()
                expired = gelf.expire(now)
                if expired:
                    self._emit("warning", f"{expired} incomplete GELF message(s) expired.")
                for conn, client in list(clients.items()):
                    if (client.handshaking or client.request is not None) and now - client.created > 15:
                        self._emit("warning", f"TLS handshake or HTTP request timed out for {client.peer[0]}.")
                        self._disconnect(conn, clients, selector, writer, flush=False)
                    elif settings.idle_timeout and now - client.last_seen > settings.idle_timeout:
                        self._emit("info", f"Idle client {client.peer[0]} disconnected.")
                        self._disconnect(conn, clients, selector, writer)
            self._applyLevelChanges(writer)
            for conn in list(clients):
                self._disconnect(conn, clients, selector, writer)
        except RecordingError as exc:
            self._fail("alert", str(exc))
        except (OSError, ValueError) as exc:
            self._fail("critical", str(exc))
        except Exception:
            self._fail("critical", "Unexpected receiver failure; see application.log for traceback.", exc_info=True)
        finally:
            if selector is not None:
                for key in list(selector.get_map().values()):
                    key.fileobj.close()
                selector.close()
            if writer is not None:
                try:
                    writer.close()
                except OSError as exc:
                    self._fail("alert", f"Cannot close log files: {exc}")
            self._emit("stopped", None)

    def _disconnect(self, conn, clients, selector, writer, *, flush=True):
        client = clients.pop(conn)
        try:
            if flush and client.framer is not None and not client.handshaking:
                try:
                    payload = client.framer.finish()
                except FrameError as exc:
                    self._emit("warning", f"{exc} Client {client.peer[0]}.")
                else:
                    self._deliver(payload, client.peer, client.transport, writer, gelf=client.kind == "gelf_tcp")
        finally:
            selector.unregister(conn)
            conn.close()
        self._emit("disconnected", client.event_peer)
        self._emit("clients", len(clients))

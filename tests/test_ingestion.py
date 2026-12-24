"""Protocol, preferences and receiver tests using only temporary data."""
import gzip
import os
import selectors
import shutil
import socket
import ssl
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialog

from core.config import ApplicationConfig, ConfigManager, validate
from core.ingestion import FrameError, GelfDatagrams, HttpError, HttpPost, StreamFramer, decodeGelf
from core.log_format import formatFileMessage
from core.messages import parseMessage
from core.server import Client, LogScope
from ui.log_view import logFields
from ui.wrappers.preferences_wrapper import PreferencesDialog


PEER = ("192.0.2.1", 4321)
SYSLOG = b'<30>1 2026-12-19T16:23:45+08:00 router dnsmasq 1234 ID47 [meta x="a\\]b"][more n="2"] query'
GELF = b'{"version":"1.1","host":"router","short_message":"ERROR is part of the text","level":6,"timestamp":0,"_tag":"test"}'


def counted(payload):
    return str(len(payload)).encode() + b" " + payload


def post(body, path=b"/logs", content_type=b"text/plain"):
    return (b"POST " + path + b" HTTP/1.1\r\nHost: localhost\r\nContent-Type: " + content_type
            + b"\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)


def config():
    result = ApplicationConfig()
    result.logging.enabled = False
    return result


def temporary_identity(folder, name):
    cert, key = Path(folder) / f"{name}.pem", Path(folder) / f"{name}.key"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", f"/CN={name}", "-addext", f"subjectAltName=DNS:{name}",
                    "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
    return str(cert), str(key)


class FramingTests(unittest.TestCase):
    def test_octet_counting_split_at_every_byte_and_multiple_records(self):
        other = "<14>hello\n温度".encode()
        wire = counted(SYSLOG) + counted(other)
        for split in range(len(wire) + 1):
            with self.subTest(split=split):
                framer = StreamFramer("auto", 1024)
                self.assertEqual(list(framer.feed(wire[:split])) + list(framer.feed(wire[split:])), [SYSLOG, other])
                self.assertEqual(framer.finish(), b"")

    def test_legacy_numeric_lines_and_partial_text_are_preserved(self):
        framer = StreamFramer("auto", 256)
        self.assertEqual(list(framer.feed(b"2026")), [])
        self.assertEqual(list(framer.feed(b"-12-19 INFO test\n123 ordinary text\nlast")), [b"2026-12-19 INFO test", b"123 ordinary text"])
        self.assertEqual(framer.finish(), b"last")
        framer = StreamFramer("newline", 256)
        self.assertEqual(list(framer.feed(b"10 <not-syslog>\n")), [b"10 <not-syslog>"])

    def test_auto_framing_requires_a_complete_syslog_priority(self):
        for marker in (b"<not-syslog>", b"<>", b"<192>", b"<1234>", b"<12x>"):
            line = b"10 " + marker + b" ordinary text"
            wire = line + b"\nnext\n"
            for split in range(len(wire) + 1):
                with self.subTest(marker=marker, split=split):
                    framer = StreamFramer("auto", 256)
                    frames = list(framer.feed(wire[:split])) + list(framer.feed(wire[split:]))
                    self.assertEqual(frames, [line, b"next"])
                    self.assertEqual(framer.finish(), b"")

    def test_auto_framing_waits_for_split_priority_and_discards_truncation(self):
        for payload in (b"<0>one", b"<191>two"):
            framer = StreamFramer("auto", 256)
            frames = []
            for byte in counted(payload):
                frames.extend(framer.feed(bytes([byte])))
            self.assertEqual(frames, [payload])
        for prefix in (b"12 <", b"12 <1", b"12 <19", b"12 <191", b"12 <191>"):
            framer = StreamFramer("auto", 256)
            self.assertEqual(list(framer.feed(prefix)), [])
            with self.assertRaises(FrameError):
                framer.finish()

    def test_incomplete_counted_and_nul_frames_are_never_delivered(self):
        for mode, data in (("octet-counted", b"5 ab"), ("octet-counted", b"5 "), ("gelf", GELF)):
            with self.subTest(mode=mode, data=data):
                decoder = StreamFramer(mode, 256)
                self.assertEqual(list(decoder.feed(data)), [])
                with self.assertRaises(FrameError):
                    decoder.finish()

    def test_invalid_and_oversized_counts_and_lines(self):
        for mode, data in (("octet-counted", b"0 "), ("octet-counted", b"12x "), ("octet-counted", b"99999999999 "),
                           ("octet-counted", b"257 "), ("newline", b"x" * 257), ("gelf", b"x" * 257 + b"\0")):
            with self.subTest(mode=mode, data=data[:16]), self.assertRaises(FrameError):
                list(StreamFramer(mode, 256).feed(data))

    def test_prior_valid_frame_is_yielded_before_invalid_frame(self):
        frames = StreamFramer("octet-counted", 256).feed(b"2 ok999 ")
        self.assertEqual(next(frames), b"ok")
        with self.assertRaises(FrameError):
            next(frames)

    def test_gelf_tcp_nul_delimiters(self):
        framer = StreamFramer("gelf", 256)
        self.assertEqual(list(framer.feed(GELF[:8])), [])
        self.assertEqual(list(framer.feed(GELF[8:] + b"\0" + GELF + b"\0")), [GELF, GELF])


class MessageTests(unittest.TestCase):
    def test_rfc3164_metadata_and_preserved_text(self):
        data = b"<30>Feb  9 16:23:45 router dnsmasq[1234]: query"
        message = parseMessage(data, PEER, "udp", "utf-8")
        self.assertEqual((message.message_format, message.facility, message.hostname, message.application, message.process_id, message.level),
                         ("rfc3164", 3, "router", "dnsmasq", "1234", "INFO"))
        self.assertEqual(message.origin_timestamp, "Feb  9 16:23:45")
        self.assertEqual(message.raw, data.decode())
        self.assertEqual(formatFileMessage(message, config().logging), "192.0.2.1 INFO - " + data.decode())
        self.assertEqual(logFields(formatFileMessage(message, config().logging))["device"], "router")

    def test_rfc5424_metadata_and_timestamp(self):
        message = parseMessage(SYSLOG, PEER, "tls", "utf-8")
        self.assertEqual(message.message_format, "rfc5424")
        self.assertEqual((message.facility, message.device, message.application, message.process_id, message.message_id), (3, "router", "dnsmasq", "1234", "ID47"))
        self.assertEqual(message.structured_data, '[meta x="a\\]b"][more n="2"]')
        settings = config().logging
        settings.add_device_protocol = True
        text = formatFileMessage(message, settings)
        self.assertTrue(text.startswith("2026-12-19T16:23:45.000+08:00 DTS 192.0.2.1 TLS INFO - "))
        self.assertEqual(logFields(text)["protocol"], "TLS")
        self.assertEqual(logFields(text)["device"], "router")

    def test_syslog_nil_values_and_malformed_headers_preserve_messages(self):
        nil = parseMessage(b"<165>1 - - - - - -", PEER, "tcp", "utf-8")
        self.assertEqual((nil.message_format, nil.facility, nil.hostname, nil.origin_timestamp), ("rfc5424", 20, "", ""))
        for raw in (b"<165>1 not-time host app - - - msg", b"<165>1 - host app - - [bad x=bad] msg", b"<165>Feb 30 12:00:00 host app: text"):
            message = parseMessage(raw, PEER, "tcp", "utf-8")
            self.assertEqual(message.message_format, "syslog")
            self.assertEqual(message.raw, raw.decode())

    def test_gelf_severity_metadata_timestamp_and_extra_fields(self):
        message = parseMessage(GELF, PEER, "https", "utf-8", require_gelf=True)
        self.assertEqual((message.message_format, message.level, message.device, message.origin_timestamp), ("gelf", "INFO", "router", "1970-01-01T00:00:00.000+00:00"))
        self.assertIn('"_tag": "test"', message.text)
        settings = config().logging
        settings.add_device_protocol = True
        text = formatFileMessage(message, settings)
        self.assertEqual(logFields(text)["protocol"], "HTTPS")
        self.assertEqual(logFields(text)["device"], "router")
        self.assertIn(" INFO - ", text)

    def test_required_gelf_and_json_reject_malformed_payloads(self):
        for payload in (b"broken", b"{}", b'{"version":"1.1","host":"r","short_message":"x","level":true}',
                        b'{"version":"1.1","host":"r","short_message":"x","timestamp":NaN}', GELF.replace(b"router", b"\xff")):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                parseMessage(payload, PEER, "udp", "utf-8", require_gelf=True)
        with self.assertRaises(ValueError):
            parseMessage(b"[]", PEER, "http", "utf-8", require_json=True)
        self.assertEqual(parseMessage(b"{broken", PEER, "tcp", "utf-8").text, "{broken")


class GelfTests(unittest.TestCase):
    def test_compressed_and_uncompressed_datagrams(self):
        for data in (GELF, gzip.compress(GELF), zlib.compress(GELF)):
            self.assertEqual(GelfDatagrams(256).feed(data, PEER), GELF)

    def test_chunk_reassembly_out_of_order_duplicate_and_peer_isolation(self):
        decoder = GelfDatagrams(256)
        data = gzip.compress(GELF)
        prefix = b"\x1e\x0fabcdefgh"
        first, last = prefix + b"\x00\x02" + data[:8], prefix + b"\x01\x02" + data[8:]
        self.assertIsNone(decoder.feed(last, PEER, 0))
        self.assertIsNone(decoder.feed(last, PEER, 1))
        self.assertIsNone(decoder.feed(first, ("192.0.2.2", 4321), 1))
        self.assertEqual(decoder.feed(first, PEER, 2), GELF)
        self.assertEqual(decoder.feed(last, ("192.0.2.2", 4321), 2), GELF)

    def test_chunk_expiration_conflicts_and_limits(self):
        decoder = GelfDatagrams(256)
        prefix = b"\x1e\x0fabcdefgh"
        self.assertIsNone(decoder.feed(prefix + b"\x00\x02a", PEER, 0))
        decoder.expire(5)
        self.assertFalse(decoder.pending)
        self.assertIsNone(decoder.feed(prefix + b"\x00\x02a", PEER, 6))
        with self.assertRaises(FrameError):
            decoder.feed(prefix + b"\x00\x02b", PEER, 7)
        self.assertFalse(decoder.pending)
        for data in (prefix + b"\x02\x02x", prefix + b"\x00\x00x", b"\x1e\x0f"):
            with self.assertRaises(FrameError):
                decoder.feed(data, PEER, 8)
        self.assertIsNone(decoder.feed(prefix + b"\x00\x02" + b"a" * 200, PEER, 8))
        with self.assertRaises(FrameError):
            decoder.feed(prefix + b"\x01\x02" + b"a" * 100, PEER, 9)

    def test_decompression_rejects_bombs_truncation_and_trailing_data(self):
        for data in (gzip.compress(b"x" * 1000), gzip.compress(GELF)[:-1], zlib.compress(GELF) + b"trailing"):
            with self.assertRaises(FrameError):
                decodeGelf(data, 256)


class HttpTests(unittest.TestCase):
    def test_fragmented_http_request_all_split_points(self):
        wire = post(GELF, b"/gelf", b"application/json")
        for split in range(len(wire)):
            http = HttpPost(256)
            self.assertIsNone(http.feed(wire[:split]))
            self.assertEqual(http.feed(wire[split:]), GELF)
            self.assertEqual(http.path, "/gelf")

    def test_rejects_invalid_requests(self):
        cases = ((b"GET /logs HTTP/1.1\r\n\r\n", 405), (post(b"a", b"/other"), 404),
                 (b"POST /logs HTTP/1.1\r\n\r\n", 411), (post(b"a" * 257), 413),
                 (post(b"a") + b"trailing", 400), (post(b"a").replace(b"Content-Length: 1", b"Content-Length: 1\r\nContent-Length: 1"), 400),
                 (post(b"a").replace(b"Host:", b"Transfer-Encoding: chunked\r\nHost:"), 400),
                 (post(b"a").replace(b"Host:", b"Expect: 100-continue\r\nHost:"), 417),
                 (b"x" * (HttpPost.HEADER_LIMIT + 1), 431))
        for data, status in cases:
            with self.subTest(status=status), self.assertRaises(HttpError) as caught:
                HttpPost(256).feed(data)
            self.assertEqual(caught.exception.status, status)


class ReceiverTests(unittest.TestCase):
    def test_service_receives_frames_with_mocked_socket_and_writer(self):
        server = LogScope(config())
        sock, selector, writer = Mock(), Mock(), Mock()
        client = Client(PEER, "tcp", framer=StreamFramer("auto", 1024))
        clients = {sock: client}
        sock.recv.side_effect = [counted(SYSLOG)[:8], counted(SYSLOG)[8:], b""]
        for _ in range(3):
            server._service(sock, clients, selector, writer)
        self.assertEqual(writer.write.call_count, 1)
        self.assertEqual(writer.write.call_args.args[0].hostname, "router")
        self.assertFalse(clients)
        sock.close.assert_called_once()

    def test_http_response_and_event_delivery_after_persistence(self):
        for path, body, code in ((b"/logs", b'{"message":"test"}', 202), (b"/gelf", GELF, 202), (b"/gelf", b"bad", 400)):
            with self.subTest(path=path, code=code):
                server = LogScope(config())
                sock, selector, writer = Mock(), Mock(), Mock()
                client = Client(PEER, "http", request=HttpPost(256))
                clients = {sock: client}
                sock.recv.return_value = post(body, path, b"application/json")
                server._service(sock, clients, selector, writer)
                self.assertIn(str(code).encode(), client.response)
                self.assertEqual(writer.write.call_count, int(code == 202))
                if code == 202:
                    event, message = server.events.get_nowait()
                    self.assertEqual((event, message.transport), ("message", "http"))
                sock.send.return_value = len(client.response)
                server._service(sock, clients, selector, writer)
                self.assertFalse(clients)

    def test_write_failure_is_not_mistaken_for_bad_client(self):
        server = LogScope(config())
        sock, selector, writer = Mock(), Mock(), Mock()
        clients = {sock: Client(PEER, "http", request=HttpPost(256))}
        sock.recv.return_value = post(b"test")
        writer.write.side_effect = OSError("disk full")
        with self.assertRaisesRegex(OSError, "disk full"):
            server._service(sock, clients, selector, writer)
        self.assertFalse(clients[sock].response)

    def test_tls_readiness_and_no_incomplete_frame_delivery(self):
        server = LogScope(config())
        sock, selector, writer = Mock(), Mock(), Mock()
        clients = {sock: Client(PEER, "tls", framer=StreamFramer("octet-counted", 256), handshaking=True)}
        sock.do_handshake.side_effect = [ssl.SSLWantWriteError(), None]
        sock.recv.side_effect = [b"20 partial", b""]
        server._service(sock, clients, selector, writer)
        selector.modify.assert_called_with(sock, selectors.EVENT_WRITE, "client")
        server._service(sock, clients, selector, writer)
        server._service(sock, clients, selector, writer)
        writer.write.assert_not_called()
        self.assertFalse(clients)

    def test_datagram_gelf_passes_message_and_rejects_invalid(self):
        server = LogScope(config())
        sock, writer = Mock(), Mock()
        sock.recvfrom.side_effect = [(gzip.compress(GELF), PEER), (b"bad", PEER)]
        decoder = GelfDatagrams(256)
        server._datagram(sock, "gelf_udp", writer, decoder)
        server._datagram(sock, "gelf_udp", writer, decoder)
        self.assertEqual(writer.write.call_count, 1)
        self.assertEqual(writer.write.call_args.args[0].hostname, "router")


class PreferencesTests(unittest.TestCase):
    def test_legacy_defaults_and_optional_listener_validation(self):
        settings = config()
        self.assertEqual(settings.socket.listeners(), [("tcp", 5514)])
        settings.socket.protocol = "disabled"
        with self.assertRaises(ValueError):
            validate(settings)
        settings.socket.gelf_port = 12201
        validate(settings)
        self.assertEqual(settings.socket.listeners(), [("gelf_tcp", 12201), ("gelf_udp", 12201)])
        settings.socket.protocol = "tcp"
        settings.socket.gelf_port = 0
        for key, value in (("tcp_framing", "bad"), ("gelf_port", 65536), ("gelf_port", settings.socket.port), ("syslog_tls_port", 6514)):
            draft = config()
            setattr(draft.socket, key, value)
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate(draft)
        settings.socket.protocol = "both"
        settings.socket.gelf_port = 12201
        settings.socket.http_port = 8080
        validate(settings)
        self.assertEqual(settings.socket.listeners(), [("tcp", 5514), ("udp", 5514), ("gelf_tcp", 12201), ("gelf_udp", 12201), ("http", 8080)])

    def test_preferences_round_trip_and_cancel(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "preferences.toml"
            manager = ConfigManager(file)
            manager.config.logging.enabled = False
            dialog = PreferencesDialog(manager)
            dialog.gelf_port.setValue(12201)
            dialog.http_port.setValue(8080)
            dialog.tcp_framing.setCurrentIndex(dialog.tcp_framing.findData("newline"))
            dialog.accept()
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            loaded = ConfigManager(file)
            self.assertEqual(loaded.config.socket.gelf_port, 12201)
            self.assertEqual(loaded.config.socket.http_port, 8080)
            self.assertEqual(loaded.config.socket.tcp_framing, "newline")
            dialog = PreferencesDialog(loaded)
            dialog.http_port.setValue(9999)
            dialog.reject()
            self.assertEqual(loaded.config.socket.http_port, 8080)

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL CLI unavailable for temporary test certificates")
    def test_tls_context_encrypted_round_trip_in_memory(self):
        with tempfile.TemporaryDirectory() as folder:
            cert, key = temporary_identity(folder, "localhost")
            settings = config()
            settings.socket.syslog_tls_port = 6514
            settings.socket.tls_certificate, settings.socket.tls_key = cert, key
            server_context = LogScope(settings)._tlsContext()
            client_context = ssl.create_default_context(cafile=cert)
            s_in, s_out, c_in, c_out = (ssl.MemoryBIO() for _ in range(4))
            server = server_context.wrap_bio(s_in, s_out, server_side=True)
            client = client_context.wrap_bio(c_in, c_out, server_hostname="localhost")
            completed = set()
            for _ in range(20):
                for endpoint, output, incoming in ((client, c_out, s_in), (server, s_out, c_in)):
                    if endpoint not in completed:
                        try:
                            endpoint.do_handshake()
                            completed.add(endpoint)
                        except ssl.SSLWantReadError:
                            pass
                    if output.pending:
                        incoming.write(output.read())
                if len(completed) == 2:
                    break
            self.assertEqual(len(completed), 2)
            client.write(counted(SYSLOG))
            ciphertext = c_out.read()
            self.assertNotIn(SYSLOG, ciphertext)
            s_in.write(ciphertext)
            self.assertEqual(list(StreamFramer("octet-counted", 1024).feed(server.read())), [SYSLOG])


class LoopbackTests(unittest.TestCase):
    """Requires real socket privileges; run on the target host, not outside the sandbox."""

    def test_tcp_udp_gelf_and_http_concurrent_listeners(self):
        def free_port():
            with socket.socket() as reserve:
                reserve.bind(("127.0.0.1", 0))
                return reserve.getsockname()[1]
        settings = config()
        ports = set()
        while len(ports) < 3:
            ports.add(free_port())
        settings.socket.port, settings.socket.gelf_port, settings.socket.http_port = sorted(ports)
        settings.socket.protocol = "both"
        server = LogScope(settings)
        server.start()
        try:
            kind, data = server.events.get(timeout=3)
            self.assertEqual(kind, "started", data)
            with socket.create_connection(server.addresses["tcp"], timeout=2) as client:
                client.sendall(counted(SYSLOG))
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
                client.sendto(b"INFO legacy", server.addresses["udp"])
                client.sendto(gzip.compress(GELF), server.addresses["gelf_udp"])
            with socket.create_connection(server.addresses["gelf_tcp"], timeout=2) as client:
                client.sendall(GELF + b"\0")
            with socket.create_connection(server.addresses["http"], timeout=2) as client:
                client.sendall(post(GELF, b"/gelf", b"application/json"))
                self.assertIn(b"202 Accepted", client.recv(4096))
            messages = []
            while len(messages) < 5:
                kind, value = server.events.get(timeout=3)
                if kind == "message":
                    messages.append(value)
            self.assertEqual({message.message_format for message in messages}, {"plain", "rfc5424", "gelf"})
            self.assertEqual(len([message for message in messages if message.message_format == "gelf"]), 3)
        finally:
            server.stop()
            server.thread.join(3)
            self.assertFalse(server.thread.is_alive())

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL CLI unavailable for temporary test certificates")
    def test_tls_and_https_only_live_listeners(self):
        self._check_tls_listeners(require_client=False)

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL CLI unavailable for temporary test certificates")
    def test_tls_and_https_require_trusted_client_when_ca_configured(self):
        self._check_tls_listeners(require_client=True)

    def _check_tls_listeners(self, require_client):
        with tempfile.TemporaryDirectory() as folder:
            cert, key = temporary_identity(folder, "localhost")
            settings = config()
            settings.socket.protocol = "disabled"
            with socket.socket() as first, socket.socket() as second:
                first.bind(("127.0.0.1", 0))
                second.bind(("127.0.0.1", 0))
                settings.socket.syslog_tls_port = first.getsockname()[1]
                settings.socket.https_port = second.getsockname()[1]
            settings.socket.tls_certificate, settings.socket.tls_key = cert, key
            context = ssl.create_default_context(cafile=cert)
            if require_client:
                trusted = temporary_identity(folder, "trusted")
                settings.socket.tls_client_ca = trusted[0]
                context.load_cert_chain(*trusted)
            server = LogScope(settings)
            server.start()
            try:
                kind, value = server.events.get(timeout=3)
                self.assertEqual(kind, "started", value)
                self.assertEqual(set(server.addresses), {"tls", "https"})
                self.assertEqual({address[0] for address in server.addresses.values()}, {"127.0.0.1"})
                if require_client:
                    untrusted = temporary_identity(folder, "untrusted")
                    for identity in (None, untrusted):
                        rejected = ssl.create_default_context(cafile=cert)
                        if identity:
                            rejected.load_cert_chain(*identity)
                        for transport in ("tls", "https"):
                            with self.subTest(transport=transport, certificate=bool(identity)):
                                self._check_rejected_client(server, transport, rejected)
                with socket.create_connection(server.addresses["tls"], timeout=3) as raw:
                    with context.wrap_socket(raw, server_hostname="localhost") as client:
                        client.sendall(counted(SYSLOG))
                with socket.create_connection(server.addresses["https"], timeout=3) as raw:
                    with context.wrap_socket(raw, server_hostname="localhost") as client:
                        client.sendall(post(GELF, b"/gelf", b"application/json"))
                        response = b""
                        while b"\r\n\r\n" not in response:
                            part = client.recv(4096)
                            if not part:
                                break
                            response += part
                        self.assertIn(b"202 Accepted", response)
                messages = []
                while len(messages) < 2:
                    kind, value = server.events.get(timeout=3)
                    if kind == "message":
                        messages.append(value)
                self.assertEqual({message.transport for message in messages}, {"tls", "https"})
                self.assertEqual({message.message_format for message in messages}, {"rfc5424", "gelf"})
            finally:
                server.stop()
                server.thread.join(3)
                self.assertFalse(server.thread.is_alive())

    def _check_rejected_client(self, server, transport, context):
        with socket.create_connection(server.addresses[transport], timeout=3) as raw:
            with self.assertRaises((ssl.SSLError, ConnectionError)):
                with context.wrap_socket(raw, server_hostname="localhost") as client:
                    # TLS 1.3 can deliver the rejection on the first read.
                    client.sendall(counted(SYSLOG) if transport == "tls" else post(SYSLOG))
                    client.recv(1)
        warnings = []
        while True:
            kind, value = server.events.get(timeout=3)
            self.assertNotIn(kind, ("message", "error", "critical", "alert", "emergency", "stopped"), value)
            if kind == "warning":
                warnings.append(value)
            if kind == "disconnected":
                break
        self.assertEqual(len(warnings), 1)
        self.assertIn("TLS handshake failed", warnings[0])


if __name__ == "__main__":
    unittest.main()

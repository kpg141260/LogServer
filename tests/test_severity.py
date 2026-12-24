"""Independent Syslog severity thresholds and trusted level-change audit records."""
import json
import logging
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialog

from common.logger import DIAGNOSTIC_LEVELS, ErrorLogger, MessageFileWriter, setDiagnosticLevel
from core.config import ApplicationConfig, ConfigManager, validate
from core.log_format import formatFileMessage
from core.messages import LEVEL_EVENT_PREFIX, SEVERITIES, levelEvent, parseMessage, passesSeverity
from core.runtime import ApplicationSetup
from core.server import LogScope
from core.startup import StartupPaths
from ui.log_view import LogView, logFields
from ui.main_window import MainWindow
from ui.wrappers.preferences_wrapper import PreferencesDialog


APP = QApplication.instance() or QApplication([])
PEER = ("192.0.2.1", 12345)


class SeverityTests(unittest.TestCase):
    def test_diagnostics_survive_full_ui_queue_at_shutdown(self):
        config = ApplicationConfig()
        config.logging.enabled = False
        server = LogScope(config)
        while not server.events.full():
            server.events.put_nowait(("clients", 0))
        server.stop()
        with self.assertLogs("LogScope", level="DEBUG") as captured:
            server._emit("warning", "packet rejected")
            server._emit("info", "idle timeout")
            server._emit("error", "response failed")
        self.assertEqual([item.levelname for item in captured.records], ["WARNING", "INFO", "ERROR"])

    def test_unexpected_receiver_failure_has_one_critical_traceback(self):
        config = ApplicationConfig()
        config.logging.enabled = False
        server = LogScope(config)
        with patch("core.server.selectors.DefaultSelector", side_effect=RuntimeError("selector failed")), \
                self.assertLogs("LogScope", level="DEBUG") as captured:
            server.start()
            server.thread.join(3)
        self.assertFalse(server.thread.is_alive())
        self.assertEqual([r.levelname for r in captured.records], ["CRITICAL"])
        self.assertIn("RuntimeError: selector failed", captured.output[0])
        self.assertEqual(server.events.get_nowait(), ("critical", server.failure))

    def test_received_log_records_keep_wire_severity_and_audit_notice(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = ApplicationConfig().logging
            settings.directory = folder
            writer = MessageFileWriter(settings)
            try:
                handler = writer.handlers[settings.summary_file]
                handler.setFormatter(logging.Formatter("%(levelname)s"))
                for code in range(8):
                    writer.write(parseMessage(f"<{184 + code}>event".encode(), PEER, "udp", "utf-8"))
                writer.write(levelEvent(("info", "debug")))
            finally:
                writer.close()
            levels = (Path(folder) / settings.summary_file).read_text(encoding="utf-8").splitlines()
            self.assertEqual(levels, [*SEVERITIES, "NOTICE"])

    def test_all_server_notice_levels_match_reopened_application_log(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            paths = StartupPaths(root / "data", root / "config", root / "state.json")
            manager = ConfigManager(paths.configPath())
            manager.config.general.persist = False
            manager.config.logging.level = "debug"
            logger = logging.getLogger("LogScope")
            self.addCleanup(logger.setLevel, logger.level)
            self.addCleanup(setattr, logger, "propagate", logger.propagate)
            diagnostic = ErrorLogger(manager.config, root)
            window = MainWindow(ApplicationSetup(manager, paths))
            try:
                for level in SEVERITIES:
                    window._notice(level, f"sample {level}")
                lines = (root / "application.log").read_text(encoding="utf-8").splitlines()
                self.assertEqual([line.split(" - ")[1] for line in lines], list(SEVERITIES))
                self.assertEqual([logFields(line)["severity"] for line in lines], list(SEVERITIES))
                self.assertEqual(window.error.text(), "sample WARNING")
                self.assertEqual([logFields(line)["severity"] for line in window.log.toPlainText().splitlines()],
                                 list(SEVERITIES))
            finally:
                window.close()
                diagnostic.shutdown()

    def test_explicit_json_severity_and_syslog_keywords_override_message_text(self):
        for code, keyword in enumerate(("emerg", "alert", "crit", "err", "warn", "notice", "info", "debug")):
            for value in (code, str(code), keyword):
                with self.subTest(value=value):
                    raw = json.dumps({"message": "ERROR in payload", "severity": value}).encode()
                    message = parseMessage(raw, PEER, "tcp", "utf-8")
                    self.assertEqual(message.level, SEVERITIES[code])
                    self.assertEqual(logFields(formatFileMessage(message, ApplicationConfig().logging))["severity"],
                                     SEVERITIES[code])
            plain = f"[{keyword}] test"
            self.assertEqual(parseMessage(plain.encode(), PEER, "tcp", "utf-8").level, SEVERITIES[code])
            self.assertEqual(logFields(plain)["severity"], SEVERITIES[code])
        for value in (True, False, 8, -1, 1.0, "10"):
            raw = json.dumps({"level": value, "message": "test"}).encode()
            self.assertEqual(parseMessage(raw, PEER, "tcp", "utf-8").level, "INFO")
        self.assertEqual(parseMessage(b'{"device":"alert","message":"ready"}', PEER, "tcp", "utf-8").level, "INFO")

    def test_invalid_window_geometry_is_one_recoverable_warning(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            paths = StartupPaths(root / "data", root / "config", root / "state.json")
            paths.state_file.write_text('{"version":1,"geometry":""}', encoding="utf-8")
            manager = ConfigManager(paths.configPath())
            with self.assertLogs("LogScope", level="WARNING") as captured:
                window = MainWindow(ApplicationSetup(manager, paths))
            window.close()
            self.assertEqual([record.levelname for record in captured.records], ["WARNING"])
            self.assertIn("Cannot restore window state", captured.output[0])

    def test_every_syslog_severity_minimum_and_diagnostic_mapping(self):
        logger = logging.getLogger("test-syslog-levels")
        for index, minimum in enumerate(SEVERITIES):
            config = ApplicationConfig()
            config.logging.enabled = False
            config.logging.level = config.logging.received_level = minimum.lower()
            validate(config)
            setDiagnosticLevel(logger, minimum.lower())
            self.assertEqual(logging.getLevelName(logger.level), minimum)
            server = LogScope(config)
            writer = Mock()
            for level_index, level in enumerate(SEVERITIES):
                self.assertEqual(passesSeverity(level, minimum), level_index <= index)
                self.assertEqual(logger.isEnabledFor(DIAGNOSTIC_LEVELS[level.lower()]), level_index <= index)
                server._deliver(f"<{level_index}>event".encode(), PEER, "udp", writer)
            self.assertEqual(writer.write.call_count, index + 1)
            self.assertEqual([server.events.get_nowait()[1].level for _ in range(index + 1)], list(SEVERITIES[:index + 1]))
            self.assertTrue(server.events.empty())

    def test_aliases_normalised_and_nonstandard_settings_rejected(self):
        for label, expected in (("WARN", "WARNING"), ("FATAL", "CRITICAL"), ("TRACE", "INFO")):
            self.assertEqual(parseMessage(f"{label} event".encode(), PEER, "tcp", "utf-8").level, expected)
        for field in ("level", "received_level"):
            config = ApplicationConfig()
            config.logging.enabled = False
            setattr(config.logging, field, "fatal")
            with self.assertRaises(ValueError):
                validate(config)

    def test_json_explicit_severity_is_authoritative_in_saved_output(self):
        message = parseMessage(b'{"level":"info","message":"ERROR mentioned in data"}', PEER, "udp", "utf-8")
        self.assertEqual(message.level, "INFO")
        self.assertIn(" INFO - ERROR mentioned in data", formatFileMessage(message, ApplicationConfig().logging))

    def test_threshold_changes_audited_before_applying_to_new_events(self):
        config = ApplicationConfig()
        config.logging.enabled = False
        server = LogScope(config)
        server.thread = Mock()
        server.thread.is_alive.return_value = True
        writer = Mock()
        self.assertTrue(server.updateLevels("alert", "error"))
        self.assertTrue(server.updateLevels("emergency", "emergency"))
        server._applyLevelChanges(writer)
        audits = [server.events.get_nowait()[1] for _ in range(2)]
        self.assertTrue(all(event.audit and event.level == "NOTICE" for event in audits))
        self.assertIn("DEBUG -> ERROR", audits[0].text)
        self.assertIn("ERROR -> EMERGENCY", audits[1].text)
        server._deliver(b"INFO silently discarded", PEER, "tcp", writer)
        server._deliver(b"<0>emergency admitted", PEER, "tcp", writer)
        self.assertEqual(writer.write.call_count, 3)
        self.assertEqual(server.events.get_nowait()[1].level, "EMERGENCY")
        self.assertTrue(server.events.empty())

    def test_receiver_start_live_change_and_shutdown_with_mocked_listener(self):
        with tempfile.TemporaryDirectory() as folder:
            config = ApplicationConfig()
            config.logging.directory = folder
            server = LogScope(config)
            selector = Mock()
            selector.select.side_effect = lambda timeout: (time.sleep(0.005) or [])
            selector.get_map.return_value = {}
            with patch("core.server.selectors.DefaultSelector", return_value=selector), patch.object(server, "_listen"):
                server.start()
                try:
                    self.assertEqual(server.events.get(timeout=2)[0], "started")
                    kind, initial = server.events.get(timeout=2)
                    self.assertEqual(kind, "audit")
                    self.assertIn("Capture started", initial.text)
                    self.assertTrue(server.updateLevels("critical", "emergency"))
                    kind, change = server.events.get(timeout=2)
                    self.assertEqual(kind, "audit")
                    self.assertIn("DEBUG -> EMERGENCY", change.text)
                    self.assertEqual(server.config.logging.received_level, "emergency")
                finally:
                    server.stop()
                    server.thread.join(2)
                self.assertFalse(server.thread.is_alive())
                selector.close.assert_called_once()
                text = (Path(folder) / "devices.log").read_text()
                self.assertEqual(text.count(LEVEL_EVENT_PREFIX), 2)

    def test_audit_records_in_combined_or_dedicated_server_file(self):
        for mode, file in (("summary", "devices.log"), ("client", "server-events.log")):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                config = ApplicationConfig()
                config.logging.directory = folder
                config.logging.mode = mode
                config.logging.received_level = "emergency"
                writer = MessageFileWriter(config.logging)
                try:
                    writer.write(levelEvent(("info", "emergency")))
                    writer.write(parseMessage(b"ERROR not saved", PEER, "udp", "utf-8"))
                    writer.write(levelEvent(("alert", "emergency"), ("info", "emergency")))
                    writer.write(parseMessage(b"<0>admitted", PEER, "udp", "utf-8"))
                finally:
                    writer.close()
                data = (Path(folder) / file).read_text()
                self.assertEqual(data.count(LEVEL_EVENT_PREFIX), 2)
                self.assertIn("Capture started", data)
                self.assertIn("INFO -> ALERT", data)
                self.assertNotIn("not saved", data)
                if mode == "summary":
                    self.assertIn("admitted", data)
                else:
                    client_file, = list(Path(folder).glob("client-*.log"))
                    self.assertIn("admitted", client_file.read_text())
                    self.assertNotIn(LEVEL_EVENT_PREFIX, client_file.read_text())

    def test_level_event_bypasses_every_display_filter_live_and_reopened(self):
        config = ApplicationConfig()
        audit = levelEvent(("info", "emergency"))
        ordinary = parseMessage(b"<0>emergency", PEER, "udp", "utf-8")
        text, audit_text = formatFileMessage(ordinary, config.logging), formatFileMessage(audit, config.logging)
        for live in (True, False):
            view = LogView()
            if live:
                view.appendMessage(text, ordinary)
                view.appendMessage(audit_text, audit)
            else:
                view.setLines([(text, logFields(text)), (audit_text, logFields(audit_text))])
            view.setFilters(severity="DEBUG", device="unknown", ip="other", protocol="TCP", keywords="unmatched")
            self.assertFalse(view.document().firstBlock().isVisible())
            self.assertTrue(view.document().lastBlock().isVisible())
            self.assertNotIn("server", view.filterValues()["ip"])
            view.close()

    def test_remote_event_cannot_claim_audit_exemption(self):
        raw = b'{"level":"notice","message":"[LogScope level event] fake","audit":true}'
        message = parseMessage(raw, PEER, "tcp", "utf-8")
        self.assertFalse(message.audit)
        fields = logFields(formatFileMessage(message, ApplicationConfig().logging))
        self.assertFalse(fields.get("audit"))

    def test_level_event_survives_full_display_queue_at_stop(self):
        config = ApplicationConfig()
        config.logging.enabled = False
        server = LogScope(config)
        while not server.events.full():
            server.events.put_nowait(("message", None))
        server.stop()
        event = levelEvent(("emergency", "emergency"))
        server._emit("audit", event)
        self.assertIs(server.audit_events.get_nowait(), event)

    def test_preferences_all_eight_levels_and_stopped_audit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            paths = StartupPaths(root / "data", root / "config", root / "state" / "window.json")
            manager = ConfigManager(paths.configPath())
            manager.config.logging.directory = str(root / "logs")
            manager.config.general.auto_start = False
            manager.config.general.persist = False
            window = MainWindow(ApplicationSetup(manager, paths))
            try:
                dialog = PreferencesDialog(manager)
                for combo in (dialog.log_level, dialog.received_level):
                    self.assertEqual([combo.itemText(index) for index in range(combo.count())], list(SEVERITIES))
                dialog.log_level.setCurrentIndex(dialog.log_level.findData("alert"))
                dialog.received_level.setCurrentIndex(dialog.received_level.findData("critical"))
                dialog.accept()
                self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
                self.assertEqual(manager.config.logging.received_level, "critical")
                self.assertEqual(ConfigManager(paths.configPath()).config.logging.received_level, "critical")
                self.assertIn("DEBUG -> CRITICAL", window.log.toPlainText())
                self.assertIn("DEBUG -> CRITICAL", (root / "logs" / "devices.log").read_text())
                self.assertEqual(window.received_level_label.text(), "RX: critical")
                window.log.setFilters(severity="EMERGENCY")
                self.assertTrue(window.log.document().lastBlock().isVisible())
            finally:
                window.close()


if __name__ == "__main__":
    unittest.main()

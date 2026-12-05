import copy
import itertools
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFont, QTextCharFormat
from PySide6.QtWidgets import QApplication, QDialog

from common.logger import MessageFileWriter
from core.config import ConfigManager, LoggingSettings, validate
from core.log_format import FORMATTED_HEADER, formatFileMessage
from core.log_merge import mergeLogFiles
from core.messages import parseMessage
from ui.appearance import applyAppearance
from ui.log_view import LogView, logFields
from ui.wrappers.preferences_wrapper import PreferencesDialog


APP = QApplication.instance() or QApplication([])
SOURCE = "2026-10-29 05:35:29 [ critical] Core 1 UART stack allocation failed; reset required [44192 bytes free]"
BODY = "Core 1 UART stack allocation failed; reset required [44192 bytes free]"
PREVIEW_BODY = "Core 1 UART ^stack allocation^ failed; reset required [44192 bytes free]"
LOCAL = "2026-10-29T11:35:29.139+08:00"
ORIGIN = "2026-10-29 05:35:29"
FORMATTED_ORIGIN = ORIGIN + ".000Z"


class LogFormatTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.manager = ConfigManager(self.root / "logscope.toml")
        self.manager.config.logging.directory = str(self.root)
        self.message = replace(parseMessage(SOURCE.encode(), ("10.10.0.146", 1234), "tcp", "utf-8"), received=LOCAL)

    def tearDown(self):
        for widget in APP.topLevelWidgets():
            widget.close()
        APP.processEvents()
        self.temp.cleanup()

    def test_level_brackets_toggle_updates_preview_and_survives_reload(self):
        dialog = PreferencesDialog(self.manager)
        self.assertFalse(dialog.add_level_brackets.isChecked())
        self.assertIn(" CRITICAL - ", dialog.format_preview.toPlainText())
        for enabled in (True, False, True):
            dialog.add_level_brackets.setChecked(enabled)
            APP.processEvents()
            expected = "[CRITICAL] - " if enabled else " CRITICAL - "
            self.assertIn(expected, dialog.format_preview.toPlainText())
            self.assertNotIn("**CRITICAL**", dialog.format_preview.toPlainText())
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertTrue(ConfigManager(self.manager.config_path).config.logging.add_level_brackets)
        reopened = PreferencesDialog(ConfigManager(self.manager.config_path))
        self.assertTrue(reopened.add_level_brackets.isChecked())
        self.assertIn("[CRITICAL] - ", reopened.format_preview.toPlainText())

    def test_formatted_headers_accept_current_and_legacy_level_styles(self):
        expected = {"severity": "ERROR", "ip": "10.10.0.146", "protocol": "TCP", "device": ""}
        prefix = f"{ORIGIN} [DTS] [10.10.0.146] [TCP] "
        for candidate in (prefix, f"{LOCAL} LTS {ORIGIN} [DTS] 10.10.0.146 [TCP] ",
                          f"{LOCAL} [LTS] {ORIGIN} DTS [10.10.0.146] TCP "):
            for level in ("ERROR", "[ERROR]", "**ERROR**"):
                with self.subTest(prefix=candidate, level=level):
                    self.assertEqual(logFields(candidate + level + " - message"), expected)
        for level in ("[ERROR", "ERROR]", "**ERROR]", "[ERROR**"):
            with self.subTest(malformed_level=level):
                self.assertIsNone(FORMATTED_HEADER.match(prefix + level + " - message"))
        for metadata in (f"{ORIGIN} [DTS ", f"{ORIGIN} DTS] ", "[10.10.0.146 TCP ",
                         "10.10.0.146] TCP ", "10.10.0.146 [TCP ", "10.10.0.146 TCP] "):
            with self.subTest(malformed_metadata=metadata):
                self.assertIsNone(FORMATTED_HEADER.match(metadata + "ERROR - message"))
        for level in ("ERROR", "[ERROR]", "**ERROR**"):
            text = f"{LOCAL} [LTS] [TCP] {level} - {ORIGIN} [INFO] message body"
            with self.subTest(payload_timestamp=level):
                view = LogView()
                view.appendMessage(text)
                self.assertEqual(view.toPlainText(), text)
                self.assertEqual(logFields(text)["ip"], "")

    def test_metadata_brackets_support_ipv4_ipv6_colors_and_filters(self):
        colors = {"time_foreground": "#13579b", "ip_foreground": "#2468ac"}
        self.manager.config.general.light_colors = colors.copy()
        self.manager.config.general.dark_colors = colors.copy()
        for client, transport, brackets in itertools.product(
                ("10.10.0.146", "2001:db8::1", "fe80::1%eth0"), ("tcp", "udp"), (False, True)):
            with self.subTest(client=client, transport=transport, brackets=brackets):
                message = replace(self.message, client=client, transport=transport)
                settings = LoggingSettings(use_local_timestamp=True, add_device_protocol=True,
                                           add_level_brackets=brackets)
                text = formatFileMessage(message, settings)
                fields = logFields(text)
                self.assertEqual(fields, {"severity": "CRITICAL", "ip": client,
                                          "protocol": transport.upper(), "device": ""})
                view = LogView(pane="file")
                view.configure(self.manager.config.general)
                view.setLines([(text, fields)])
                view.highlighter.rehighlight()
                formats = view.document().firstBlock().layout().formats()
                for value, role in (("DTS", "time"), ("LTS", "time"), (client, "ip"),
                                    (transport.upper(), "ip")):
                    token = f"[{value}]" if brackets else value
                    start = text.index(token)
                    for position in range(start, start + len(token)):
                        run = next(run for run in formats if run.start <= position < run.start + run.length)
                        self.assertEqual(run.format.foreground().color().name(), colors[f"{role}_foreground"])
                view.setFilters(ip=client, protocol=transport.upper())
                self.assertTrue(view.document().firstBlock().isVisible())
                view.setFilters(ip="192.0.2.99")
                self.assertFalse(view.document().firstBlock().isVisible())

    def test_all_option_combinations_and_exact_examples(self):
        for origin, local, ip, protocol, brackets in itertools.product((False, True), repeat=5):
            settings = LoggingSettings(use_origin_timestamp=origin, use_local_timestamp=local,
                                       add_device_ip=ip, add_device_protocol=protocol, add_level_brackets=brackets)
            prefix = ((LOCAL + (" [LTS] " if brackets else " LTS ") if local else "") +
                      (FORMATTED_ORIGIN + (" [DTS] " if brackets else " DTS ") if origin else "") +
                      (("[10.10.0.146] " if brackets else "10.10.0.146 ") if ip else "") +
                      (("[TCP] " if brackets else "TCP ") if protocol else ""))
            with self.subTest(origin=origin, local=local, ip=ip, protocol=protocol, brackets=brackets):
                level = "[CRITICAL]" if brackets else "CRITICAL"
                self.assertEqual(formatFileMessage(self.message, settings), prefix + level + " - " + BODY)
        self.assertEqual(formatFileMessage(self.message, LoggingSettings()),
                         f"{FORMATTED_ORIGIN} DTS 10.10.0.146 CRITICAL - {BODY}")
        self.assertEqual(self.message.text, SOURCE)
        self.assertEqual(self.message.raw, SOURCE)

    def test_peer_prefix_variants_plain_json_syslog_and_multiline(self):
        cases = (
            ("2026-10-29T05:35:29.123Z WARN - hot\nmore", "2026-10-29T05:35:29.123Z DTS 10.10.0.146 WARNING - hot\n    more"),
            ("2026-10-29 05:35:29,12 [ fatal ]: failed", "2026-10-29 05:35:29,12 DTS 10.10.0.146 CRITICAL - failed"),
            ("2026-10-29 05:35:29 ready", "2026-10-29 05:35:29.000Z DTS 10.10.0.146 INFO - ready"),
            ("ERROR failed", "10.10.0.146 ERROR - failed"),
            ("ordinary message", "10.10.0.146 INFO - ordinary message"),
            ("payload mentions 2026-10-29 05:35:29 [ info ] ready", "10.10.0.146 INFO - payload mentions 2026-10-29 05:35:29 [ info ] ready"),
            ("2026-99-29 05:35:29 [ info ] invalid", "10.10.0.146 INFO - 2026-99-29 05:35:29 [ info ] invalid"),
            ('{"level":"error","message":"failed","device":"pico","n":2}', '10.10.0.146 ERROR - pico failed {"n": 2}'),
            ("<11>Oct 29 05:35:29 pico failed", "10.10.0.146 ERROR - <11>Oct 29 05:35:29 pico failed"),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                message = parseMessage(source.encode(), ("10.10.0.146", 0), "tcp", "utf-8")
                self.assertEqual(formatFileMessage(message, LoggingSettings()), expected)

    def test_origin_timestamp_fills_missing_fraction_and_preserves_existing_precision(self):
        cases = (
            ("2026-12-05T07:49:49", "2026-12-05T07:49:49.000Z"),
            ("2026-12-05 07:49:49", "2026-12-05 07:49:49.000Z"),
            ("2026-12-05T07:49:49Z", "2026-12-05T07:49:49.000Z"),
            ("2026-12-05T07:49:49+08:00", "2026-12-05T07:49:49.000+08:00"),
            ("2026-12-05T07:49:49-05:30", "2026-12-05T07:49:49.000-05:30"),
            ("2026-12-05T07:49:49+0800", "2026-12-05T07:49:49.000+0800"),
            ("2026-12-05T07:49:49.123Z", "2026-12-05T07:49:49.123Z"),
            ("2026-12-05T07:49:49.123", "2026-12-05T07:49:49.123"),
            ("2026-12-05T07:49:49.000Z", "2026-12-05T07:49:49.000Z"),
            ("2026-12-05T07:49:49.123456789Z", "2026-12-05T07:49:49.123456789Z"),
            ("2026-12-05T07:49:49,123+08:00", "2026-12-05T07:49:49,123+08:00"),
        )
        for source, expected in cases:
            for brackets in (False, True):
                with self.subTest(source=source, brackets=brackets):
                    payload = f"{source} INFO sample"
                    message = parseMessage(payload.encode(), ("10.10.0.146", 0), "tcp", "utf-8")
                    settings = LoggingSettings(add_device_ip=False, add_level_brackets=brackets)
                    label, level = ("[DTS]", "[INFO]") if brackets else ("DTS", "INFO")
                    self.assertEqual(formatFileMessage(message, settings), f"{expected} {label} {level} - sample")
                    self.assertEqual((message.text, message.raw), (payload, payload))
                    settings.use_origin_timestamp = False
                    self.assertEqual(formatFileMessage(message, settings), f"{level} - sample")

    def test_writer_uses_format_for_both_modes_and_preserves_existing_data(self):
        for mode, brackets in itertools.product(("summary", "client"), (False, True)):
            directory = self.root / f"{mode}-{brackets}"
            settings = LoggingSettings(directory=str(directory), mode=mode, use_local_timestamp=True,
                                       add_level_brackets=brackets)
            writer = MessageFileWriter(settings)
            writer.write(self.message)
            writer.close()
            path, = directory.glob("*.log")
            level = "[CRITICAL]" if brackets else "CRITICAL"
            prefix = (f"{LOCAL} [LTS] {FORMATTED_ORIGIN} [DTS] [10.10.0.146]" if brackets
                      else f"{LOCAL} LTS {FORMATTED_ORIGIN} DTS 10.10.0.146")
            expected = f"{prefix} {level} - {BODY}\n"
            self.assertEqual(path.read_text(), expected)
            settings.use_origin_timestamp = False
            settings.add_device_ip = False
            writer = MessageFileWriter(settings)
            writer.write(self.message)
            writer.close()
            local_label = "[LTS]" if brackets else "LTS"
            self.assertEqual(path.read_text(), expected + f"{LOCAL} {local_label} {level} - {BODY}\n")

    def test_config_defaults_roundtrip_validation_and_cancel(self):
        original = copy.deepcopy(self.manager.config.to_mapping())
        dialog = PreferencesDialog(self.manager)
        self.assertIn("Log Format", [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())])
        self.assertTrue(dialog.use_origin_timestamp.isChecked())
        self.assertFalse(dialog.use_local_timestamp.isChecked())
        self.assertTrue(dialog.add_device_ip.isChecked())
        self.assertFalse(dialog.add_device_protocol.isChecked())
        self.assertFalse(dialog.add_level_brackets.isChecked())
        dialog.use_origin_timestamp.setChecked(False)
        dialog.use_local_timestamp.setChecked(True)
        dialog.add_device_ip.setChecked(False)
        dialog.add_device_protocol.setChecked(True)
        dialog.add_level_brackets.setChecked(True)
        dialog.reject()
        self.assertEqual(self.manager.config.to_mapping(), original)
        self.assertFalse(self.manager.config_path.exists())
        dialog = PreferencesDialog(self.manager)
        dialog.use_origin_timestamp.setChecked(False)
        dialog.use_local_timestamp.setChecked(True)
        dialog.add_device_ip.setChecked(False)
        dialog.add_device_protocol.setChecked(True)
        dialog.add_level_brackets.setChecked(True)
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        loaded = ConfigManager(self.manager.config_path).config
        self.assertEqual(loaded.to_mapping(), self.manager.config.to_mapping())
        self.assertFalse(loaded.logging.use_origin_timestamp)
        self.assertTrue(loaded.logging.use_local_timestamp)
        self.assertFalse(loaded.logging.add_device_ip)
        self.assertTrue(loaded.logging.add_device_protocol)
        self.assertTrue(loaded.logging.add_level_brackets)
        for name in ("use_origin_timestamp", "use_local_timestamp", "add_device_ip", "add_device_protocol",
                     "add_level_brackets"):
            invalid = copy.deepcopy(loaded)
            setattr(invalid.logging, name, 1)
            with self.assertRaisesRegex(ValueError, name):
                validate(invalid)
        self.manager.config_path.write_text('[logging]\ndirectory = "' + self.root.as_posix() + '"\n')
        legacy = ConfigManager(self.manager.config_path).config.logging
        self.assertTrue(legacy.use_origin_timestamp)
        self.assertFalse(legacy.use_local_timestamp)
        self.assertTrue(legacy.add_device_ip)
        self.assertFalse(legacy.add_device_protocol)
        self.assertFalse(legacy.add_level_brackets)

    def test_preview_updates_for_examples_and_matches_saved_output(self):
        dialog = PreferencesDialog(self.manager)
        self.assertEqual(dialog.format_preview.toPlainText(), f"{FORMATTED_ORIGIN} DTS 10.10.0.146 CRITICAL - {PREVIEW_BODY}")
        examples = (
            ((True, True, True, True), f"{LOCAL} LTS {FORMATTED_ORIGIN} DTS 10.10.0.146 TCP CRITICAL - {PREVIEW_BODY}"),
            ((True, False, True, True), f"{FORMATTED_ORIGIN} DTS 10.10.0.146 TCP CRITICAL - {PREVIEW_BODY}"),
            ((False, True, True, False), f"{LOCAL} LTS 10.10.0.146 CRITICAL - {PREVIEW_BODY}"),
            ((False, False, False, False), f"CRITICAL - {PREVIEW_BODY}"),
        )
        for (origin, local, ip, protocol), expected in examples:
            for name, value in (("use_origin_timestamp", origin), ("use_local_timestamp", local),
                                ("add_device_ip", ip), ("add_device_protocol", protocol)):
                getattr(dialog, name).setChecked(value)
            self.assertEqual(dialog.format_preview.toPlainText(), expected)
            message = replace(self.message, text=SOURCE.replace("stack allocation", "^stack allocation^"))
            self.assertEqual(formatFileMessage(message, dialog.draft.logging), expected)

    def test_preview_renders_file_colors_and_preserves_formatted_text(self):
        settings = self.manager.config.general
        previous = settings.appearance
        colors = {"critical_foreground": "#ab1234", "time_foreground": "#1256ab",
                  "ip_foreground": "#127a32", "number_foreground": "#865200",
                  "keyword_foreground": "#8234ab", "keyword_background": "#e3d5f0"}
        settings.light_colors = colors | {"file_background": "#f1f2f3"}
        settings.dark_colors = colors | {"file_background": "#111213"}
        settings.keywords = "failed"
        try:
            for theme, background in (("light", "#f1f2f3"), ("dark", "#111213")):
                with self.subTest(theme=theme):
                    settings.appearance = theme
                    applyAppearance(settings)
                    dialog = PreferencesDialog(self.manager)
                    dialog.use_local_timestamp.setChecked(True)
                    dialog.add_device_protocol.setChecked(True)
                    APP.processEvents()
                    preview = dialog.format_preview
                    self.assertTrue(preview.isReadOnly())
                    self.assertEqual(preview.palette().base().color().name(), background)
                    self.assertEqual(preview.toPlainText(), formatFileMessage(dialog.format_example, dialog.draft.logging))

                    def style_for(token):
                        position = preview.toPlainText().index(token)
                        run = next((run for run in preview.document().firstBlock().layout().formats()
                                    if run.start <= position < run.start + run.length), None)
                        self.assertIsNotNone(run, f"No color format for {token}")
                        return QTextCharFormat(run.format)

                    for token, role in (("CRITICAL", "critical"), (ORIGIN, "time"), ("DTS", "time"),
                                        ("LTS", "time"), ("TCP", "ip"), ("10.10.0.146", "ip"),
                                        ("44192", "number"), ("failed", "keyword")):
                        self.assertEqual(style_for(token).foreground().color().name(), colors[f"{role}_foreground"])
                    self.assertEqual(style_for("CRITICAL").fontWeight(), QFont.Weight.Bold)
                    self.assertEqual(style_for("failed").background().color().name(), colors["keyword_background"])
                    dialog.use_origin_timestamp.setChecked(False)
                    dialog.use_local_timestamp.setChecked(True)
                    dialog.add_device_ip.setChecked(False)
                    APP.processEvents()
                    self.assertEqual(preview.toPlainText(), formatFileMessage(dialog.format_example, dialog.draft.logging))
                    self.assertEqual(style_for(LOCAL).foreground().color().name(), colors["time_foreground"])
                    self.assertEqual(style_for("CRITICAL").foreground().color().name(), colors["critical_foreground"])
                    dialog.reject()
                    self.assertFalse(self.manager.config_path.exists())
        finally:
            settings.appearance = previous
            applyAppearance(settings)

    def test_file_metadata_coloring_filters_and_timestamp_merge(self):
        for origin, local, ip, protocol, brackets in itertools.product((False, True), repeat=5):
            settings = LoggingSettings(use_origin_timestamp=origin, use_local_timestamp=local,
                                       add_device_ip=ip, add_device_protocol=protocol, add_level_brackets=brackets)
            text = formatFileMessage(self.message, settings)
            fields = logFields(text)
            self.assertEqual(fields, {"ip": "10.10.0.146" if ip else "", "protocol": "TCP" if protocol else "",
                                      "severity": "CRITICAL", "device": ""})
            view = LogView()
            view.setLines([(text, fields)])
            view.highlighter.rehighlight()
            start = text.index("CRITICAL")
            self.assertTrue(any(run.start <= start < run.start + run.length and run.format.fontWeight() == QFont.Weight.Bold
                                for run in view.document().firstBlock().layout().formats()))
            view.setFilters(severity="INFO")
            self.assertFalse(view.document().firstBlock().isVisible())
            view.setFilters(severity="CRITICAL")
            self.assertTrue(view.document().firstBlock().isVisible())
        first, second, output = (self.root / name for name in ("a.log", "b.log", "merged.log"))
        message = replace(self.message, text=SOURCE.replace(ORIGIN, ORIGIN + "+08:00"))
        first.write_text(formatFileMessage(message, LoggingSettings(use_local_timestamp=True)) + "\n")
        second.write_text(formatFileMessage(message, LoggingSettings()) + "\n")
        self.assertEqual(mergeLogFiles((first, second), output), 2)
        self.assertEqual(output.read_text(), second.read_text() + first.read_text())
        original = output.read_bytes()
        with first.open("a") as target:
            target.write(formatFileMessage(self.message, LoggingSettings(use_origin_timestamp=False)) + "\n")
        with self.assertRaisesRegex(ValueError, "timestamp"):
            mergeLogFiles((first, second), output)
        self.assertEqual(output.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()

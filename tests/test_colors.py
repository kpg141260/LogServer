import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog, QDialog

from core.config import ConfigManager, GeneralSettings
from core.runtime import ApplicationSetup
from core.startup import StartupPaths, setupConfiguration
from ui.appearance import applyAppearance
from ui.log_view import LogView
from ui.main_window import MainWindow
from ui.wrappers.preferences_wrapper import PreferencesDialog


APP = QApplication.instance() or QApplication([])


def format_at(view, text):
    block = view.document().firstBlock()
    position = len(block.text()[:block.text().index(text)].encode("utf-16-le")) // 2
    return next(QTextCharFormat(run.format) for run in block.layout().formats()
                if run.start <= position < run.start + run.length)


class ColorsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.paths = StartupPaths(self.root / "data", self.root / "config", self.root / "state")
        self.manager = setupConfiguration(self.paths)
        self.manager.config.general.auto_start = False
        self.manager.config.general.persist = False

    def tearDown(self):
        for widget in APP.topLevelWidgets():
            widget.close()
        applyAppearance(GeneralSettings())
        APP.processEvents()
        self.temp.cleanup()

    def test_color_settings_validate_roundtrip_and_preserve_legacy_defaults(self):
        self.assertEqual(self.manager.config.general.light_colors, {})
        self.assertEqual(self.manager.config.general.dark_colors, {})
        draft = self.manager.createDraft()
        draft.general.light_colors = {"find_foreground": "#123456", "find_background": "#abcdef"}
        draft.general.dark_colors = {"error_foreground": "#FEDCBA", "error_background": "#654321"}
        self.manager.commit(draft)
        saved = self.paths.configPath().read_bytes()
        self.assertEqual(ConfigManager(self.paths.configPath()).config.to_mapping(), draft.to_mapping())
        for value in ([], {"unknown_foreground": "#123456"}, {"find_foreground": 123},
                      {"find_foreground": "red"}, {"find_background": "#123"},
                      {"ip_background": "#12345678"}, {"path_background": "#123456\n"}):
            with self.subTest(value=value):
                invalid = self.manager.createDraft()
                invalid.general.light_colors = value
                with self.assertRaisesRegex(ValueError, "light_colors"):
                    self.manager.commit(invalid)
                self.assertEqual(self.paths.configPath().read_bytes(), saved)
                self.assertEqual(self.manager.config.to_mapping(), draft.to_mapping())
        self.paths.configPath().write_text('[settings]\nappearance = "light"\n', encoding="utf-8")
        legacy = ConfigManager(self.paths.configPath()).config.general
        self.assertEqual(legacy.light_colors, {})
        self.assertEqual(legacy.dark_colors, {})
        for value in ('["invalid"]', '{ find_foreground = "red" }', '{ unknown = "#123456" }'):
            with self.subTest(saved=value):
                self.paths.configPath().write_text(f'[settings]\nlight_colors = {value}\n', encoding="utf-8")
                original = self.paths.configPath().read_bytes()
                with self.assertRaisesRegex(ValueError, "light_colors"):
                    ConfigManager(self.paths.configPath())
                self.assertEqual(self.paths.configPath().read_bytes(), original)

    def test_preferences_keep_theme_edits_cancel_save_and_reset(self):
        dialog = PreferencesDialog(self.manager)
        self.assertIn("Colors", [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())])
        dialog.color_theme.setCurrentIndex(dialog.color_theme.findData("light"))
        dialog.color_fields["find_foreground"].setText("#123456")
        dialog.color_fields["find_background"].setText("#abcdef")
        dialog.color_theme.setCurrentIndex(dialog.color_theme.findData("dark"))
        dialog.color_fields["socket_background"].setText("#654321")
        dialog.color_theme.setCurrentIndex(dialog.color_theme.findData("light"))
        self.assertEqual(dialog.color_fields["find_foreground"].text(), "#123456")
        dialog.reject()
        self.assertEqual(self.manager.config.general.light_colors, {})
        self.assertFalse(self.paths.configPath().exists())
        dialog = PreferencesDialog(self.manager)
        for theme in ("light", "dark"):
            dialog.color_theme.setCurrentIndex(dialog.color_theme.findData(theme))
            dialog.color_fields["keyword_background"].setText("#123456")
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        saved = ConfigManager(self.paths.configPath()).config.general
        self.assertEqual(saved.light_colors["keyword_background"], "#123456")
        self.assertEqual(saved.dark_colors["keyword_background"], "#123456")
        dialog = PreferencesDialog(self.manager)
        dialog.color_theme.setCurrentIndex(dialog.color_theme.findData("light"))
        dialog.color_fields["keyword_background"].clear()
        dialog.accept()
        self.assertNotIn("keyword_background", self.manager.config.general.light_colors)
        self.assertEqual(self.manager.config.general.dark_colors["keyword_background"], "#123456")

    def test_color_picker_cancel_and_invalid_preferences_preserve_settings(self):
        dialog = PreferencesDialog(self.manager)
        field = dialog.color_fields["find_foreground"]
        with patch.object(QColorDialog, "getColor", return_value=QColor("#123456")):
            dialog._chooseColor("find_foreground")
        self.assertEqual(field.text(), "#123456")
        with patch.object(QColorDialog, "getColor", return_value=QColor()):
            dialog._chooseColor("find_foreground")
        self.assertEqual(field.text(), "#123456")
        field.setText("invalid")
        dialog.accept()
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertIn("find_foreground", dialog.error.text())
        self.assertFalse(self.paths.configPath().exists())
        self.assertEqual(self.manager.config.general.light_colors, {})
        self.assertEqual(self.manager.config.general.dark_colors, {})
        field.setText("#12345678")
        dialog.accept()
        self.assertIn("find_foreground", dialog.error.text())
        self.assertFalse(self.paths.configPath().exists())

    def test_color_editors_are_keyboard_accessible_at_large_font_size(self):
        dialog = PreferencesDialog(self.manager)
        font = dialog.font()
        font.setPointSizeF(font.pointSizeF() * 1.5)
        dialog.setFont(font)
        dialog.color_table.resizeRowsToContents()
        dialog.tabs.setCurrentIndex(next(i for i in range(dialog.tabs.count()) if dialog.tabs.tabText(i) == "Colors"))
        dialog.show()
        dialog.activateWindow()
        APP.processEvents()
        dialog.color_theme.setFocus()
        reached = set()
        for _ in range(150):
            widget = APP.focusWidget()
            self.assertIsNotNone(widget)
            for key, field in dialog.color_fields.items():
                if widget is field:
                    reached.add(key)
            QTest.keyClick(widget, Qt.Key.Key_Tab)
            APP.processEvents()
        self.assertEqual(reached, set(dialog.color_fields))
        for key, field in dialog.color_fields.items():
            self.assertGreaterEqual(field.width(), field.fontMetrics().horizontalAdvance("#abcdef") + 8, key)

    def test_saved_pane_colors_update_existing_and_new_views_without_changing_text(self):
        window = MainWindow(ApplicationSetup(self.manager, self.paths))
        first = window._clientLog(("tcp", "127.0.0.1", 1234))
        views = (window.log, first, window.file_log, window.second_file_log)
        for view in views:
            view.setPlainText("plain uncolored text")
            cursor = QTextCursor(view.document())
            cursor.setPosition(1)
            cursor.setPosition(5, QTextCursor.MoveMode.KeepAnchor)
            view.setTextCursor(cursor)
        for theme in ("light", "dark"):
            dialog = PreferencesDialog(self.manager)
            dialog.appearance.setCurrentIndex(dialog.appearance.findData(theme))
            dialog.color_theme.setCurrentIndex(dialog.color_theme.findData(theme))
            socket_bg, socket_fg, file_bg, file_fg = (("#010203", "#e1e2e3", "#f1f2f3", "#101112") if theme == "light"
                                                     else ("#111213", "#f1f2f3", "#e1e2e3", "#202122"))
            for key, value in (("socket_background", socket_bg), ("socket_foreground", socket_fg),
                               ("file_background", file_bg), ("file_foreground", file_fg)):
                dialog.color_fields[key].setText(value)
            dialog.accept()
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            APP.processEvents()
            for view in views:
                file_pane = view in (window.file_log, window.second_file_log)
                foreground, background = (file_fg, file_bg) if file_pane else (socket_fg, socket_bg)
                self.assertEqual(view.palette().base().color().name(), background)
                self.assertEqual(view.palette().text().color().name(), foreground)
                self.assertEqual(format_at(view, "plain").foreground().color().name(), foreground)
                self.assertEqual(view.toPlainText(), "plain uncolored text")
                self.assertEqual(view.textCursor().selectedText(), "lain")
            new = window._clientLog(("udp", "127.0.0.1", 4321 if theme == "light" else 4322))
            self.assertEqual(new.palette().base().color().name(), socket_bg)
            self.assertEqual(new.palette().text().color().name(), socket_fg)
        applyAppearance(GeneralSettings(appearance="light"))
        self.assertEqual(window.log.palette().base().color().name(), "#010203")
        self.assertEqual(window.file_log.palette().base().color().name(), "#f1f2f3")
        applyAppearance(GeneralSettings(appearance="dark"))
        self.assertEqual(window.log.palette().base().color().name(), "#111213")
        self.assertEqual(window.file_log.palette().base().color().name(), "#e1e2e3")

    def test_rendered_foreground_background_pairs_and_highlight_precedence(self):
        settings = self.manager.config.general
        settings.keywords = "marked"
        view = LogView()
        for theme in ("light", "dark"):
            settings.appearance = theme
            overrides = {}
            roles = ("debug", "info", "notice", "warning", "error", "critical", "alert", "emergency",
                     "ip", "time", "number", "path", "keyword", "find")
            for index, role in enumerate(roles, 1):
                overrides[f"{role}_foreground"] = f"#{index:02x}2030"
                overrides[f"{role}_background"] = f"#d0e0{index:02x}"
            overrides.update(find_foreground="#fedcba", find_background="#654321")
            setattr(settings, f"{theme}_colors", overrides)
            applyAppearance(settings)
            view.configure(settings)
            for severity in ("DEBUG", "INFO", "NOTICE", "WARNING", "ERROR", "CRITICAL", "ALERT", "EMERGENCY"):
                with self.subTest(theme=theme, severity=severity):
                    text = f"2026-12-01T10:00:00+08:00 10.0.0.1 TCP [{severity}] - 🌡 marked filtered needle 42 /tmp/file.log"
                    view.setPlainText(text)
                    view.setFilters(keywords="filtered")
                    view.setSearch("needle")
                    for token, role in ((severity, severity.lower()), ("2026-12-01", "time"), ("10.0.0.1", "ip"),
                                        ("42", "number"), ("/tmp/file.log", "path"), ("marked", "keyword"), ("filtered", "keyword")):
                        style = format_at(view, token)
                        self.assertEqual(style.foreground().color().name(), overrides[f"{role}_foreground"], token)
                        self.assertEqual(style.background().color().name(), overrides[f"{role}_background"], token)
                    style = format_at(view, "needle")
                    self.assertEqual(style.foreground().color().name(), "#fedcba")
                    self.assertEqual(style.background().color().name(), "#654321")
                    view.setSearch(severity)
                    style = format_at(view, severity)
                    self.assertEqual(style.foreground().color().name(), overrides[f"{severity.lower()}_foreground"])
                    self.assertEqual(style.background().color().name(), "#654321")
        view.close()


if __name__ == "__main__":
    unittest.main()

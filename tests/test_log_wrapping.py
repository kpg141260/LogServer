import copy
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit

from core.config import ConfigManager, GeneralSettings, validate
from core.runtime import ApplicationSetup
from core.startup import StartupPaths, setupConfiguration
from ui.log_view import LogView
from ui.main_window import MainWindow
from ui.wrappers.preferences_wrapper import PreferencesDialog


APP = QApplication.instance() or QApplication([])


class LogWrappingTest(unittest.TestCase):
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
        APP.processEvents()
        self.temp.cleanup()

    def test_preferences_default_cancel_save_reload_and_validation(self):
        dialog = PreferencesDialog(self.manager)
        self.assertTrue(dialog.wrap_text.isChecked())
        self.assertEqual(dialog.wrap_text.accessibleName(), "Wrap log text")
        pages = {dialog.tabs.tabText(index): dialog.tabs.widget(index) for index in range(dialog.tabs.count())}
        self.assertTrue(pages["Log Format"].isAncestorOf(dialog.wrap_text))
        self.assertFalse(pages["Appearance and Startup"].isAncestorOf(dialog.wrap_text))
        dialog.wrap_text.setChecked(False)
        dialog.reject()
        self.assertTrue(self.manager.config.general.wrap_text)
        self.assertFalse(self.paths.configPath().exists())
        dialog = PreferencesDialog(self.manager)
        dialog.wrap_text.setChecked(False)
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        loaded = ConfigManager(self.paths.configPath()).config
        self.assertFalse(loaded.general.wrap_text)
        invalid = copy.deepcopy(loaded)
        invalid.general.wrap_text = "false"
        with self.assertRaisesRegex(ValueError, "wrap_text"):
            validate(invalid)
        self.paths.configPath().write_text('[settings]\nmax_display_lines = 1000\n')
        self.assertTrue(ConfigManager(self.paths.configPath()).config.general.wrap_text)

    def test_log_format_preview_tracks_wrapping_without_saving_changes(self):
        self.manager.config.general.wrap_text = False
        dialog = PreferencesDialog(self.manager)
        dialog.tabs.setCurrentIndex(next(index for index in range(dialog.tabs.count())
                                         if dialog.tabs.tabText(index) == "Log Format"))
        dialog.show()
        APP.processEvents()
        preview = dialog.format_preview
        text = preview.toPlainText()
        for wrapped in (False, True, False):
            with self.subTest(wrapped=wrapped):
                dialog.wrap_text.setChecked(wrapped)
                APP.processEvents()
                mode = QPlainTextEdit.LineWrapMode.WidgetWidth if wrapped else QPlainTextEdit.LineWrapMode.NoWrap
                self.assertEqual(preview.lineWrapMode(), mode)
                count = preview.document().firstBlock().layout().lineCount()
                if wrapped:
                    self.assertGreater(count, 1)
                    self.assertEqual(preview.horizontalScrollBar().maximum(), 0)
                else:
                    self.assertEqual(count, 1)
                    self.assertGreater(preview.horizontalScrollBar().maximum(), 0)
                self.assertEqual(preview.toPlainText(), text)
                self.assertFalse(self.manager.config.general.wrap_text)
        dialog.reject()
        self.assertFalse(self.paths.configPath().exists())

    def test_wrapping_changes_rendered_lines_without_changing_contents_or_controls(self):
        view = LogView()
        view.resize(300, 180)
        settings = GeneralSettings()
        view.configure(settings)
        view.appendMessage("ERROR " + "long token " * 25 + "tail")
        view.appendMessage("INFO hidden")
        view.setFilters(severity="ERROR")
        view.setSearch("token")
        view.setLineNumbersVisible(True)
        cursor = view.textCursor()
        cursor.setPosition(6)
        cursor.setPosition(10, QTextCursor.MoveMode.KeepAnchor)
        view.setTextCursor(cursor)
        text = view.toPlainText()
        selection = cursor.position(), cursor.anchor()
        view.show()
        APP.processEvents()
        self.assertGreater(view.document().firstBlock().layout().lineCount(), 1)
        for wrapped in (False, True):
            settings.wrap_text = wrapped
            view.configure(settings)
            APP.processEvents()
            expected = QPlainTextEdit.LineWrapMode.WidgetWidth if wrapped else QPlainTextEdit.LineWrapMode.NoWrap
            self.assertEqual(view.lineWrapMode(), expected)
            count = view.document().firstBlock().layout().lineCount()
            if wrapped:
                self.assertGreater(count, 1)
            else:
                self.assertEqual(count, 1)
                self.assertGreater(view.horizontalScrollBar().maximum(), 0)
            self.assertEqual(view.toPlainText(), text)
            self.assertEqual((view.textCursor().position(), view.textCursor().anchor()), selection)
            self.assertEqual(view.filters["severity"], "ERROR")
            self.assertEqual(view.search_text, "token")
            self.assertFalse(view.document().findBlockByNumber(1).isVisible())
            self.assertFalse(view.line_numbers.isHidden())

    def test_saved_preference_updates_all_current_and_new_log_panes(self):
        window = MainWindow(ApplicationSetup(self.manager, self.paths))
        client = window._clientLog(("tcp", "192.0.2.1", 1000))
        views = (window.log, window.file_log, window.second_file_log, client)
        for view in views:
            self.assertEqual(view.lineWrapMode(), QPlainTextEdit.LineWrapMode.WidgetWidth)
            view.appendMessage("INFO preserved")
        dialog = PreferencesDialog(self.manager)
        dialog.wrap_text.setChecked(False)
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        for view in views:
            self.assertEqual(view.lineWrapMode(), QPlainTextEdit.LineWrapMode.NoWrap)
            self.assertEqual(view.toPlainText(), "INFO preserved")
        later = window._clientLog(("udp", "192.0.2.2", 1001))
        self.assertEqual(later.lineWrapMode(), QPlainTextEdit.LineWrapMode.NoWrap)
        dialog = PreferencesDialog(self.manager)
        dialog.wrap_text.setChecked(True)
        dialog.accept()
        for view in (*views, later):
            self.assertEqual(view.lineWrapMode(), QPlainTextEdit.LineWrapMode.WidgetWidth)


if __name__ == "__main__":
    unittest.main()

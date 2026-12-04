import logging
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from common.logger import ErrorLogger
from core.config import ConfigManager
from ui.wrappers.preferences_wrapper import PreferencesDialog


APP = QApplication.instance() or QApplication([])


class ApplicationLogTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manager = ConfigManager(self.root / "settings.toml")
        logger = logging.getLogger("LogScope")
        level, propagate = logger.level, logger.propagate
        self.addCleanup(logger.setLevel, level)
        self.addCleanup(setattr, logger, "propagate", propagate)
        self.diagnostic = ErrorLogger(self.manager.config, self.root)
        self.addCleanup(self.diagnostic.shutdown)
        self.path = self.root / "application.log"

    def dialog(self):
        dialog = PreferencesDialog(self.manager)
        self.addCleanup(dialog.close)
        index = next(index for index in range(dialog.tabs.count())
                     if dialog.tabs.tabText(index) == "Log Files")
        dialog.tabs.setCurrentIndex(index)
        dialog.show()
        APP.processEvents()
        return dialog

    def test_truncate_is_immediate_keeps_other_logs_and_allows_later_writes(self):
        self.diagnostic.logger.warning("old diagnostic")
        received = self.root / "devices.log"
        received.write_text("received message\n", encoding="utf-8")
        backup = self.root / "application.log.1"
        backup.write_text("older diagnostic\n", encoding="utf-8")
        original = self.manager.config.to_mapping()
        dialog = self.dialog()
        dialog.host.setText("0.0.0.0")
        self.assertFalse(dialog.truncate_log_button.autoDefault())
        QTest.mouseClick(dialog.truncate_log_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.path.read_bytes(), b"")
        self.assertEqual(dialog.error.text(), "Application log truncated.")
        self.assertEqual(received.read_text(encoding="utf-8"), "received message\n")
        self.assertEqual(backup.read_text(encoding="utf-8"), "older diagnostic\n")
        dialog.reject()
        self.assertEqual(self.manager.config.to_mapping(), original)
        self.assertFalse(self.manager.config_path.exists())
        self.diagnostic.logger.warning("new diagnostic")
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("new diagnostic", text)
        self.assertNotIn("old diagnostic", text)
        self.assertNotIn("\x00", text)

    def test_truncate_failure_is_visible_preserves_contents_and_releases_lock(self):
        self.diagnostic.logger.warning("keep diagnostic")
        original = self.path.read_bytes()
        dialog = self.dialog()
        with patch.object(self.diagnostic.handler.stream, "truncate", side_effect=OSError("permission denied")):
            QTest.mouseClick(dialog.truncate_log_button, Qt.MouseButton.LeftButton)
        self.assertIn("Cannot truncate application log", dialog.error.text())
        self.assertIn("permission denied", dialog.error.text())
        self.assertEqual(self.path.read_bytes(), original)
        writer = threading.Thread(target=self.diagnostic.logger.warning, args=("logging after failure",), daemon=True)
        writer.start()
        writer.join(1)
        self.assertFalse(writer.is_alive(), "Diagnostic log lock was not released")
        self.assertIn("logging after failure", self.path.read_text(encoding="utf-8"))

    def test_unavailable_application_log_reports_failure_without_creating_files(self):
        self.diagnostic.shutdown()
        dialog = self.dialog()
        QTest.mouseClick(dialog.truncate_log_button, Qt.MouseButton.LeftButton)
        self.assertIn("Application log is not open", dialog.error.text())
        self.assertFalse(self.manager.config_path.exists())
        self.assertEqual(self.path.read_bytes(), b"")


if __name__ == "__main__":
    unittest.main()

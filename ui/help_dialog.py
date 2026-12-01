__VERSION__ = "0.9.0.26"
# ruff: noqa: UP025, UP004, I001, F401
import logging
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout

from ui import appearance


class HelpDialog(QDialog):
    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.path = Path(path)
        self.setWindowTitle("LogScope help")
        self.resize(760, 600)
        layout = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setAccessibleName("LogScope help")
        layout.addWidget(self.browser)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def loadHelp(self):
        try:
            text = self.path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            logging.getLogger("LogScope").warning("Cannot read help file %s: %s", self.path, exc)
            self.browser.setPlainText(f"Cannot read the help file.\n{self.path}\n\n{exc}")
            return
        self.browser.document().setBaseUrl(QUrl.fromLocalFile(str(self.path.resolve())))
        self.browser.document().setDefaultStyleSheet(
            f".screenshot-placeholder {{ border-color: {appearance.HELP_BORDER_COLOR}; }}")
        self.browser.setHtml(text)

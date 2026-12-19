from __future__ import annotations
__VERSION__ = "0.9.0.46"
# ruff: noqa: RUF100, UP025, UP004, I001, F401

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFontDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSpinBox, QStyleFactory, QTableWidget, QTableWidgetItem,
    QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from common.logger import truncateApplicationLog
from core.config import COLOR_ROLES, ConfigManager
from core.log_format import formatFileMessage
from core.messages import LogMessage, SEVERITIES
from ui.appearance import logColorDefaults, themePalette
from ui.log_view import LogView


class PreferencesDialog(QDialog):
    def __init__(self, manager: ConfigManager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.draft = manager.createDraft()
        self.setWindowTitle("Preferences")
        self.resize(640, 570)
        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs)
        self._appearance()
        self._socket()
        self._ingestion()
        self._logging()
        self._logFormat()
        self._colors()
        note = QLabel("Socket and file changes apply when the server is next started. Display changes and application log truncation apply immediately.")
        note.setWordWrap(True)
        root.addWidget(note)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setAccessibleName("Preferences status")
        root.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _tab(self, title, *, scrollable=False):
        page = QWidget()
        form = QFormLayout(page)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        if scrollable:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidget(page)
            self.tabs.addTab(scroll, title)
        else:
            self.tabs.addTab(page, title)
        return form

    @staticmethod
    def _combo(values, current):
        box = QComboBox()
        for text, value in values:
            box.addItem(text, value)
        box.setCurrentIndex(max(0, box.findData(current)))
        return box

    @staticmethod
    def _spin(low, high, value):
        box = QSpinBox()
        box.setRange(low, high)
        box.setValue(value)
        return box

    @staticmethod
    def _check(value):
        box = QCheckBox()
        box.setChecked(value)
        return box

    def _appearance(self):
        settings = self.draft.general
        form = self._tab("Appearance and Startup")
        self.appearance = self._combo((("Follow OS", "system"), ("Dark", "dark"), ("Light", "light")), settings.appearance)
        form.addRow("&Appearance", self.appearance)
        self.style = self._combo([("OS default", ""), *((style, style) for style in QStyleFactory.keys())], settings.widget_style)
        form.addRow("Widget &style", self.style)
        for name, label in (("log_font", "Log font"), ("interface_font", "Interface font")):
            button = QPushButton("Choose font...")
            button.clicked.connect(lambda checked=False, key=name, target=button: self._font(key, target))
            form.addRow(label, button)
        self.lines = self._spin(100, 1000000, settings.max_display_lines)
        form.addRow("Display line li&mit", self.lines)
        self.keywords = QLineEdit(settings.keywords)
        self.keywords.setMaxLength(4096)
        form.addRow("Highlight &keywords (comma separated)", self.keywords)
        label = QLabel("Use ^section^ in device messages to emphasize a section. Severity names are colored automatically.")
        label.setWordWrap(True)
        form.addRow(label)
        self.persist = self._check(settings.persist)
        form.addRow("Restore window &geometry", self.persist)
        self.auto_start = self._check(settings.auto_start)
        form.addRow("Start &listening on launch", self.auto_start)

    def _font(self, key, button):
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont) if key == "log_font" else self.font()
        value = getattr(self.draft.general, key)
        if value:
            font.fromString(value)
        accepted, chosen = QFontDialog.getFont(font, self, "Choose font")
        if accepted:
            setattr(self.draft.general, key, chosen.toString())
            button.setText(f"{chosen.family()}, {chosen.pointSize()} pt")

    def _colors(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        theme_row = QHBoxLayout()
        label = QLabel("Edit &theme")
        theme = self.draft.general.appearance
        if theme == "system":
            theme = "dark" if self.palette().base().color().lightness() < 128 else "light"
        self.color_theme = self._combo((("Light", "light"), ("Dark", "dark")), theme)
        self.color_theme.setAccessibleName("Color theme")
        label.setBuddy(self.color_theme)
        theme_row.addWidget(label)
        theme_row.addWidget(self.color_theme)
        theme_row.addStretch()
        layout.addLayout(theme_row)
        note = QLabel("Choose foreground and background colors, or enter #RRGGBB. Clear a field to use its default. Blank highlight backgrounds leave the underlying color unchanged.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.color_table = QTableWidget(len(COLOR_ROLES), 3)
        self.color_table.setAccessibleName("Log display colors")
        self.color_table.setTabKeyNavigation(False)
        self.color_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.color_table.setHorizontalHeaderLabels(("Element", "Foreground", "Background"))
        self.color_table.verticalHeader().hide()
        self.color_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for column in (1, 2):
            self.color_table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.color_fields = {}
        labels = {"find": "Find matches", "keyword": "Keyword matches", "socket": "Socket pane",
                  "file": "File pane", "ip": "IP address", "time": "Timestamp", "number": "Number", "path": "Path"}
        for row, role in enumerate(COLOR_ROLES):
            title = labels.get(role, role.upper())
            item = QTableWidgetItem(title)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.color_table.setItem(row, 0, item)
            for column, plane in enumerate(("foreground", "background"), 1):
                key = f"{role}_{plane}"
                field = QLineEdit()
                field.setMaxLength(64)
                field.setAccessibleName(f"{title} {plane}")
                self.color_fields[key] = field
                choose = QToolButton()
                choose.setText("...")
                choose.setAccessibleName(f"Choose {title.lower()} {plane}")
                choose.setToolTip(choose.accessibleName())
                choose.clicked.connect(lambda checked=False, name=key: self._chooseColor(name))
                cell = QWidget()
                controls = QHBoxLayout(cell)
                controls.setContentsMargins(3, 3, 3, 3)
                controls.addWidget(field)
                controls.addWidget(choose)
                self.color_table.setCellWidget(row, column, cell)
        self.color_table.resizeRowsToContents()
        layout.addWidget(self.color_table)
        self.tabs.addTab(page, "Colors")
        self._color_theme_name = None
        self._loadColorTheme()
        self.color_theme.currentIndexChanged.connect(self._loadColorTheme)

    def _storeColorFields(self):
        if self._color_theme_name is not None:
            colors = {key: field.text().strip() for key, field in self.color_fields.items() if field.text().strip()}
            setattr(self.draft.general, f"{self._color_theme_name}_colors", colors)

    def _loadColorTheme(self):
        self._storeColorFields()
        self._color_theme_name = self.color_theme.currentData()
        overrides = getattr(self.draft.general, f"{self._color_theme_name}_colors")
        dark = self._color_theme_name == "dark"
        defaults = logColorDefaults(dark, themePalette(dark))
        for key, field in self.color_fields.items():
            field.setText(overrides.get(key, ""))
            field.setPlaceholderText(defaults[key] or "No fill")

    def _chooseColor(self, key):
        field = self.color_fields[key]
        dark = self._color_theme_name == "dark"
        palette = themePalette(dark)
        default = logColorDefaults(dark, palette)[key]
        initial = QColor(field.text() or default or palette.base().color().name())
        if not initial.isValid():
            initial = palette.text().color()
        color = QColorDialog.getColor(initial, self, field.accessibleName())
        if color.isValid():
            field.setText(color.name())

    def _socket(self):
        settings = self.draft.socket
        form = self._tab("Socket")
        self.host = QLineEdit(settings.host)
        form.addRow("&Bind address (IPv4 / IPv6)", self.host)
        self.port = self._spin(1, 65535, settings.port)
        form.addRow("&Port", self.port)
        self.protocol = self._combo((("TCP", "tcp"), ("UDP", "udp"), ("TCP and UDP", "both"), ("Disabled (additional listeners only)", "disabled")), settings.protocol)
        form.addRow("P&rotocol", self.protocol)
        self.encoding = self._combo([(value, value) for value in ("utf-8", "ascii", "latin-1")], settings.encoding)
        form.addRow("&Encoding", self.encoding)
        self.backlog = self._spin(1, 1024, settings.backlog)
        form.addRow("TCP listen &backlog", self.backlog)
        self.clients = self._spin(1, 256, settings.max_clients)
        form.addRow("Ma&ximum TCP clients", self.clients)
        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(0, 86400)
        self.timeout.setValue(settings.idle_timeout)
        self.timeout.setSuffix(" s")
        self.timeout.setSpecialValueText("Disabled")
        form.addRow("TCP &idle timeout", self.timeout)
        self.buffer = self._spin(1024, 1048576, settings.receive_buffer)
        form.addRow("Receive b&uffer (bytes)", self.buffer)
        self.message_size = self._spin(256, 1048576, settings.max_message_bytes)
        form.addRow("Maximum &message (bytes)", self.message_size)
        self.keepalive = self._check(settings.keepalive)
        form.addRow("TCP &keepalive", self.keepalive)
        note = QLabel("127.0.0.1 accepts local clients; 0.0.0.0 accepts IPv4 devices on your network. TCP automatically recognises newline and octet-counted Syslog framing by default. UDP accepts one message per datagram.")
        note.setWordWrap(True)
        form.addRow(note)

    def _ingestion(self):
        settings = self.draft.socket
        form = self._tab("Additional listeners", scrollable=True)
        self.tcp_framing = self._combo((("Automatic (Syslog or newline)", "auto"), ("Newline only", "newline"),
                                        ("Octet-counted only", "octet-counted")), settings.tcp_framing)
        form.addRow("Primary TCP framing", self.tcp_framing)
        for key, label, standard in (("syslog_tls_port", "Syslog TLS port", 6514), ("gelf_port", "GELF TCP/UDP port", 12201),
                                     ("http_port", "HTTP POST port", 8080), ("https_port", "HTTPS POST port", 8443)):
            field = self._spin(0, 65535, getattr(settings, key))
            field.setSpecialValueText("Disabled")
            field.setToolTip(f"0 disables this listener. Suggested port: {standard}.")
            setattr(self, key, field)
            form.addRow(label, field)
        for key, label in (("tls_certificate", "TLS certificate (PEM)"), ("tls_key", "TLS private key (PEM)"),
                           ("tls_client_ca", "Client CA (optional PEM)")):
            field = QLineEdit(getattr(settings, key))
            field.setAccessibleName(label)
            setattr(self, key, field)
            browse = QPushButton("Browse...")
            browse.setAutoDefault(False)
            browse.clicked.connect(lambda checked=False, target=field: self._browseTlsFile(target))
            row = QHBoxLayout()
            row.addWidget(field)
            row.addWidget(browse)
            form.addRow(label, row)
        note = QLabel("Optional listeners share the primary bind address and message/client limits. HTTP POST accepts /logs (text or JSON) and /gelf. TLS requires a certificate and an unencrypted private key; an optional client CA requires trusted client certificates. Keep unauthenticated listeners on trusted networks only. Stop and Start to apply changes.")
        note.setWordWrap(True)
        form.addRow(note)

    def _browseTlsFile(self, field):
        path, _ = QFileDialog.getOpenFileName(self, "Choose TLS file", field.text(), "PEM files (*.pem *.crt *.key);;All files (*)")
        if path:
            field.setText(path)

    def _logging(self):
        settings = self.draft.logging
        form = self._tab("Log Files", scrollable=True)
        self.directory = QLineEdit(settings.directory)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.directory)
        row.addWidget(browse)
        form.addRow("Log &folder", row)
        self.directory.setAccessibleName("Log folder")
        self.mode = self._combo((("One combined file", "summary"), ("One file per client IP", "client")), settings.mode)
        form.addRow("File &mode", self.mode)
        self.filename = QLineEdit(settings.summary_file)
        form.addRow("Combined file &name", self.filename)
        self.max_bytes = self._spin(1024, 1073741824, settings.max_bytes)
        form.addRow("Ma&ximum file size (bytes)", self.max_bytes)
        self.backups = self._spin(1, 100, settings.backup_count)
        form.addRow("&Backup count", self.backups)
        self.logging_enabled = self._check(settings.enabled)
        self.rotate = self._check(settings.rotate)
        form.addRow("&Rotate log files", self.rotate)
        form.addRow(QLabel("Rotation is based on Maximum file size and Backup count."))
        self.log_level = self._combo([(value, value.lower()) for value in SEVERITIES], settings.level)
        self.received_level = self._combo([(value, value.lower()) for value in SEVERITIES], settings.received_level)
        self.received_level.setToolTip("Only events at this severity or more severe are displayed or saved. Level audit events are always shown.")
        form.addRow("&Write received messages to log files", self.logging_enabled)
        form.addRow("&Application diagnostic level", self.log_level)
        form.addRow("Minimum &received severity", self.received_level)
        self.truncate_log_button = QPushButton("Truncate application log")
        self.truncate_log_button.setAutoDefault(False)
        self.truncate_log_button.setToolTip("Immediately clears application.log. Received logs and rotated backups are kept.")
        self.truncate_log_button.clicked.connect(self._truncateApplicationLog)
        form.addRow(self.truncate_log_button)
        note = QLabel("Only events meeting the minimum received severity are shown or saved. Level changes are audited regardless of severity.\nExisting files are appended.\nRotation retains the configured number of backups.\nDevices sharing an IP share a client log.")
        note.setWordWrap(True)
        form.addRow(note)

    def _truncateApplicationLog(self):
        try:
            truncateApplicationLog()
        except OSError as exc:
            self.error.setText(f"Cannot truncate application log: {exc}")
            return
        self.error.setText("Application log truncated.")

    def _logFormat(self):
        form = self._tab("Log Format")
        for name, label in (("use_origin_timestamp", "Use Originator's Timestamp"),
                            ("use_local_timestamp", "Use Local Timestamp"),
                            ("add_device_ip", "Add Device IP"),
                            ("add_device_protocol", "Add Device Protocol"),
                            ("add_level_brackets", "Add Keyword Brackets")):
            box = self._check(getattr(self.draft.logging, name))
            box.setAccessibleName(label)
            setattr(self, name, box)
            form.addRow(label, box)
            box.toggled.connect(self._updateFormatPreview)
        self.add_level_brackets.setToolTip("Use brackets around DTS/LTS labels, device IP, protocol and severity.")
        self.wrap_text = self._check(self.draft.general.wrap_text)
        self.wrap_text.setAccessibleName("Wrap log text")
        form.addRow("Wrap log &text", self.wrap_text)
        self.wrap_text.toggled.connect(self._updateFormatPreview)
        source = "2026-10-29 05:35:29 [ critical] Core 1 UART ^stack allocation^ failed; reset required [44192 bytes free]"
        self.format_example = LogMessage("2026-10-29T11:35:29.139+08:00", "10.10.0.146", 0,
                                         "tcp", "CRITICAL", "", source, source)
        original = QLabel(source)
        original.setTextFormat(Qt.TextFormat.PlainText)
        original.setWordWrap(True)
        form.addRow("Received message", original)
        self.format_preview = LogView(pane="file")
        self.format_preview.configure(self.draft.general)
        self.format_preview.setAccessibleName("Saved log message preview")
        form.addRow("Saved message", self.format_preview)
        note = QLabel("DTS is the originator's time; LTS is LogScope's reception time. Missing originator timestamps are omitted. These options affect saved files after the next Start.")
        note.setWordWrap(True)
        form.addRow(note)
        self._updateFormatPreview()

    def _updateFormatPreview(self):
        for name in ("use_origin_timestamp", "use_local_timestamp", "add_device_ip", "add_device_protocol",
                     "add_level_brackets"):
            setattr(self.draft.logging, name, getattr(self, name).isChecked())
        self.format_preview.setLineWrapMode(LogView.LineWrapMode.WidgetWidth if self.wrap_text.isChecked()
                                            else LogView.LineWrapMode.NoWrap)
        self.format_preview.setPlainText(formatFileMessage(self.format_example, self.draft.logging))

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Received log folder", self.directory.text())
        if folder:
            self.directory.setText(folder)

    def accept(self):
        self._storeColorFields()
        general, socket, logging = self.draft.general, self.draft.socket, self.draft.logging
        general.appearance = self.appearance.currentData()
        general.widget_style = self.style.currentData()
        general.persist = self.persist.isChecked()
        general.auto_start = self.auto_start.isChecked()
        general.max_display_lines = self.lines.value()
        general.wrap_text = self.wrap_text.isChecked()
        general.keywords = self.keywords.text()
        socket.host, socket.port = self.host.text().strip(), self.port.value()
        socket.protocol, socket.encoding = self.protocol.currentData(), self.encoding.currentData()
        socket.backlog, socket.max_clients = self.backlog.value(), self.clients.value()
        socket.idle_timeout, socket.receive_buffer = self.timeout.value(), self.buffer.value()
        socket.max_message_bytes, socket.keepalive = self.message_size.value(), self.keepalive.isChecked()
        socket.tcp_framing = self.tcp_framing.currentData()
        for key in ("syslog_tls_port", "gelf_port", "http_port", "https_port"):
            setattr(socket, key, getattr(self, key).value())
        for key in ("tls_certificate", "tls_key", "tls_client_ca"):
            setattr(socket, key, getattr(self, key).text().strip())
        logging.enabled, logging.directory = self.logging_enabled.isChecked(), self.directory.text().strip()
        logging.mode, logging.summary_file = self.mode.currentData(), self.filename.text().strip()
        logging.rotate, logging.max_bytes = self.rotate.isChecked(), self.max_bytes.value()
        logging.backup_count, logging.level = self.backups.value(), self.log_level.currentData()
        logging.received_level = self.received_level.currentData()
        if logging.directory:
            logging.directory = str(Path(logging.directory).expanduser().resolve())
        try:
            self.manager.commit(self.draft)
        except (OSError, ValueError, TypeError) as exc:
            self.error.setText(f"Cannot save preferences: {exc}")
            return
        super().accept()

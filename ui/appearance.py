__VERSION__ = "0.9.0.27"
# ruff: noqa: RUF100, UP025, UP004, I001, F401
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from core.config import GeneralSettings


COLORS = {
    "light": {"DEBUG": "#2b2b2b",
              "INFO": "#4d983f",
              "NOTICE": "#4d983f",
              "WARNING": "#b57a1c",
              "ERROR": "#912a2a",
              "CRITICAL": "#be0000",
              "ALERT": "#be0000",
              "EMERGENCY": "#be0000",
              "section": "#2b52a8"},
    "dark": {"DEBUG": "#b0b0b0",
             "INFO": "#6ddb5a",
             "NOTICE": "#6ddb5a",
             "WARNING": "#ffb027",
             "ERROR": "#ee4646",
             "CRITICAL": "#ff0000",
             "ALERT": "#ff0000",
             "EMERGENCY": "#ff0000",
             "section": "#417dff"},
}
SEARCH_COLORS = {"dark": "#665200", "light": "#ffe082"}
HELP_BORDER_COLOR = "#808080"


def logColors(dark):
    return {
        "ip": "#00b800" if dark else "#006200",
        "time": "#8441c6" if dark else "#572b82",
        "number": "#00aaff" if dark else "#004162",
        "path": "#00ddff" if dark else "#004550"
    }


def logColorDefaults(dark: bool, palette: QPalette) -> dict[str, str]:
    theme = "dark" if dark else "light"
    text, base = palette.text().color().name(), palette.base().color().name()
    colors = {
        "find_foreground": text, "find_background": SEARCH_COLORS[theme],
        "keyword_foreground": COLORS[theme]["section"], "keyword_background": "",
        "socket_foreground": text, "socket_background": base,
        "file_foreground": text, "file_background": base,
    }
    roles = {level.lower(): color for level, color in COLORS[theme].items() if level != "section"}
    roles.update(logColors(dark))
    for role, color in roles.items():
        colors[f"{role}_foreground"] = color
        colors[f"{role}_background"] = ""
    return colors


def logColorSettings(settings: GeneralSettings, palette: QPalette) -> dict[str, str]:
    dark = palette.base().color().lightness() < 128
    colors = logColorDefaults(dark, palette)
    overrides = settings.dark_colors if dark else settings.light_colors
    colors.update((key, value) for key, value in overrides.items() if value)
    return colors


def _refreshPalette(app):
    mode = app._appearance_mode
    if mode == "system":
        scheme = app.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Unknown:
            app.setPalette(app._system_palette)
            return
        mode = "dark" if scheme == Qt.ColorScheme.Dark else "light"
    app.setPalette(themePalette(mode == "dark"))


def themePalette(dark: bool) -> QPalette:
    app = QApplication.instance()
    palette = QPalette(app.style().standardPalette())
    text, window, base = ("#eeeeee", "#353535", "#313131") if dark else ("#202020", "#efefef", "#e8e8e8")
    colors = {
        "Window": window, "WindowText": text, "Base": base,
        "AlternateBase": window, "Text": text, "Button": window,
        "ButtonText": text, "ToolTipBase": base, "ToolTipText": text,
        "Highlight": "#1766bd", "HighlightedText": "#ffffff",
        "Link": "#6277ff" if dark else "#37448f",
    }
    for role, color in colors.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#999999" if dark else "#777777"))
    return palette


def applyAppearance(settings):
    app = QApplication.instance()
    if not hasattr(app, "_system_palette"):
        app._system_palette = QPalette(app.palette())
        app.styleHints().colorSchemeChanged.connect(lambda scheme: _refreshPalette(app))
    app._appearance_mode = settings.appearance
    if not hasattr(app, "_default_widget_style"):
        app._default_widget_style = app.style().objectName()
    style = settings.widget_style or app._default_widget_style
    if style.lower() != app.style().objectName().lower():
        app.setStyle(style)
    schemes = Qt.ColorScheme
    app.styleHints().setColorScheme({"system": schemes.Unknown, "dark": schemes.Dark,
                                    "light": schemes.Light}[settings.appearance])
    _refreshPalette(app)
    if not hasattr(app, "_default_interface_font"):
        app._default_interface_font = QFont(app.font())
    font = QFont(app._default_interface_font)
    if settings.interface_font:
        font.fromString(settings.interface_font)
    app.setFont(font)

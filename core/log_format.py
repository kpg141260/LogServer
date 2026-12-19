__VERSION__ = "0.9.0.10"
# ruff: noqa: UP025, UP004, I001, F401
"""Formatting for live socket views, received-log files and the Preferences preview."""
import re
from datetime import datetime

from core.messages import LEVEL, LogMessage


TIMESTAMP = r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?"
DEVICE_HEADER = re.compile(
    rf"{TIMESTAMP}[ \t]+"
    rf"(?:\[[ \t]*{LEVEL.pattern}[ \t]*\]|{LEVEL.pattern})[ \t]*(?:[-:][ \t]*)?", re.IGNORECASE)
ORIGIN_TIMESTAMP = re.compile(rf"^(?P<stamp>{TIMESTAMP})(?=[ \t]|$)[ \t]*")
ORIGIN_SEVERITY = re.compile(
    rf"^(?:\[[ \t]*(?P<bracket>{LEVEL.pattern})[ \t]*\]|(?P<bare>{LEVEL.pattern}))"
    r"(?=[ \t]|[-:]|$)[ \t]*(?:[-:][ \t]*)?", re.IGNORECASE)
FORMATTED_HEADER = re.compile(
    rf"^(?:{TIMESTAMP} (?:\[(?:LTS|DTS)\]|LTS|DTS) )*"
    r"(?:(?P<ip_bracket>\[)?(?P<ip>[^\s\[\]]*[.:][^\s\[\]]*)(?(ip_bracket)\]) )?"
    r"(?:(?P<protocol_bracket>\[)?(?P<protocol>TCP|UDP|TLS|HTTPS|HTTP)(?(protocol_bracket)\]) )?"
    rf"(?=(?:\*\*{LEVEL.pattern}\*\*|\[{LEVEL.pattern}\]|{LEVEL.pattern}) - )"
    rf"(?:\*\*|\[)?(?P<severity>{LEVEL.pattern})(?:\*\*|\])? - ")


def formatFileMessage(message: LogMessage, settings) -> str:
    if message.audit:
        return f"{message.received} server APP [NOTICE] - {message.text}"
    text, stamp, level = message.text, "", message.level
    if message.origin_timestamp and message.message_format in ("rfc5424", "gelf"):
        stamp = message.origin_timestamp
    match = ORIGIN_TIMESTAMP.match(text) if message.message_format not in ("rfc5424", "rfc3164", "syslog", "gelf") else None
    if match:
        try:
            datetime.fromisoformat(match["stamp"].replace(",", "."))
        except ValueError:
            pass
        else:
            stamp, text = match["stamp"], text[match.end():]
            stamp = re.sub(r"(\d{2}:\d{2}:\d{2})(Z|[+-]\d{2}:?\d{2})?$",
                           lambda value: f"{value[1]}.000{value[2] or 'Z'}", stamp)
    if stamp and message.message_format in ("rfc5424", "gelf"):
        stamp = re.sub(r"(\d{2}:\d{2}:\d{2})(Z|[+-]\d{2}:?\d{2})?$",
                       lambda value: f"{value[1]}.000{value[2] or 'Z'}", stamp)
    match = ORIGIN_SEVERITY.match(text) if message.message_format not in ("rfc5424", "rfc3164", "syslog", "gelf") else None
    if match:
        declared = (match["bracket"] or match["bare"]).upper()
        declared = {"WARN": "WARNING", "FATAL": "CRITICAL"}.get(declared, declared)
        if message.message_format != "json" or declared == level:
            level = declared
            text = text[match.end():]
    parts = []
    if settings.use_local_timestamp:
        parts.append(f"{message.received} [LTS]" if settings.add_level_brackets else f"{message.received} LTS")
    if settings.use_origin_timestamp and stamp:
        parts.append(f"{stamp} [DTS]" if settings.add_level_brackets else f"{stamp} DTS")
    if settings.add_device_ip:
        parts.append(f"[{message.client}]" if settings.add_level_brackets else message.client)
    if settings.add_device_protocol:
        parts.append(f"[{message.transport.upper()}]" if settings.add_level_brackets else f"{message.transport.upper()}")
    parts.append(f"[{level}] -" if settings.add_level_brackets else f"{level} -")
    # Syslog bodies already retain the hostname in the original wire text.
    if message.message_format in ("rfc3164", "rfc5424", "syslog"):
        device = ""
    elif message.message_format == "gelf" and message.device:
        device = f"|{message.device.replace('|', '_')}| "
    else:
        device = f"{message.device} " if message.device else ""
    return " ".join(parts) + " " + device + text.replace("\n", "\n    ")

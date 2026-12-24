"""Plain, JSON and syslog messages normalized for safe display and files."""
from __future__ import annotations
__VERSION__ = "0.1.0.7"
# ruff: noqa: RUF100, UP025, UP004, I001, F401

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone


ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
SEVERITIES = ("EMERGENCY", "ALERT", "CRITICAL", "ERROR", "WARNING", "NOTICE", "INFO", "DEBUG")
_ALIASES = {"EMERG": "EMERGENCY", "CRIT": "CRITICAL", "FATAL": "CRITICAL",
            "ERR": "ERROR", "WARN": "WARNING", "INFORMATIONAL": "INFO"}
LEVEL = re.compile(r"\b((?a:" + "|".join((*SEVERITIES, *_ALIASES)) + r"))\b", re.IGNORECASE)
PRIORITY = re.compile(r"^<([0-9]{1,3})>")
_RFC3164 = re.compile(r"^(?P<stamp>(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) [ 0-9][0-9] [0-9]{2}:[0-9]{2}:[0-9]{2}) (?P<host>[^ ]+) (?P<body>.*)$", re.DOTALL)
_RFC5424 = re.compile(r"^1 (?P<stamp>[^ ]+) (?P<host>[^ ]+) (?P<app>[^ ]+) (?P<pid>[^ ]+) (?P<msgid>[^ ]+) (?P<body>.*)$", re.DOTALL)
_TAG = re.compile(r"^(?P<app>[^ :\[\]]+)(?:\[(?P<pid>[^\]]+)\])?:[ ]?")
_SD_ELEMENT = re.compile(r'\[[^ =\]"\x00-\x20]+(?: [^ =\]"\x00-\x20]+="(?:[^"\\\]]|\\["\\\]])*")*\]')


def normalizeSeverity(label: str) -> str:
    level = label.upper()
    return _ALIASES.get(level, level)


def plainText(text: str) -> str:
    text = ANSI.sub("", text)
    return "".join(char if char in "\n\t" or (ord(char) >= 32 and ord(char) != 127)
                   else "" for char in text).replace("\r", "").encode("utf-8", errors="replace").decode("utf-8")


@dataclass(frozen=True)
class LogMessage:
    received: str
    client: str
    port: int
    transport: str
    level: str
    device: str
    text: str
    raw: str
    message_format: str = "plain"
    facility: int | None = None
    hostname: str = ""
    application: str = ""
    process_id: str = ""
    message_id: str = ""
    origin_timestamp: str = ""
    structured_data: str = ""
    audit: bool = False

    @property
    def line(self) -> str:
        device = f"{self.device} " if self.device else ""
        prefix = f"{self.received} {self.client} {self.transport.upper()} [{self.level}] {device}"
        return prefix + self.text.replace("\n", "\n    ")


def _syslogMetadata(raw: str, priority: re.Match) -> dict:
    """Parse standard headers without discarding the original legacy log text."""
    fields = {"message_format": "syslog", "facility": int(priority[1]) // 8}
    body = raw[priority.end():]
    if match := _RFC5424.fullmatch(body):
        stamp = match["stamp"]
        if stamp != "-":
            try:
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", stamp):
                    return fields
                parsed = datetime.fromisoformat(stamp)
                if parsed.tzinfo is None:
                    return fields
            except ValueError:
                return fields
        data = match["body"]
        if data == "-" or data.startswith("- "):
            structured = ""
        else:
            offset = 0
            while element := _SD_ELEMENT.match(data, offset):
                offset = element.end()
            if not offset or (offset < len(data) and data[offset] != " "):
                return fields
            structured = data[:offset]
        fields.update(message_format="rfc5424", hostname=match["host"], application=match["app"],
                      process_id=match["pid"], message_id=match["msgid"], structured_data=structured,
                      origin_timestamp=stamp)
    elif match := _RFC3164.fullmatch(body):
        stamp = match["stamp"]
        try:
            # Validate with a leap year, but never invent the sender's year/time zone.
            month = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec").index(stamp[:3]) + 1
            datetime(2000, month, int(stamp[4:6]), *(int(part) for part in stamp[7:].split(":")))
        except ValueError:
            return fields
        host = match["host"]
        # Some devices put the program tag immediately after the timestamp.
        tag = _TAG.fullmatch(host)
        if tag:
            host = ""
        else:
            tag = _TAG.match(match["body"])
        fields.update(message_format="rfc3164", hostname=host, origin_timestamp=stamp,
                      application=tag["app"] if tag else "", process_id=(tag["pid"] or "") if tag else "")
    return {key: ("" if value == "-" else value) for key, value in fields.items()}


def _gelfFields(obj: dict) -> tuple[str, str, str, dict]:
    if obj.get("version") != "1.1" or not isinstance(obj.get("host"), str) or not obj["host"].strip() or not isinstance(obj.get("short_message"), str) or not obj["short_message"]:
        raise ValueError("Invalid GELF message: version, host and short_message are required.")
    severity = obj.get("level", 1)
    if type(severity) is not int or not 0 <= severity <= 7:
        raise ValueError("Invalid GELF severity.")
    host = " ".join(plainText(obj["host"]).split())
    stamp = ""
    if "timestamp" in obj:
        value = obj["timestamp"]
        if type(value) not in (int, float):
            raise ValueError("Invalid GELF timestamp.")
        try:
            if not math.isfinite(value):
                raise ValueError("Invalid GELF timestamp.")
            stamp = datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="milliseconds")
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError("Invalid GELF timestamp.") from exc
    text = plainText(obj["short_message"])
    extra = {key: value for key, value in obj.items() if key not in ("version", "host", "short_message", "level", "timestamp")}
    if extra:
        text += " " + plainText(json.dumps(extra, ensure_ascii=False))
    return text, SEVERITIES[severity], host, {"message_format": "gelf", "hostname": host, "origin_timestamp": stamp}


def parseMessage(payload: bytes, peer: tuple, transport: str, encoding: str, *, require_gelf: bool = False, require_json: bool = False) -> LogMessage:
    decoded = payload.decode(encoding, errors="strict" if require_gelf or require_json else "replace").rstrip("\r\n")
    raw = plainText(decoded)
    text, level, device = raw, "INFO", ""
    metadata = {}
    priority = PRIORITY.match(raw)
    if priority and int(priority[1]) <= 191:
        level = SEVERITIES[int(priority[1]) % 8]
        metadata = _syslogMetadata(raw, priority)
        device = metadata.get("hostname", "")
    elif match := LEVEL.search(raw):
        level = match[1]
    if raw.startswith("{") or require_gelf or require_json:
        try:
            obj = json.loads(decoded if require_gelf or require_json else raw)
        except (ValueError, RecursionError):
            obj = None
        if require_json and not isinstance(obj, dict):
            raise ValueError("Invalid JSON log object.")
            
        if require_gelf or (isinstance(obj, dict) and obj.get("version") == "1.1" and "short_message" in obj):
            if not isinstance(obj, dict):
                raise ValueError("Invalid GELF JSON object.")
            try:
                text, level, device, metadata = _gelfFields(obj)
            except ValueError:
                if require_gelf:
                    raise
        elif isinstance(obj, dict):
            metadata = {"message_format": "json"}
            candidate = obj.get("level", obj.get("severity"))
            
            device = obj.get("dvc", obj.get("device", ""))
            device = " ".join(plainText(device).splitlines()).replace("\t", " ") if isinstance(device, str) else ""
            
            message = obj.get("message", obj.get("msg"))
            if isinstance(candidate, str) and re.fullmatch("[0-7]", candidate):
                candidate = int(candidate)
            if type(candidate) is int and 0 <= candidate < len(SEVERITIES):
                level = SEVERITIES[candidate]
            elif isinstance(candidate, str) and LEVEL.fullmatch(candidate):
                level = candidate
            else:
                match = LEVEL.search(message) if isinstance(message, str) else None
                level = match[1] if match else "INFO"
            
            if isinstance(message, str):
                text = plainText(message)
                extra = {key: value for key, value in obj.items() if key not in ("message", "msg", "level", "severity", "dvc", "device")}
                if extra:
                    text += " " + plainText(json.dumps(extra, ensure_ascii=False))
    
    level = normalizeSeverity(level)
    
    return LogMessage(datetime.now().astimezone().isoformat(timespec="milliseconds"), peer[0], peer[1], transport, level, device, text, raw, **metadata)


LEVEL_EVENT_PREFIX = "[LogScope level event]"


def passesSeverity(level: str, minimum: str) -> bool:
    """Syslog orders the most severe level first (0=EMERGENCY, 7=DEBUG)."""
    return SEVERITIES.index(level.upper()) <= SEVERITIES.index(minimum.upper())


def levelEvent(current: tuple[str, str], previous: tuple[str, str] | None = None) -> LogMessage:
    """Create a trusted local audit record, never obtained from a remote message."""
    app, received = (value.upper() for value in current)
    if previous is None:
        description = f"Capture started: application={app}; received minimum={received}"
    else:
        old_app, old_received = (value.upper() for value in previous)
        description = f"Levels changed: application {old_app} -> {app}; received minimum {old_received} -> {received}"
    text = f"{LEVEL_EVENT_PREFIX} {description}"
    return LogMessage(datetime.now().astimezone().isoformat(timespec="milliseconds"), "server", 0, "app",
                      "NOTICE", "", text, text, audit=True)

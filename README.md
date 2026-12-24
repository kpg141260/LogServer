# LogScope 0.9.0.46

Cross-platform Python/PySide6 desktop log receiver for IoT and other devices. Receives plain text, JSON, Syslog (UDP, TCP and TLS), GELF (UDP/TCP/HTTP), and HTTP/HTTPS log events in client tabs, displays colored text, and optionally writes admitted messages to combined or per-client files. Open existing log files alongside live traffic, search and filter each pane independently, or merge two files by timestamp.

![LogScope main screen](docs/images/ls_20261120_135647.png)

## Download and install from GitHub

Open [GitHub Releases](https://github.com/kpg141260/LogServer/releases), choose a release, and expand **Assets**. Choose an executable package to run the bundled application, or a **Source code** archive to run it with your own Python environment. Git is not required for either option.

| Release asset | Contents | Availability |
| --- | --- | --- |
| Source code (zip) | Python source code | Available |
| Source code (tar.gz) | Python source code | Available |
| Linux executable archive (.tar.gz) | Linux executable package | Available |
| Linux executable archive (.zip) | Linux executable package | Available |
| Windows executable archive (.zip) | Windows executable package | Planned |
| macOS executable archive (.tar.gz) | macOS executable package | Planned |
| macOS executable archive (.zip) | macOS executable package | Planned |

The `.zip` extension alone does not identify a Windows package; check the package's target platform. Windows and macOS executable packages will be added to Releases when available. Previously published archives retain their original names; the source commands below describe the current LogScope checkout.

### Install the Linux executable package

1. Download a Linux executable archive from the release assets.
2. Extract the complete archive into a permanent folder using your archive manager. Keep the executable and its accompanying files together, including the `_internal` folder. A separate Python or pip installation is unnecessary for the executable package.
3. Open a terminal in the extracted folder containing the application executable. LogScope builds launch with `./LogScope`; if extraction did not preserve executable permissions, run `chmod +x LogScope` first. Older packages retain their original executable names.

First launch opens setup as described below. Keep the extracted folder for subsequent launches.

The local Linux x86_64 build is in `dist/LogScope`; launch it from this checkout with `./dist/LogScope/LogScope`. It bundles Python and Qt, with application modules precompiled as `.pyc` files. Python source files, tests and the `docs/` folder are excluded; the in-app HTML help and its images remain included. Command-line startup and the compiled UI have been checked with Qt's offscreen platform; native desktop installation remains unverified for this build.

### Install from source code

Install Python 3.11 or newer with pip and virtual-environment support. On Windows, the commands below use the Python launcher (`py`); on Linux and macOS, they use `python3`.

1. Download **Source code (zip)** or **Source code (tar.gz)** from the selected release. These contain source files, without a bundled executable or Python environment.
2. Extract the complete archive into a permanent folder. Use your archive manager; on Windows, ZIP files can be extracted with **Extract All...**.
3. Open a terminal in the extracted folder containing `log_scope.py` and `requirements.txt`, then run the commands for your platform below. The folder name depends on the release tag.

#### Linux and macOS

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python log_scope.py
```

If creating the environment reports that pip or venv is unavailable, install your operating system's Python pip/venv support and retry.

#### Windows (PowerShell)

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe log_scope.py
```

These commands use the virtual environment directly, so activation is unnecessary. Internet access is required to download dependencies. Keep the extracted application folder; launch LogScope again using the final command for your platform. First launch opens setup as described below. Native Windows and macOS installation has not yet been verified.

## Run from source

Requires Python 3.11 or newer and PySide6 6.12.0. The existing virtual environment can run the application on this Linux checkout:

```bash
.venv/bin/python log_scope.py
```

For a new environment, install [requirements.txt](requirements.txt) using `python -m pip install -r requirements.txt`, then run `python log_scope.py`. On Windows, use the Python executable in your environment, for example `.venv\Scripts\python.exe log_scope.py`. Native Windows and macOS execution has not yet been verified.

First launch opens setup before the main window. Choose the received-log folder and use **Socket and other preferences** to configure the listener. Configuration and state locations are shown in setup and are chosen through Qt's operating-system standard paths. Subsequent launches reuse saved preferences and, when enabled, window geometry. **File > Preferences...** controls appearance, fonts, display limits, startup behavior, listener settings and received-log files. New installations start with the listener stopped. Choose **Capture > Start** to listen manually or enable **Start listening on launch** in Preferences. `python log_scope.py --install` reopens setup without deleting logs.

New installations use LogScope configuration and data folders, with `logscope.toml` preferences and `logscope.state` window/setup state. Existing installations automatically reuse their previous settings and log locations when no LogScope configuration or state exists; files are not moved or rewritten by this compatibility lookup.

The default listener is TCP on `127.0.0.1:5514`. To receive IPv4 devices on your network, set the bind address to `0.0.0.0` in Preferences and permit the selected port through your firewall. For IPv6, use an explicit address such as `::1` or `::`; IPv6 listeners accept IPv6 clients. Select TCP, UDP, both or Disabled (when using only additional listeners) on the configured port. Start/Stop controls the listener; socket and file changes apply at the next Start. Appearance, fonts, display limit, and keywords apply immediately.

Plain TCP, UDP, GELF and HTTP listeners have no authentication or encryption. Keep them on trusted networks behind a firewall or protected tunnel. Optional TLS/HTTPS listeners use TLS 1.2 or later and can require client certificates. UDP delivery is best effort and has no acknowledgement. Do not expose unauthenticated listeners directly to the internet.

## Linux desktop launcher

During startup setup, select **Create Applications menu launcher**, then **Save and Continue**. The option is unchecked by default and needs no administrator access. Open the Applications menu and search for **LogScope**.

To add or refresh the launcher later, reopen setup with `python log_scope.py --install` from a source installation, or `./LogScope --install` from the executable package folder. Repeat this after moving the application or its Python environment.

## Device messages

The primary TCP listener selects RFC 6587 octet-counted Syslog when a connection starts with a positive byte count, a space and a complete `<PRI>` marker with priority 0–191. Other lines, including `10 <not-syslog>`, use newline framing. Use **Preferences > Additional listeners > Primary TCP framing** to force newline or octet-counted mode for ambiguous senders. A disconnect or idle timeout delivers a final unterminated line in newline mode. An incomplete priority after a byte count in automatic mode or an incomplete octet-counted or NUL-delimited frame produces a warning and is discarded. UDP uses one datagram per message. Python's pickled `logging.handlers.SocketHandler` format is not supported.

Accepted message content:

- Plain text, including common severity words such as `DEBUG`, `INFO`, `WARNING`, `ERROR`, and `CRITICAL`.
- LogScope recognises priority, facility, hostname, application, process ID, origin timestamp, message ID and structured data in RFC 3164 and RFC 5424 text when present. The original Syslog text is preserved in display and saved records. If a router sends a program tag such as `kernel:` immediately after the timestamp, the device name stays blank. Filter by the sender IP in that case. RFC 5424 time is available as DTS. RFC 3164 omits year and timezone, so enable **Use local timestamp** to give these events a sortable reception time for log merging. Nonstandard headers remain readable as text.
- JSON objects with `message` or `msg` and an optional `level` or `severity`. A recognised severity name, keyword or number from 0 to 7 takes precedence over words in the message. Numeric strings such as `"0"` also work. Additional fields remain visible and are saved.

Examples of message content:

```text
INFO ^sensor-1^ temperature=24.5 C
ERROR ^pump-2^ motor failed
<11>Oct 28 10:00:00 pico sensor read failed
{"level":"warning","message":"temperature high","device":"pico","temperature":42.7}
```

A complete TCP sender using Python's standard library:

```python
import socket

with socket.create_connection(("127.0.0.1", 5514), timeout=5) as client:
    client.sendall(b"INFO ^sensor-1^ temperature=24.5 C\n")
```

The display colors severity, timestamps, IP addresses, paths, numeric values, comma-separated literal keywords configured in Preferences, and sections surrounded by `^`. Text and markers stay selectable. Incoming HTML is displayed literally; terminal escape sequences and control characters are removed. Invalid encoded bytes are replaced. Duplicate device timestamps and severity prefixes are removed from the live display when recognized. File output follows the Log Format preferences below. Display history is bounded independently of files, so clearing the display does not remove saved logs.

### Additional listeners and protocols

In **File > Preferences > Additional listeners**, enter a nonzero port to enable any optional listener; zero (Disabled) is the default. All listeners share the primary bind address, client limit, message limit, file writer and view. Use distinct ports. Stop and Start to apply changes.

| Listener | Suggested port | Supported framing/content |
|---|---:|---|
| Primary TCP/UDP | 5514 or 514 | Plain text, JSON, traditional/modern Syslog; newline or RFC 6587 byte-counted TCP |
| Syslog TLS | 6514 | RFC 5425 octet-counted Syslog over TLS |
| GELF TCP/UDP | 12201 | GELF 1.1 JSON, NUL-delimited TCP; UDP uncompressed, gzip/zlib and chunked (up to 128 chunks, 5 seconds) |
| HTTP POST | 8080 | `POST /logs` plain UTF-8 or JSON object; `POST /gelf` GELF 1.1 |
| HTTPS POST | 8443 | Same endpoints over TLS |

TLS/HTTPS require a user-selected PEM certificate and matching **unencrypted** PEM private key; LogScope does not generate, store or request passwords for actual keys. If a client CA file is selected, both TLS listeners require a verified client certificate. Configure clients to verify the server certificate. The primary listener remains unencrypted; firewall it appropriately or choose Disabled in the Socket tab to use only the additional TLS listeners. Access to privileged ports such as 514 depends on OS policy; use an unprivileged port when supported by the sender rather than running the GUI as root.

HTTP accepts one `POST` per connection with `Content-Length` (one event per request, no chunked transfer, batch arrays, persistent HTTP connections, or `Expect: 100-continue`). Valid requests return `202 Accepted` after processing/persistence; valid events rejected by the received severity threshold also return 202. Malformed or oversized requests return an error response. GELF requires `version`, `host`, and `short_message`; optional numeric `level`, `timestamp` and additional data are recognised. GELF compression is limited to UDP and the `/gelf` HTTP endpoint. Incomplete GELF sets expire; payload and decompressed-size limits apply. TLS handshakes and HTTP requests have a 15-second deadline. HTTP has no token/Basic authentication; use a trusted network or HTTPS with client certificates.

Example (run locally with the matching listener enabled):

```sh
logger --server 127.0.0.1 --port 5514 --udp --rfc3164 --tag logscope-test "Syslog test"
curl -X POST -H 'Content-Type: application/json' -d '{"level":"notice","message":"HTTP test"}' http://127.0.0.1:8080/logs
```

Other protocols (Windows Event Forwarding, OTLP, proprietary binary protocols, Python pickled SocketHandler) require a forwarding agent or a separate adapter. This is not a claim of compatibility with every logging system.

## Live views and pane controls

The **All clients** tab combines incoming messages. Separate client tabs identify the transport, IP address and source port; TCP tabs also show **Connected** or **Disconnected**. Disconnecting or stopping reception preserves displayed messages. Close an individual client tab with its close button; further messages from that client can recreate it. **All clients** stays open.

**All clients** and per-client panes use **Preferences > Log Format**, matching the active received-log file format even when file logging is disabled. Saved format changes apply to new messages after Stop and Start; existing displayed lines are retained. Filters can still use message metadata when its fields are hidden from the displayed text.

![LogScope main screen](docs/images/ls_20261120_135647.png)

Use **View > Socket panel** and **View > File panel** to show or hide the panels. Hiding either panel preserves its contents and does not stop reception. Click a log pane or client tab to target its controls:

- **Clear display** in the toolbar clears that view without deleting saved files.
- **View > Line numbers** toggles line numbers for that view.
- Search and filters retain separate settings for each view, including both merge previews.

Use **View > Toolbar** to show or hide the toolbar containing Start, Stop, Clear display and Filter. Recheck **Toolbar** in the View menu to restore it.

Focus a log pane to use keyboard navigation and selection. **Home** or **Ctrl+Up** jumps to its first visible line; **End** or **Ctrl+Down** jumps to its last. Arrow keys move the cursor, and **Shift+Arrow** extends the selection. **PgUp/PgDn** or **Alt+Up/Down** moves by a page. **Ctrl+X** and **Ctrl+C** both copy the selection while preserving the log text; macOS uses the corresponding **Command** shortcuts. See the bundled [keyboard shortcut reference](assets/help.html#keyboard-shortcuts).

The status bar shows server state, connected stream-client count, admitted-message count, colored application diagnostic level and `RX:` minimum received severity. Application diagnostics and received-event severity are independent.

## Search and filters

Type literal text into **Search** in the status bar to highlight matches in the active pane. **Match case** makes the search case-sensitive. The adjacent buttons select the first, previous, next or last visible match; next and previous wrap around. The platform Find shortcut, usually **Ctrl+F** on Linux and Windows or **Command+F** on macOS, focuses Search. Large searches and highlighting update in the background.

The toolbar's **Filter** menu selects severity, IP address, protocol and device. Under **Severity**, check multiple levels to show messages matching any selected level. The severity menu stays open while you select; press **Esc** or click outside to close it. Choose **All** within a category to clear that restriction; unchecking the last severity also restores **All**. Categories combine, so a line must satisfy every active category. Device values are recognized from message metadata, including a leading `|device|` field after a LogScope record header.

Choose **Filter > Keyword...** for comma-separated literal keywords. A line passes when it contains any keyword, ignoring capitalization; this restriction combines with the other categories. An empty keyword field clears it. The number beside **Filter** counts active categories. **Reset filters** restores all lines in the active view.

Search, filters and line numbers affect the display only. Highlight keywords in Preferences add color emphasis; keyword filters hide nonmatching lines and highlight their matching expressions.

Large log panes show percentage progress along their bottom edge while filtering or highlighting text. Search indexing shows a busy indicator until matches are ready. Each pane manages its own progress, and the indicator disappears when processing finishes.

**Preferences > Log Format > Wrap log text** enables or disables text wrapping in all log panes, including client tabs and file previews. Wrapping is enabled by default. Toggling the checkbox updates the Log Format preview immediately; log panes update when Preferences are saved. Disabling it allows horizontal scrolling without changing saved log files.

**Preferences > Colors** lets you edit separate **Light** and **Dark** color sets. Select **Edit theme**, then enter foreground/background colors as `#RRGGBB` or use the `...` color picker beside a field. Clearing a field restores its default; a blank highlight background leaves the underlying background unchanged. Switching the theme selector retains your edits without changing the application theme. **OK** saves both sets; **Cancel** discards them.

Color rows cover Find matches, keyword matches, socket panes, file panes, each severity, IP addresses, timestamps, numbers and paths. Keyword colors apply to both Preferences highlight keywords and **Filter > Keyword...** matches. Socket/file foreground colors apply to text without severity or token coloring. File colors also apply to both merge previews. Saving updates existing panes and future client tabs immediately, without changing log contents or saved files. Severity labels retain their foreground color when Find or keywords overlap them; the currently selected Find match uses the normal selection colors.

Defaults are defined in `ui/appearance.py`. Per-user overrides are saved in the `light_colors` and `dark_colors` tables under `[settings]`, with names such as `find_foreground`, `find_background`, `keyword_foreground`, `keyword_background`, `socket_foreground`, `socket_background`, `file_foreground` and `file_background`. Severity and token entries use the same `_foreground`/`_background` suffixes, for example `error_foreground` and `path_background`. Older configuration files use the existing defaults until colors are customized.

## Open and merge log files

Choose **File > Open log file...** to load an existing file into the file panel while socket reception continues. Files are read in the background as UTF-8, accepting a byte-order mark and replacing invalid bytes. The preview retains the last **Display line limit** lines from Preferences and reports omitted older lines. **File > Close log file** clears file previews and hides the panel without modifying source files.

Choose **File > Open application log file** to open the active installation's `application.log` directly in the same file panel, without a file-selection dialog. This action appears after **Merge log files...**, between separators. **Close log file** closes its preview without interrupting diagnostic logging. Reopen it to refresh the displayed snapshot; later writes are not added automatically.

A progress bar above the panels shows file-reading progress, including both files when opening merge previews. It then shows a busy indicator while the previews are prepared, and disappears when loading finishes or is cancelled or fails.

To merge files:

1. Choose **File > Merge log files...** and select the first file, then the second in separate dialogs. Cancelling either selection leaves existing previews unchanged.
2. Review both previews. Click either to use its search, filters and line numbers.
3. Select **Merge...** beneath the previews and choose an output file. A successful merge opens the result in the file panel.

Merging reads both full source files, including lines omitted from the previews or hidden by filters. Records are sorted by timestamp, preserving continuation lines and duplicates. Equal timestamps retain source order. Timestamps must start a record and use `YYYY-MM-DD HH:MM:SS` or `YYYY-MM-DDTHH:MM:SS`, optionally enclosed in brackets, with optional fractional seconds and a timezone offset or `Z`. Timestamps without a timezone use the computer's local timezone. Content before the first timestamp and invalid timestamps are rejected.

The output cannot overwrite either source file, including aliases to those files. Output is saved atomically; a failed or cancelled merge preserves an existing destination. Sorting uses a temporary SQLite database in the system temporary folder. File and merge errors appear in the window.

## Received log files

**Preferences > Log Files** selects **One combined file** or **One file per client IP**, the folder, combined file name, and rotation size/backup count. Existing files are appended. Rotation removes the oldest retained backup when the configured count is exceeded. Disabling rotation allows files to grow without a size limit.

Per-client file names use a stable hash of the socket IP address. Connections from the same IP share a file, including devices behind the same NAT. A device cannot supply a file path. File logging is independent of the application diagnostic level and only records events at or above the received-event minimum severity.

### Severity thresholds and audit events

**Preferences > Log Files** provides two independent thresholds using the [RFC 5424 severity list](#rfc-5424-severity-list). The application diagnostic level defaults to INFO. The received-event minimum defaults to DEBUG, admitting all eight levels. Selecting WARNING admits levels 0–4 and discards NOTICE, INFO and DEBUG before display and file writing. Clearing a pane’s display filter cannot recover discarded events.

Both thresholds apply when preferences are saved (a running receiver processes changes before subsequent socket events; other socket/file settings still require Stop and Start). A successful capture start records its initial levels and every actual change records the previous and new levels as a timestamped, local `NOTICE` audit event in **All clients**, regardless of either threshold or display filters. Audits are written to the combined received log or `server-events.log` in per-client mode, using the same rotation settings. Changes while stopped are also recorded using the current file settings. File logging explicitly disabled means no received/audit file writes; audit events still appear in All clients. Audit records are excluded from the client/message count and cannot be created by an incoming JSON audit flag. They remain visible when re-opening the audit log and applying display filters.

### RFC 5424 Severity List

Lower numbers indicate more severe events. LogScope displays Informational as `INFO`. The examples are illustrative. Each sender assigns its own severity.

| Numeric Value | Keyword | Meaning / Description | Practical Example |
| --- | --- | --- | --- |
| **0** | **Emergency** (emerg) | The entire system is unusable. | A kernel panic, total database corruption, or a router that fails to boot. |
| **1** | **Alert** (alert) | Immediate action is needed to prevent system failure or data loss. | The ISP link goes down, the primary power supply fails, or free disk space reaches 0%. |
| **2** | **Critical** (crit) | A key service or subsystem has failed, though the rest of the system may still be running. | DNS or DHCP crashes, or a RAID array degrades to a single drive. |
| **3** | **Error** (err) | A module or operation fails. The system can usually recover or continue running. | A proxy fails to load a website, a login fails due to incorrect credentials, or a database connection drops. |
| **4** | **Warning** (warn) | The system is still working, but a condition may lead to an error if left unresolved. | Disk usage reaches 85%, CPU temperature is high, or Pi-hole blocks a suspicious domain. |
| **5** | **Notice** (notice) | A normal but significant event is worth recording for tracking or auditing. | A user logs in, a network interface goes up or down, or a scheduled backup completes. |
| **6** | **Informational** (info) | A routine message records normal system activity. | Pi-hole resolves a DNS query, a DHCP server grants a lease, or a service starts successfully. |
| **7** | **Debug** (debug) | Detailed diagnostic information helps developers or administrators troubleshoot a problem. | A trace of function calls, variable values, or detailed packet inspection logs. |

### How LogScope classifies events

LogScope preserves the sender’s Syslog priority or GELF level. For text and JSON, it recognises the keywords above and treats `FATAL` as `CRITICAL`. Unlabelled messages default to `INFO`.

- **EMERGENCY** means LogScope cannot continue. **ALERT** calls for immediate action because a log write or close failed and records may be lost.
- **CRITICAL** means the receiver failed to start or stopped unexpectedly. **ERROR** means an individual operation failed, such as loading a file, merging logs or sending an HTTP response.
- **WARNING** covers rejected input, client limits and recoverable state problems. **NOTICE** covers capture and level audits and successful recovery of legacy window geometry.
- **INFO** covers listener startup, clean shutdown and configured idle disconnects. **DEBUG** includes individual client connections and window-state details.

Only warnings and more severe server diagnostics appear in the error banner. Reopen `application.log` to filter its entries by severity.

### Log format

**Preferences > Log Format** controls live socket text and saved received-log records, and shows a colored example as you toggle the options. The preview uses the file-pane colors for severity, timestamps, IP addresses, numbers and highlight keywords:

- **Use originator's timestamp**: enabled by default; labels the peer timestamp `DTS` when a leading ISO-style timestamp is available. Whole-second timestamps gain `.000`; when no timezone is supplied, `Z` is added, treating that timestamp as UTC. For example, `2026-12-05T07:49:49` becomes `2026-12-05T07:49:49.000Z`. Existing fractional seconds and explicit timezone offsets are preserved.
- **Use local timestamp**: disabled by default; adds LogScope's reception timestamp with timezone, labelled `LTS`. Both timestamps can be enabled together.
- **Add Device IP**: enabled by default.
- **Add Device Protocol**: disabled by default.
- **Add level brackets**: disabled by default; adds square brackets around timestamp labels, the device IP, protocol and severity. The preview updates immediately.

| Field | Brackets off | Brackets on |
| --- | --- | --- |
| Originator timestamp label | `DTS` | `[DTS]` |
| Reception timestamp label | `LTS` | `[LTS]` |
| Device IP | `10.10.0.146` | `[10.10.0.146]` |
| Protocol | `TCP` | `[TCP]` |
| Severity | `ERROR` | `[ERROR]` |

Timestamp labels use the timestamp colors. Device IP addresses, including IPv6, and protocols use the IP address colors. File viewing and filtering accept bracketed, unbracketed and mixed metadata styles.

The original leading severity is normalized once as `SEVERITY - message`, or `[SEVERITY] - message` when **Add level brackets** is enabled. If it is absent, the parsed message severity is used. Missing peer timestamps are omitted. Changes apply after Stop and Start and affect future records; existing files are unchanged. File viewing recognizes both level styles and records using `**SEVERITY**`. Timestamp merging uses the first timestamp in each record and rejects records saved without a timestamp.

`application.log` in the standard application data folder records internal diagnostics separately. Bind failures, oversized messages, client limits, idle disconnections, and file errors are shown in the window. File-write failure stops the receiver and reports the error. TCP messages over the configured limit close that client; oversized UDP datagrams are rejected. A bounded display queue applies backpressure to reception; UDP may lose datagrams under load. Stop finishes data already read by the receiver and flushes buffered partial TCP lines; clients should finish sending before Stop.

**Preferences > Log Files > Truncate application log** immediately clears the current `application.log` and reports success or failure in Preferences. Application logging continues; received-message logs and rotated backups are kept. This action does not require **OK**, and **Cancel** cannot restore cleared entries.

## Command-line overrides

```bash
python log_scope.py --help
python log_scope.py --version
```

`--auto_start` starts listening when the main window opens. Without this flag, LogScope uses the saved **Start listening on launch** preference, which defaults to off.

`--host`, `--port`, and `--protocol` override saved socket settings. All command-line overrides apply to the current run. Saving Preferences persists the settings shown in the dialog.

## Help

**Help > Help** opens the bundled [user guide](assets/help.html). Screenshot slots and insertion instructions are prepared in [assets/help-images/README.md](assets/help-images/README.md). **Help > About** shows application details and the version from the version manifest.

## Tests

Run the complete suite, including real loopback sockets, file persistence/rotation, first-launch setup, Preferences, client tabs, search and filters, file previews, timestamp merging, rich text, and Qt window lifecycle:

```bash
python -m unittest discover -s tests -v
```

Tests select Qt's offscreen platform by default and use temporary configuration, state, and log folders. They require permission to create TCP/UDP loopback sockets. Native appearance, firewall behavior, and device interoperability still require testing on the target operating systems.

# LogScope — Home Network Audit development backlog

Started: 20 December 2026

Purpose: Collect practical improvements and new features identified during the home network audit. Keep the audit itself in `network-design.md`; implementation and release details belong in the LogScope project repository.

## Working conventions

- **P1** — directly supports an audit requirement or addresses an identified reliability/security gap.
- **P2** — useful operational or diagnostic improvement.
- **P3** — future idea, subject to a demonstrated need.
- Leave items unchecked until implemented, tested and verified against the intended use case. Record the date, relevant commit/version, tests and evidence when closing an item. An existing implementation awaiting verification is not a request to rewrite it.
- Priorities are provisional and can change as the audit progresses. Do not store credentials, keys or unredacted sensitive log data here.

## P1 — Current audit and verification

- [ ] **LS-001 — Network-device log ingestion.** Verify ASUS router events over TCP and UDP, including source attribution, origin/reception timestamps, severity and preservation of message content. Investigate whether the ONR, APs, NAS and Pi-hole offer suitable logging outputs; document supported and unsupported sources.
- [ ] **LS-002 — Standard Syslog severity handling.** Verify the eight standard severity levels (Emergency through Debug), independent application logging and received-event thresholds, and correct admission to display and recording at each threshold. Confirm that the startup level and every level change are recorded irrespective of the active filter, in the combined received log or the dedicated `server-events.log` in per-client mode.
- [ ] **LS-003 — Universal ingestion interoperability.** Verify existing RFC 3164/5424 Syslog, TCP framing, TLS, GELF and HTTP(S) receiver paths with representative senders as needed. Include malformed input, disconnects and message-size limits. Use only the protocols required by deployed devices.
- [ ] **LS-004 — Secure collector deployment.** Verify listener bindings, firewall restrictions, encrypted transport and client authentication where supported. Do not expose unauthenticated listeners to the Internet. Document which devices require trusted-LAN transport.

## P2 — Improvements and integration

- [ ] **LS-005 — NetworkMonitor event integration.** Receive structured, standard Syslog events for outages, recoveries, latency breaches, DNS failures and future audit checks. Preserve target identity, probe type, timestamps, severity and a stable event identifier. Suppress repetitive events without suppressing meaningful state transitions.
- [ ] **LS-006 — Event correlation.** Make it easy to relate NetworkMonitor events to router, NAS and other device logs by time range and device identity. Assess existing search, filtering and log merging before designing extensions. 22 December 2026 — owner confirms existing log joining; use this to correlate native NetworkMonitor triggered incident exports (NM-018) with remote syslog rather than design a new join facility. Verify preservation of original timestamps/identities, deterministic time ordering, handling of delayed or duplicate events and compatibility with existing joins.
- [ ] **LS-007 — Logging coverage and collector health.** Identify expected log sources, their last event times and receiver health; distinguish an idle source from a source with confirmed loss of connectivity. Test handling of queue overflow, rejected messages and receiver restart.
- [ ] **LS-008 — Log retention and audit evidence.** Verify current rotation and file controls under sustained traffic. Assess per-source retention needs, timestamp-based evidence export, disk capacity safeguards and restart recovery.

- [ ] **LS-010 — Content-based noise filtering and event aggregation.** 22 December 2026 — owner identified repetitive ASUS WAN firewall drops of benign ONR multicast traffic as log noise. Support precisely scoped per-sender match rules against parsed fields and/or message content, independent of severity filtering. Example: sender 10.10.0.1 AND DROP AND IN=eth1 AND SRC=192.168.1.254 AND DST=224.0.0.1 AND PROTO=2. Offer reversible display-only suppression (raw recording retained by default), aggregation with occurrence count and first/last timestamps, and explicit separate recording/retention policy if desired. Show suppressed/aggregated counts, preserve unconditional audit events, log creation/change/deactivation of filter rules, and provide preview/test and raw-event access. Never change severity or firewall rules merely to reduce log noise. Test exact field boundaries, AND/OR composition, false matches, malformed messages, multiple sources, rule changes, and chronological merge/export preserving raw evidence. P2 provisional; check existing features before implementing.

## P3 — Future ideas

- [ ] **LS-009 — Unattended collector operation.** Assess a headless/service deployment if continuous reception is needed while the GUI is closed. Retain desktop access for viewing and analysis. Owner is considering a Synology container as the permanent collector instead of the DHCP-addressed development Mac (10.10.0.115). Evaluate separation of receiver/persistence from Qt presentation, container packaging, persistent log volumes, bounded resource/retention settings, restart behaviour, LAN-only listener exposure and remote desktop access to logs; avoid disturbing Pi-hole on the NAS. Deployment decision deferred on 20 December 2026; no implementation or migration authorised yet.

## Initial implementation observations — 20 December 2026

The local LogScope checkout already contains implementations and automated test coverage for multiple ingestion transports/formats, standard severity admission and unconditional threshold audit events (including `server-events.log`). See `core/messages.py`, `core/server.py`, `core/config.py`, `common/logger.py`, `tests/test_ingestion.py` and `tests/test_severity.py`. LS-001 through LS-003 are primarily verification tasks, not instructions to reimplement those functions. ASUS UDP/TCP reception was reported working; no new tests or live checks were run when creating this backlog. During the audit on 20 December 2026, the owner reported ASUS remote syslog destination `10.10.0.115:5514`; verify the effective transport, stable collector address, sender attribution, timestamps and dropped-firewall-packet events under LS-001/LS-004/LS-007.

## Completed and verified

Move completed items here with their completion date, version/commit and a concise test/evidence reference.

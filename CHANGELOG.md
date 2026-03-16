# Changelog

All notable changes to BondFlow are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
Versioning follows [Semantic Versioning](https://semver.org/).

---

## [Unreleased]

### Planned
- Bandwidth scheduler (limit speed during peak hours)
- Per-download proxy support
- System tray integration

---

## [0.1.0] - 2026-03-16

### Added
- **Core download engine** — HTTP Range-request chunking with socket binding
  per network interface
- **Multi-interface bonding** — Ethernet + Wi-Fi (or any two interfaces) used
  simultaneously for maximum download speed
- **Intelligent routing (Phase 3)**
  - Weighted chunk distribution based on measured interface speed ratio
  - Dynamic rebalancing every 4 seconds during active downloads
  - Interface speed & latency test (ICMP ping with TCP fallback)
- **GUI** (CustomTkinter)
  - Interface selection with automatic type detection [E] / [W] / [M] / [VPN]
  - VPN and virtual interfaces filtered from auto-selection
  - Real-time speed graph (Interface A / B / Total)
  - Progress bar with per-interface statistics
  - Scrollable download log
  - Download history table
  - Dark / Light mode toggle
  - Drag & drop URL support
  - Settings window (chunk size, workers, output directory, appearance)
- **Auto-updater** — checks GitHub Releases on startup, notifies user
- **CLI mode** — `--list-interfaces`, `--url`, `--output`, `--iface-a/b`
- **GitHub Actions** — automatic `.exe` build on push/tag
- **MIT License**

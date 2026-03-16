# BondFlow

**Download faster by using two internet connections at once.**

BondFlow splits HTTP downloads into chunks and routes them across two network
interfaces simultaneously — for example, your Ethernet cable **and** a Wi-Fi
hotspot from your phone. Each connection handles its share of the file in
parallel, and BondFlow reassembles everything automatically.

![BondFlow screenshot](assets/screenshot.png)

[![Build](https://github.com/HrasekCZ/bondflow/actions/workflows/build.yml/badge.svg)](https://github.com/HrasekCZ/bondflow/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Windows](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4)](https://github.com/HrasekCZ/bondflow/releases)

---

## Features

- **Dual-interface bonding** — Ethernet + Wi-Fi, two Wi-Fi adapters, cable + mobile hotspot
- **HTTP Range requests** — parallel chunk downloads, each bound to a specific interface
- **Intelligent routing** — measures each interface's speed, assigns proportionally more data to the faster one; rebalances every 4 seconds
- **Real-time speed graph** — live per-interface throughput visualisation
- **Download history** — track completed downloads with speed and duration stats
- **Auto-updater** — notifies you when a new version is available on GitHub
- **Dark / Light mode** — native CustomTkinter theming
- **Drag & drop** — drop a URL straight onto the window

---

## Requirements

- Windows 10 or Windows 11 (64-bit)
- Two active network interfaces with different IP addresses
- The download server must support HTTP Range requests (most do)

---

## Installation

### Option 1 — Download the installer (recommended)

1. Go to [Releases](https://github.com/HrasekCZ/bondflow/releases/latest)
2. Download `BondFlow-Setup-x.x.x.exe`
3. Run the installer — BondFlow is added to your Start Menu and Desktop

### Option 2 — Portable .exe

Download `BondFlow.exe` from the latest release and run it directly — no installation needed.

### Option 3 — Run from source

```bash
git clone https://github.com/HrasekCZ/bondflow.git
cd bondflow
pip install -r requirements.txt
python main.py
```

---

## How to use

1. **Select interfaces** — BondFlow auto-detects your active adapters.
   Pick one Ethernet-type `[E]` and one Wi-Fi `[W]` interface.

2. **Test interfaces** *(optional but recommended)* — Click **Test interfaces**
   to measure the speed of each connection. BondFlow will weight the download
   accordingly.

3. **Paste a URL** — Any direct download link. Drag & drop also works.

4. **Choose output location** — Click **Browse** or type a folder/filename.

5. **Start Download** — Watch the speed graph. Both interfaces show their
   individual contribution in real time.

---

## CLI mode

```bash
# List detected interfaces
python main.py --list-interfaces

# Download via two specific interfaces
python main.py \
  --url "http://example.com/bigfile.zip" \
  --output bigfile.zip \
  --iface-a 192.168.1.10 \
  --iface-b 10.0.0.5 \
  --chunk-mb 4
```

---

## Building from source

```bash
pip install pyinstaller
python build/build.py
# Output: dist/BondFlow.exe
```

To build the Windows installer (requires [Inno Setup 6](https://jrsoftware.org/isinfo.php)):

```
iscc build\setup.iss
# Output: build\Output\BondFlow-Setup-x.x.x.exe
```

---

## Contributing

Contributions are welcome! Please open an issue first to discuss what you'd
like to change.

1. Fork the repository
2. Create a feature branch: `git checkout -b feature/my-feature`
3. Commit your changes: `git commit -m "Add my feature"`
4. Push the branch: `git push origin feature/my-feature`
5. Open a Pull Request

---

## License

[MIT](LICENSE) — free to use, modify, and distribute.

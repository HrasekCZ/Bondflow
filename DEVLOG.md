# BondFlow — Dev Log

## Status
Poslední aktualizace: 16.03.2026 — Session 1 (KOMPLETNÍ)

## Dokončené fáze
- [x] Fáze 1 — Core download engine (16.03.2026)
- [x] Fáze 2 — GUI (16.03.2026)
- [x] Fáze 3 — Inteligentní routing (16.03.2026)
- [x] Fáze 4 — Publish readiness (16.03.2026)

## Aktuální stav — VŠECHNY FÁZE DOKONČENY

### Fáze 1 — Core download engine
- Detekce síťových interfaců (psutil) — název, IP, stav, rychlost NIC
- HTTP Range request chunking + socket binding (urllib3 PoolManager source_address)
- Paralelní stahování chunků (ThreadPoolExecutor, max 4 workers)
- SpeedTracker — rolling window rychlost per interface
- Assembly: seřazení chunků → výsledný soubor + ověření velikosti
- Fallback: single-stream pokud server Range nepodporuje
- **Otestováno:** 100 MB soubor, Ethernet + Wi-Fi, 25 chunků, integrita OK

### Fáze 2 — GUI
- CustomTkinter dark/light mode + přepínač
- Dropdown výběr Interface A + B s automatickým rozpoznáním typu [E]/[W]/[M]/[VPN]/[V]
- VPN a virtuální interfacy automaticky přeskočeny při auto-výběru
- URL input + drag & drop + Browse dialog
- Start/Stop tlačítka + status label
- Progress bar + statistické labely (%, A/B/Total rychlost, chunks)
- Real-time speed graph (Canvas, 3 série, auto-scale Y-osy)
- Log okno (timestamp, max 500 řádků)
- Historie stahování (tabulka)
- Tabview: Speed Graph | Log | History
- Settings okno (chunk size, workers, output dir, appearance) -> ~/.bondflow/settings.json
- Interface test tlačítko (monitor.py v threadu)
- Auto-updater notifikace (GitHub Releases API, async)

### Fáze 3 — Inteligentní routing
- Vážené přidělování chunků: rychlejší interface dostane větší chunky
  - Poměr A/B nastavitelný z výsledků testu nebo dynamicky z měření
- Dynamický rebalancing každé 4 sekundy:
  - Měří aktuální průtok A a B (SpeedTracker)
  - Přepočítá poměr; pokud se liší o >20%, přeřadí zbývající (nezahájené) chunky
- Test interfaces -> výsledek se uloží jako _measured_ratio v GUI
- Log hlásí A/B ratio a procenta přidělení po testu

### Fáze 4 — Publish readiness
- `.github/workflows/build.yml` — GitHub Actions CI/CD
  - Trigger: push na main, tag v*.*.*, PR
  - Build job: checkout -> Python 3.11 -> pip install -> PyInstaller
  - Release job: automaticky vytvoří GitHub Release s .exe při tagu
- `build/build.py` — PyInstaller build script (--onefile --windowed)
- `build/setup.iss` — Inno Setup installer script
  - Start Menu shortcut + Desktop shortcut
  - Uninstaller + cleanup ~/.bondflow
- `LICENSE` — MIT
- `CHANGELOG.md` — Keep a Changelog formát
- `README.md` — veřejný GitHub README s badges, screenshoty, instrukcemi

## Architektura

```
main.py                    CLI + GUI entry point
version.py                 APP_NAME, VERSION, GITHUB_REPO
requirements.txt           Závislosti
LICENSE                    MIT licence
CHANGELOG.md               Historie verzí
README.md                  Veřejný GitHub README

core/
  interfaces.py            NetworkInterface, get_interfaces(), _detect_iface_type()
  downloader.py            Downloader, chunking, socket binding, rebalancing
  monitor.py               measure_latency(), measure_download_speed(), test_interfaces()
  updater.py               check_for_update(), check_for_update_async()

gui/
  app.py                   BondFlowApp -- hlavní okno
  components.py            SpeedGraph, LogBox, HistoryTable
  settings.py              AppSettings (JSON), SettingsWindow

build/
  build.py                 PyInstaller build script
  setup.iss                Inno Setup script

.github/workflows/
  build.yml                GitHub Actions CI/CD

assets/
  icon.ico                 (chybí -- nutno dodat)
  screenshot.png           (chybí -- nutno pořídit)
```

## Jak spustit

```bash
pip install -r requirements.txt
python main.py

# CLI
python main.py --list-interfaces
python main.py --url "http://speedtest.tele2.net/100MB.zip" \
               --output output.zip --iface-a 10.0.0.24 --iface-b 10.101.28.132

# Build .exe
python build/build.py
```

## Před publikací na GitHub -- TODO

1. Přidat `assets/icon.ico` (16x16 az 256x256)
2. Pořídit screenshot GUI -> `assets/screenshot.png`
3. Aktualizovat `version.py` -- GITHUB_REPO na skutečný username/repo
4. Aktualizovat `build/setup.iss` a `README.md` -- your-username nahradit
5. `git init && git add . && git commit -m "Initial release v0.1.0"`
6. Vytvořit GitHub repo, push, tag `v0.1.0`
7. GitHub Actions automaticky buildne a publishne .exe

## Závislosti (nainstalované)
- requests, urllib3, psutil, icmplib
- customtkinter, Pillow, tkinterdnd2

## Nastavení uloženo do
~/.bondflow/settings.json

## Známé problémy
- Windows cp1250 terminal: CLI progress bar pouziva ASCII (#/-)
- Cloudflare speed test URL nepodporuje Range -- pouzivej speedtest.tele2.net
- icmplib ping vyzaduje admin prava -- fallback TCP RTT funguje bez admina
- assets/icon.ico a screenshot.png chybi

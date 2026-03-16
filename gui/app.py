"""
BondFlow main application window.

Layout (top → bottom):
  ┌─ Header bar (title, version, theme toggle) ─────────────────┐
  ├─ Interface selection row (A + B dropdowns + Test button) ────┤
  ├─ URL + Output row ───────────────────────────────────────────┤
  ├─ Action row (Start / Stop / Settings) ──────────────────────┤
  ├─ Progress bar + stats labels ───────────────────────────────┤
  ├─ Speed graph ────────────────────────────────────────────────┤
  ├─ Log box ────────────────────────────────────────────────────┤
  └─ History table (tabview second tab) ───────────────────────-─┘
"""

import time
import logging
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from typing import Optional

import customtkinter as ctk

from version import APP_NAME, VERSION
from core.interfaces import get_interfaces, NetworkInterface, validate_interface_pair
from core.downloader import Downloader, DownloadProgress
from gui.components import SpeedGraph, LogBox, HistoryTable, HistoryEntry, _fmt_bytes, _fmt_speed
from gui.settings import AppSettings, SettingsWindow

logger = logging.getLogger(__name__)

# ── Appearance defaults ───────────────────────────────────────────────────────
ctk.set_default_color_theme("blue")


class BondFlowApp:
    """
    Top-level application controller.

    Creates the CTk root window and all child widgets, wires up
    callbacks between the GUI and the Downloader core.
    """

    # Poll interval for drag-drop URL detection (ms)
    _POLL_MS = 400

    def __init__(self) -> None:
        self._settings = AppSettings.load()
        ctk.set_appearance_mode(self._settings.appearance_mode)

        self._root = ctk.CTk()
        self._root.title(f"{APP_NAME}  v{VERSION}")
        self._root.geometry("860x740")
        self._root.minsize(720, 620)

        self._interfaces: list[NetworkInterface] = []
        self._iface_a: Optional[NetworkInterface] = None
        self._iface_b: Optional[NetworkInterface] = None
        self._downloader: Optional[Downloader] = None
        self._download_start_time: float = 0.0
        self._total_downloaded: int = 0
        self._measured_ratio: float = 1.0  # A/B speed ratio from last interface test

        self._build_ui()
        self._refresh_interfaces()
        self._setup_drag_drop()
        self._check_for_update_async()

    # ── Public ────────────────────────────────────────────────────────────────

    def run(self) -> None:
        """Start the Tk event loop."""
        self._root.mainloop()

    # ── UI Construction ───────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = self._root
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(6, weight=1)  # tabview expands

        # ── Header ──────────────────────────────────────────────────────────
        header = ctk.CTkFrame(root, corner_radius=0, fg_color=("gray85", "gray15"))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            header,
            text=f"  {APP_NAME}",
            font=("Segoe UI", 20, "bold"),
        ).grid(row=0, column=0, padx=12, pady=10, sticky="w")

        ctk.CTkLabel(
            header,
            text=f"v{VERSION}  —  Multi-interface download bonding",
            font=("Segoe UI", 11),
            text_color="gray60",
        ).grid(row=0, column=1, padx=8, sticky="w")

        self._theme_btn = ctk.CTkButton(
            header,
            text="Light",
            width=70,
            command=self._toggle_theme,
        )
        self._theme_btn.grid(row=0, column=2, padx=12, pady=10)

        ctk.CTkButton(
            header,
            text="Settings",
            width=80,
            command=self._open_settings,
        ).grid(row=0, column=3, padx=(0, 12), pady=10)

        # ── Interface selection ──────────────────────────────────────────────
        iface_frame = ctk.CTkFrame(root)
        iface_frame.grid(row=1, column=0, sticky="ew", padx=12, pady=(10, 4))
        iface_frame.grid_columnconfigure((1, 3), weight=1)

        ctk.CTkLabel(iface_frame, text="Interface A:").grid(row=0, column=0, padx=(12, 6), pady=10)
        self._iface_a_var = ctk.StringVar(value="— select —")
        self._iface_a_menu = ctk.CTkOptionMenu(
            iface_frame,
            variable=self._iface_a_var,
            values=["— select —"],
            command=self._on_iface_a_changed,
            width=260,
        )
        self._iface_a_menu.grid(row=0, column=1, padx=6, pady=10, sticky="ew")

        ctk.CTkLabel(iface_frame, text="Interface B:").grid(row=0, column=2, padx=(16, 6), pady=10)
        self._iface_b_var = ctk.StringVar(value="— select —")
        self._iface_b_menu = ctk.CTkOptionMenu(
            iface_frame,
            variable=self._iface_b_var,
            values=["— select —"],
            command=self._on_iface_b_changed,
            width=260,
        )
        self._iface_b_menu.grid(row=0, column=3, padx=6, pady=10, sticky="ew")

        self._test_btn = ctk.CTkButton(
            iface_frame,
            text="Test interfaces",
            width=130,
            command=self._test_interfaces,
        )
        self._test_btn.grid(row=0, column=4, padx=(12, 12), pady=10)

        ctk.CTkButton(
            iface_frame,
            text="Refresh",
            width=80,
            fg_color="gray40",
            command=self._refresh_interfaces,
        ).grid(row=0, column=5, padx=(0, 12), pady=10)

        # ── URL + Output ─────────────────────────────────────────────────────
        url_frame = ctk.CTkFrame(root)
        url_frame.grid(row=2, column=0, sticky="ew", padx=12, pady=4)
        url_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(url_frame, text="URL:").grid(row=0, column=0, padx=(12, 6), pady=8)
        self._url_var = ctk.StringVar()
        self._url_entry = ctk.CTkEntry(url_frame, textvariable=self._url_var, placeholder_text="https://…")
        self._url_entry.grid(row=0, column=1, padx=6, pady=8, sticky="ew")

        ctk.CTkLabel(url_frame, text="Save to:").grid(row=1, column=0, padx=(12, 6), pady=(0, 8))
        out_row = ctk.CTkFrame(url_frame, fg_color="transparent")
        out_row.grid(row=1, column=1, padx=6, pady=(0, 8), sticky="ew")
        out_row.grid_columnconfigure(0, weight=1)

        self._output_var = ctk.StringVar(value=self._settings.output_dir)
        self._output_entry = ctk.CTkEntry(out_row, textvariable=self._output_var)
        self._output_entry.grid(row=0, column=0, sticky="ew")
        ctk.CTkButton(out_row, text="Browse", width=80,
                       command=self._browse_output).grid(row=0, column=1, padx=(6, 0))

        # ── Action buttons ───────────────────────────────────────────────────
        action_frame = ctk.CTkFrame(root, fg_color="transparent")
        action_frame.grid(row=3, column=0, sticky="ew", padx=12, pady=4)

        self._start_btn = ctk.CTkButton(
            action_frame,
            text="Start Download",
            width=160,
            height=38,
            font=("Segoe UI", 13, "bold"),
            command=self._start_download,
        )
        self._start_btn.pack(side="left", padx=(0, 8))

        self._stop_btn = ctk.CTkButton(
            action_frame,
            text="Stop",
            width=90,
            height=38,
            fg_color="#C0392B",
            hover_color="#922B21",
            state="disabled",
            command=self._stop_download,
        )
        self._stop_btn.pack(side="left")

        self._status_label = ctk.CTkLabel(
            action_frame,
            text="Ready",
            font=("Segoe UI", 11),
            text_color="gray60",
        )
        self._status_label.pack(side="left", padx=16)

        # ── Progress bar + stats ─────────────────────────────────────────────
        prog_frame = ctk.CTkFrame(root)
        prog_frame.grid(row=4, column=0, sticky="ew", padx=12, pady=4)
        prog_frame.grid_columnconfigure(0, weight=1)

        self._progress = ctk.CTkProgressBar(prog_frame, height=16)
        self._progress.set(0)
        self._progress.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))

        stats_row = ctk.CTkFrame(prog_frame, fg_color="transparent")
        stats_row.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))
        for col in range(5):
            stats_row.grid_columnconfigure(col, weight=1)

        self._stat_vars = {
            "percent": ctk.StringVar(value="0%"),
            "speed_a": ctk.StringVar(value="A: 0 B/s"),
            "speed_b": ctk.StringVar(value="B: 0 B/s"),
            "total":   ctk.StringVar(value="Total: 0 B/s"),
            "chunks":  ctk.StringVar(value="Chunks: 0/0"),
        }
        colors = {"speed_a": "#4A90D9", "speed_b": "#50C878", "total": "#FF8C00"}
        for col, (key, var) in enumerate(self._stat_vars.items()):
            color = colors.get(key, None)
            ctk.CTkLabel(stats_row, textvariable=var, font=("Segoe UI", 10),
                          text_color=color).grid(row=0, column=col, sticky="w")

        # ── Tabview: Graph | Log | History ───────────────────────────────────
        self._tabview = ctk.CTkTabview(root)
        self._tabview.grid(row=5, column=0, sticky="nsew", padx=12, pady=(4, 8))
        root.grid_rowconfigure(5, weight=1)

        tab_graph   = self._tabview.add("Speed Graph")
        tab_log     = self._tabview.add("Log")
        tab_history = self._tabview.add("History")

        # Speed graph tab
        tab_graph.grid_columnconfigure(0, weight=1)
        tab_graph.grid_rowconfigure(0, weight=1)
        self._speed_graph = SpeedGraph(tab_graph, height=180)
        self._speed_graph.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

        # Log tab
        tab_log.grid_columnconfigure(0, weight=1)
        tab_log.grid_rowconfigure(0, weight=1)
        self._log_box = LogBox(tab_log)
        self._log_box.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        ctk.CTkButton(tab_log, text="Clear log", width=90,
                       command=self._log_box.clear).grid(row=1, column=0, sticky="e", padx=8, pady=4)

        # History tab
        tab_history.grid_columnconfigure(0, weight=1)
        tab_history.grid_rowconfigure(0, weight=1)
        self._history_table = HistoryTable(tab_history)
        self._history_table.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        ctk.CTkButton(tab_history, text="Clear history", width=100,
                       command=self._history_table.clear).grid(row=1, column=0, sticky="e", padx=8, pady=4)

    # ── Interface management ──────────────────────────────────────────────────

    def _refresh_interfaces(self) -> None:
        """Re-enumerate interfaces and repopulate dropdowns."""
        self._interfaces = get_interfaces()
        # Show all interfaces in dropdowns, but auto-select only bondable ones
        names = [iface.display_name for iface in self._interfaces]
        if not names:
            names = ["No interfaces found"]

        self._iface_a_menu.configure(values=names)
        self._iface_b_menu.configure(values=names)

        # Auto-select first two bondable interfaces (skip VPN/virtual)
        bondable = [iface for iface in self._interfaces if iface.is_bondable]
        if len(bondable) >= 1:
            self._iface_a_var.set(bondable[0].display_name)
            self._iface_a = bondable[0]
        if len(bondable) >= 2:
            self._iface_b_var.set(bondable[1].display_name)
            self._iface_b = bondable[1]

        types_str = ", ".join(f"{i.name} [{i.iface_type}]" for i in self._interfaces)
        self._log(f"Found {len(self._interfaces)} interface(s): {types_str}")

    def _on_iface_a_changed(self, value: str) -> None:
        self._iface_a = self._find_iface_by_display(value)

    def _on_iface_b_changed(self, value: str) -> None:
        self._iface_b = self._find_iface_by_display(value)

    def _find_iface_by_display(self, display: str) -> Optional[NetworkInterface]:
        for iface in self._interfaces:
            if iface.display_name == display:
                return iface
        return None

    # ── Download control ──────────────────────────────────────────────────────

    def _start_download(self) -> None:
        url = self._url_var.get().strip()
        output_path_str = self._output_var.get().strip()

        if not url:
            self._show_error("Please enter a URL.")
            return
        if not self._iface_a or not self._iface_b:
            self._show_error("Please select both interfaces.")
            return

        ok, reason = validate_interface_pair(self._iface_a, self._iface_b)
        if not ok:
            self._show_error(reason)
            return

        # Determine output file path
        output_path = Path(output_path_str)
        if output_path.is_dir():
            filename = url.rstrip("/").split("/")[-1] or "download"
            if "?" in filename:
                filename = filename.split("?")[0]
            if not filename:
                filename = "download.bin"
            output_path = output_path / filename
        elif not output_path.suffix:
            filename = url.rstrip("/").split("/")[-1] or "download.bin"
            output_path = output_path.parent / filename

        chunk_bytes = self._settings.chunk_mb * 1024 * 1024

        self._downloader = Downloader(
            self._iface_a,
            self._iface_b,
            chunk_size=chunk_bytes,
            max_workers=self._settings.max_workers,
            progress_cb=self._on_progress,
            speed_ratio=self._measured_ratio,
        )

        self._download_start_time = time.monotonic()
        self._total_downloaded = 0
        self._current_url = url
        self._current_output = output_path

        self._start_btn.configure(state="disabled")
        self._stop_btn.configure(state="normal")
        self._progress.set(0)
        self._speed_graph.reset()
        self._set_status(f"Downloading to {output_path.name}…")
        self._log(f"Starting download: {url}")
        self._log(f"Interfaces: {self._iface_a}  +  {self._iface_b}")
        self._log(f"Output: {output_path}")

        self._downloader.start(url, output_path)

    def _stop_download(self) -> None:
        if self._downloader:
            self._downloader.stop()
            self._set_status("Stopping…")
            self._log("Stop requested by user.")

    def _on_progress(self, p: DownloadProgress) -> None:
        """Called from downloader thread — schedule GUI update on main thread."""
        self._root.after(0, self._apply_progress, p)

    def _apply_progress(self, p: DownloadProgress) -> None:
        """Apply progress update on the Tk main thread."""
        self._progress.set(p.percent / 100)
        self._speed_graph.push(p.speed_a, p.speed_b, p.speed_total)
        self._total_downloaded = p.downloaded_bytes

        self._stat_vars["percent"].set(f"{p.percent:.1f}%")
        self._stat_vars["speed_a"].set(f"A: {_fmt_speed(p.speed_a)}")
        self._stat_vars["speed_b"].set(f"B: {_fmt_speed(p.speed_b)}")
        self._stat_vars["total"].set(f"Total: {_fmt_speed(p.speed_total)}")
        self._stat_vars["chunks"].set(f"Chunks: {p.finished_chunks}/{p.total_chunks}")

        if p.is_done:
            self._on_download_done(p)

    def _on_download_done(self, p: DownloadProgress) -> None:
        """Handle download completion."""
        duration = time.monotonic() - self._download_start_time
        self._start_btn.configure(state="normal")
        self._stop_btn.configure(state="disabled")

        if p.error:
            self._set_status(f"Error: {p.error}", color="#E05555")
            self._log(f"ERROR: {p.error}")
            status = "Error"
        elif self._downloader and self._downloader._stop_event.is_set():
            self._set_status("Cancelled", color="#888")
            self._log("Download cancelled.")
            status = "Cancelled"
        else:
            self._set_status("Done!", color="#50C878")
            self._log(f"Download complete: {self._current_output}")
            status = "Done"

        avg_speed = p.downloaded_bytes / max(duration, 0.1)
        self._history_table.add_entry(HistoryEntry(
            url=self._current_url,
            filename=self._current_output.name,
            size_bytes=p.downloaded_bytes,
            avg_speed_bps=avg_speed,
            duration_sec=duration,
            status=status,
        ))

    # ── Output path ───────────────────────────────────────────────────────────

    def _browse_output(self) -> None:
        url = self._url_var.get().strip()
        default_name = url.rstrip("/").split("/")[-1] if url else "download"
        if "?" in default_name:
            default_name = default_name.split("?")[0]

        path = filedialog.asksaveasfilename(
            initialdir=self._settings.output_dir,
            initialfile=default_name or "download",
            title="Save download as",
        )
        if path:
            self._output_var.set(path)

    # ── Interface test ────────────────────────────────────────────────────────

    def _test_interfaces(self) -> None:
        if not self._iface_a or not self._iface_b:
            self._show_error("Select both interfaces first.")
            return
        self._test_btn.configure(state="disabled", text="Testing…")
        self._log(f"Testing {self._iface_a.name} and {self._iface_b.name}…")

        def _run():
            from core.monitor import test_interfaces
            stats_a, stats_b = test_interfaces(
                self._iface_a, self._iface_b,
                progress_cb=lambda msg: self._root.after(0, self._log, msg),
            )
            self._root.after(0, self._show_test_results, stats_a, stats_b)

        threading.Thread(target=_run, daemon=True).start()

    def _show_test_results(self, stats_a, stats_b) -> None:
        self._test_btn.configure(state="normal", text="Test interfaces")
        for stats in (stats_a, stats_b):
            lat = f"{stats.latency_ms:.1f} ms" if stats.latency_ms >= 0 else "N/A"
            spd = f"{stats.download_mbps:.1f} Mbit/s" if stats.download_mbps >= 0 else "N/A"
            self._log(f"{stats.interface_name} ({stats.ip}): latency={lat}  speed={spd}")

        # Update speed ratio for weighted chunk distribution
        spd_a = stats_a.download_mbps
        spd_b = stats_b.download_mbps
        if spd_a > 0 and spd_b > 0:
            self._measured_ratio = spd_a / spd_b
            pct_a = round(self._measured_ratio / (1 + self._measured_ratio) * 100)
            self._log(
                f"Speed ratio A/B = {self._measured_ratio:.2f} "
                f"(A gets ~{pct_a}% of data, B gets ~{100 - pct_a}%)"
            )
            self._set_status(
                f"Interfaces tested: A={spd_a:.1f} Mbit/s, B={spd_b:.1f} Mbit/s",
                color="#50C878",
            )

    # ── Theme toggle ──────────────────────────────────────────────────────────

    def _toggle_theme(self) -> None:
        current = ctk.get_appearance_mode()
        new_mode = "Light" if current == "Dark" else "Dark"
        ctk.set_appearance_mode(new_mode)
        self._theme_btn.configure(text="Dark" if new_mode == "Light" else "Light")
        self._settings.appearance_mode = new_mode
        self._settings.save()

    # ── Settings ──────────────────────────────────────────────────────────────

    def _open_settings(self) -> None:
        SettingsWindow(self._root, self._settings, on_save=self._on_settings_saved)

    def _on_settings_saved(self, settings: AppSettings) -> None:
        self._settings = settings
        self._log("Settings saved.")

    # ── Drag & drop ───────────────────────────────────────────────────────────

    def _setup_drag_drop(self) -> None:
        """
        Enable drag-and-drop of URLs/files onto the URL entry field.
        Uses tkinterdnd2 if available, otherwise skips gracefully.
        """
        try:
            from tkinterdnd2 import DND_FILES, DND_TEXT  # type: ignore

            def _handle_drop(event) -> None:
                data = event.data.strip()
                # Strip curly braces added by tkdnd for paths with spaces
                if data.startswith("{") and data.endswith("}"):
                    data = data[1:-1]
                if data.startswith("http://") or data.startswith("https://"):
                    self._url_var.set(data)
                    self._log(f"URL dropped: {data}")
                elif Path(data).exists():
                    self._output_var.set(data)
                    self._log(f"Path dropped: {data}")

            self._url_entry.drop_target_register(DND_TEXT, DND_FILES)
            self._url_entry.dnd_bind("<<Drop>>", _handle_drop)
            self._log_box.drop_target_register(DND_TEXT, DND_FILES)
            self._log_box._text.drop_target_register(DND_TEXT, DND_FILES)
        except Exception:
            # tkinterdnd2 not available or CTk root doesn't support DnD — skip
            pass

    # ── Auto-updater ──────────────────────────────────────────────────────────

    def _check_for_update_async(self) -> None:
        from core.updater import check_for_update_async

        def _on_result(info) -> None:
            if info and info.is_update_available:
                self._root.after(0, self._notify_update, info)

        check_for_update_async(_on_result)

    def _notify_update(self, info) -> None:
        self._log(
            f"Update available: v{info.latest_version} "
            f"(current: v{info.current_version}). "
            f"See: {info.download_url}"
        )
        # Show a non-blocking banner inside the status label
        self._status_label.configure(
            text=f"Update v{info.latest_version} available!",
            text_color="#FF8C00",
        )
        btn = ctk.CTkButton(
            self._root,
            text=f"Download v{info.latest_version}",
            width=180,
            command=lambda: __import__("core.updater", fromlist=["open_download_page"]).open_download_page(info),
        )
        btn.place(relx=0.99, rely=0.01, anchor="ne")

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _log(self, message: str) -> None:
        self._log_box.append(message)

    def _set_status(self, text: str, color: str = "gray60") -> None:
        self._status_label.configure(text=text, text_color=color)

    def _show_error(self, message: str) -> None:
        from tkinter import messagebox
        messagebox.showerror("BondFlow Error", message)
        self._log(f"ERROR: {message}")
        self._set_status(f"Error: {message}", color="#E05555")

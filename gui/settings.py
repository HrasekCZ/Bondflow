"""
BondFlow Settings window.

Opens as a Toplevel modal dialog. Reads/writes settings via the
AppSettings dataclass which is persisted to a JSON file.
"""

import json
import logging
from pathlib import Path
from dataclasses import dataclass, asdict, field

import customtkinter as ctk

logger = logging.getLogger(__name__)

SETTINGS_FILE = Path.home() / ".bondflow" / "settings.json"

DEFAULT_CHUNK_MB   = 4
DEFAULT_MAX_WORKERS = 4
DEFAULT_OUTPUT_DIR = str(Path.home() / "Downloads")


@dataclass
class AppSettings:
    """Persisted application settings."""

    chunk_mb: int = DEFAULT_CHUNK_MB
    max_workers: int = DEFAULT_MAX_WORKERS
    output_dir: str = DEFAULT_OUTPUT_DIR
    appearance_mode: str = "Dark"   # "Dark" | "Light" | "System"
    color_theme: str = "blue"       # customtkinter theme name

    @classmethod
    def load(cls) -> "AppSettings":
        """Load settings from disk, returning defaults on failure."""
        try:
            if SETTINGS_FILE.exists():
                data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        except Exception as exc:
            logger.warning("Could not load settings: %s", exc)
        return cls()

    def save(self) -> None:
        """Persist settings to disk."""
        try:
            SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            SETTINGS_FILE.write_text(
                json.dumps(asdict(self), indent=2), encoding="utf-8"
            )
        except Exception as exc:
            logger.warning("Could not save settings: %s", exc)


class SettingsWindow(ctk.CTkToplevel):
    """
    Modal settings dialog.

    Usage::
        win = SettingsWindow(parent, settings, on_save=callback)
        win.wait_window()
    """

    def __init__(self, parent, settings: AppSettings, on_save=None):
        super().__init__(parent)
        self.title("BondFlow — Settings")
        self.geometry("420x380")
        self.resizable(False, False)
        self.grab_set()  # modal

        self._settings = settings
        self._on_save = on_save
        self._build()

    def _build(self) -> None:
        s = self._settings
        pad = {"padx": 16, "pady": 6}

        # ── Chunk size ─────────────────────────────────────────────────────────
        ctk.CTkLabel(self, text="Chunk size (MB):", anchor="w").pack(fill="x", **pad)
        self._chunk_var = ctk.StringVar(value=str(s.chunk_mb))
        self._chunk_entry = ctk.CTkEntry(self, textvariable=self._chunk_var)
        self._chunk_entry.pack(fill="x", padx=16, pady=(0, 8))

        # ── Max parallel workers ───────────────────────────────────────────────
        ctk.CTkLabel(self, text="Parallel downloads (workers):", anchor="w").pack(fill="x", **pad)
        self._workers_var = ctk.StringVar(value=str(s.max_workers))
        self._workers_entry = ctk.CTkEntry(self, textvariable=self._workers_var)
        self._workers_entry.pack(fill="x", padx=16, pady=(0, 8))

        # ── Default output directory ───────────────────────────────────────────
        ctk.CTkLabel(self, text="Default output folder:", anchor="w").pack(fill="x", **pad)
        dir_row = ctk.CTkFrame(self, fg_color="transparent")
        dir_row.pack(fill="x", padx=16, pady=(0, 8))
        self._dir_var = ctk.StringVar(value=s.output_dir)
        ctk.CTkEntry(dir_row, textvariable=self._dir_var).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(dir_row, text="Browse", width=70, command=self._browse).pack(side="left", padx=(6, 0))

        # ── Appearance mode ────────────────────────────────────────────────────
        ctk.CTkLabel(self, text="Appearance:", anchor="w").pack(fill="x", **pad)
        self._mode_var = ctk.StringVar(value=s.appearance_mode)
        ctk.CTkOptionMenu(
            self,
            values=["Dark", "Light", "System"],
            variable=self._mode_var,
        ).pack(fill="x", padx=16, pady=(0, 16))

        # ── Buttons ────────────────────────────────────────────────────────────
        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=8)
        ctk.CTkButton(btn_row, text="Save", command=self._save).pack(side="right")
        ctk.CTkButton(btn_row, text="Cancel", fg_color="gray40",
                      command=self.destroy).pack(side="right", padx=(0, 8))

    def _browse(self) -> None:
        from tkinter import filedialog
        path = filedialog.askdirectory(initialdir=self._dir_var.get(), title="Select output folder")
        if path:
            self._dir_var.set(path)

    def _save(self) -> None:
        try:
            chunk = int(self._chunk_var.get())
            workers = int(self._workers_var.get())
            if chunk < 1 or workers < 1:
                raise ValueError
        except ValueError:
            from tkinter import messagebox
            messagebox.showerror("Error", "Chunk size and workers must be positive integers.")
            return

        self._settings.chunk_mb = chunk
        self._settings.max_workers = workers
        self._settings.output_dir = self._dir_var.get()
        self._settings.appearance_mode = self._mode_var.get()
        self._settings.save()

        ctk.set_appearance_mode(self._settings.appearance_mode)

        if self._on_save:
            self._on_save(self._settings)
        self.destroy()

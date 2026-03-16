"""
Reusable GUI components for BondFlow.

- SpeedGraph: Canvas-based real-time speed chart (interface A, B, total)
- LogBox: Scrollable read-only log widget
- HistoryTable: Download history using CTkScrollableFrame
"""

import time
import tkinter as tk
import customtkinter as ctk
from collections import deque
from dataclasses import dataclass, field
from typing import Optional


# ── Colour constants (resolve at runtime based on theme) ──────────────────────

def _clr(dark: str, light: str) -> str:
    """Return dark or light colour based on current appearance mode."""
    return dark if ctk.get_appearance_mode() == "Dark" else light


# ── SpeedGraph ────────────────────────────────────────────────────────────────

class SpeedGraph(ctk.CTkFrame):
    """
    A lightweight real-time line graph drawn on a tk.Canvas.

    Plots three series:
      - Interface A  (blue)
      - Interface B  (green)
      - Total        (orange)

    Call push(speed_a, speed_b, speed_total) to add a new data point.
    The graph auto-scales its Y-axis to the current max value.
    """

    HISTORY = 60          # data points to keep
    PADDING = 8           # px from canvas edge to plot area
    LINE_COLORS = {
        "a":     "#4A90D9",
        "b":     "#50C878",
        "total": "#FF8C00",
    }
    LABEL_COLORS = {
        "a":     "#4A90D9",
        "b":     "#50C878",
        "total": "#FF8C00",
    }

    def __init__(self, master, height: int = 140, **kwargs):
        super().__init__(master, **kwargs)
        self._history_a:     deque[float] = deque([0.0] * self.HISTORY, maxlen=self.HISTORY)
        self._history_b:     deque[float] = deque([0.0] * self.HISTORY, maxlen=self.HISTORY)
        self._history_total: deque[float] = deque([0.0] * self.HISTORY, maxlen=self.HISTORY)

        self._canvas = tk.Canvas(
            self,
            height=height,
            bg="#1a1a2e",
            highlightthickness=0,
        )
        self._canvas.pack(fill="both", expand=True, padx=2, pady=2)
        self._canvas.bind("<Configure>", lambda _e: self._redraw())

        # Legend
        legend = ctk.CTkFrame(self, fg_color="transparent")
        legend.pack(fill="x", padx=6, pady=(0, 4))
        for key, label in [("a", "Interface A"), ("b", "Interface B"), ("total", "Total")]:
            dot = tk.Label(legend, text="●", fg=self.LABEL_COLORS[key],
                           bg=self._canvas["bg"], font=("Segoe UI", 10))
            dot.pack(side="left")
            lbl = ctk.CTkLabel(legend, text=f" {label}   ", font=("Segoe UI", 10))
            lbl.pack(side="left")

    def push(self, speed_a: float, speed_b: float, speed_total: float) -> None:
        """Add a new speed sample (bytes/sec) and redraw."""
        self._history_a.append(speed_a)
        self._history_b.append(speed_b)
        self._history_total.append(speed_total)
        self._redraw()

    def reset(self) -> None:
        """Clear all history."""
        for dq in (self._history_a, self._history_b, self._history_total):
            dq.clear()
            dq.extend([0.0] * self.HISTORY)
        self._redraw()

    def _redraw(self) -> None:
        c = self._canvas
        c.delete("all")
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 10 or h < 10:
            return

        p = self.PADDING
        plot_w = w - 2 * p
        plot_h = h - 2 * p

        # Grid lines
        for i in range(1, 4):
            y = p + plot_h * i // 4
            c.create_line(p, y, w - p, y, fill="#2a2a4a", dash=(4, 4))

        # Y-axis max label
        peak = max(
            max(self._history_a, default=0),
            max(self._history_b, default=0),
            max(self._history_total, default=0),
            1,
        )
        c.create_text(p + 2, p + 2, text=_fmt_speed(peak), fill="#888", anchor="nw",
                      font=("Segoe UI", 8))

        # Draw each series
        for history, color in [
            (self._history_a,     self.LINE_COLORS["a"]),
            (self._history_b,     self.LINE_COLORS["b"]),
            (self._history_total, self.LINE_COLORS["total"]),
        ]:
            pts = list(history)
            if len(pts) < 2:
                continue
            step = plot_w / (len(pts) - 1)
            coords = []
            for i, val in enumerate(pts):
                x = p + i * step
                y = p + plot_h - (val / peak * plot_h)
                coords.extend([x, y])
            c.create_line(*coords, fill=color, width=2, smooth=True)


def _fmt_speed(bps: float) -> str:
    """Format bytes/sec as human-readable string."""
    if bps >= 1_000_000:
        return f"{bps / 1_000_000:.1f} MB/s"
    if bps >= 1_000:
        return f"{bps / 1_000:.0f} KB/s"
    return f"{bps:.0f} B/s"


# ── LogBox ────────────────────────────────────────────────────────────────────

class LogBox(ctk.CTkFrame):
    """
    Scrollable read-only text widget for download logs.
    """

    MAX_LINES = 500

    def __init__(self, master, height: int = 120, **kwargs):
        super().__init__(master, **kwargs)
        self._text = tk.Text(
            self,
            height=6,
            state="disabled",
            wrap="word",
            bg="#12121e",
            fg="#c0c0d0",
            font=("Consolas", 9),
            relief="flat",
            insertbackground="#c0c0d0",
            selectbackground="#3a3a5c",
        )
        scrollbar = ctk.CTkScrollbar(self, command=self._text.yview)
        self._text.configure(yscrollcommand=scrollbar.set)

        self._text.pack(side="left", fill="both", expand=True, padx=(4, 0), pady=4)
        scrollbar.pack(side="right", fill="y", padx=(0, 4), pady=4)

    def append(self, message: str) -> None:
        """Append a log line (timestamp prepended automatically)."""
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {message}\n"
        self._text.configure(state="normal")
        self._text.insert("end", line)
        # Trim excess lines
        lines = int(self._text.index("end-1c").split(".")[0])
        if lines > self.MAX_LINES:
            self._text.delete("1.0", f"{lines - self.MAX_LINES}.0")
        self._text.configure(state="disabled")
        self._text.see("end")

    def clear(self) -> None:
        """Clear all log content."""
        self._text.configure(state="normal")
        self._text.delete("1.0", "end")
        self._text.configure(state="disabled")


# ── HistoryTable ──────────────────────────────────────────────────────────────

@dataclass
class HistoryEntry:
    """One completed download record."""
    url: str
    filename: str
    size_bytes: int
    avg_speed_bps: float
    duration_sec: float
    status: str        # "Done" | "Error" | "Cancelled"
    timestamp: str = field(default_factory=lambda: time.strftime("%H:%M:%S"))


class HistoryTable(ctk.CTkScrollableFrame):
    """
    Scrollable table showing download history.

    Columns: Time | Filename | Size | Avg Speed | Duration | Status
    """

    HEADERS = ["Time", "File", "Size", "Avg Speed", "Duration", "Status"]
    COL_WIDTHS = [70, 220, 80, 100, 80, 70]

    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        self._rows: list[list[ctk.CTkLabel]] = []
        self._draw_header()

    def _draw_header(self) -> None:
        for col, (text, width) in enumerate(zip(self.HEADERS, self.COL_WIDTHS)):
            lbl = ctk.CTkLabel(
                self, text=text, width=width, anchor="w",
                font=("Segoe UI", 10, "bold"),
            )
            lbl.grid(row=0, column=col, padx=(4, 8), pady=(2, 4), sticky="w")

    def add_entry(self, entry: HistoryEntry) -> None:
        """Add a new row to the history table."""
        row_idx = len(self._rows) + 1
        size_str = _fmt_bytes(entry.size_bytes)
        speed_str = _fmt_speed(entry.avg_speed_bps)
        dur_str = f"{entry.duration_sec:.1f}s"
        status_color = {"Done": "#50C878", "Error": "#E05555", "Cancelled": "#888"}.get(
            entry.status, "#c0c0d0"
        )

        values = [
            entry.timestamp,
            entry.filename[:28] + "…" if len(entry.filename) > 28 else entry.filename,
            size_str,
            speed_str,
            dur_str,
            entry.status,
        ]
        row_labels = []
        for col, (val, width) in enumerate(zip(values, self.COL_WIDTHS)):
            color = status_color if col == 5 else None
            lbl = ctk.CTkLabel(
                self, text=val, width=width, anchor="w",
                font=("Segoe UI", 10),
                text_color=color,
            )
            lbl.grid(row=row_idx, column=col, padx=(4, 8), pady=1, sticky="w")
            row_labels.append(lbl)
        self._rows.append(row_labels)

    def clear(self) -> None:
        """Remove all history rows (keep header)."""
        for row in self._rows:
            for lbl in row:
                lbl.destroy()
        self._rows.clear()


def _fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n //= 1024
    return f"{n:.1f} TB"

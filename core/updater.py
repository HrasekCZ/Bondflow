"""
Auto-updater: checks GitHub Releases API for a newer BondFlow version.

Does NOT auto-install — only notifies the user and opens the download URL.
"""

import logging
import threading
import webbrowser
from typing import Optional, Callable
from dataclasses import dataclass

import requests

from version import VERSION, GITHUB_REPO

logger = logging.getLogger(__name__)

GITHUB_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
CHECK_TIMEOUT = 8  # seconds


@dataclass
class UpdateInfo:
    """Information about an available update."""

    current_version: str
    latest_version: str
    download_url: str
    release_notes: str
    is_update_available: bool


def _parse_version(v: str) -> tuple[int, ...]:
    """Parse 'v1.2.3' or '1.2.3' into (1, 2, 3)."""
    v = v.lstrip("v")
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return (0,)


def check_for_update() -> Optional[UpdateInfo]:
    """
    Query GitHub Releases API for the latest release.

    Returns:
        UpdateInfo if a newer version exists, None if up-to-date or on error.
    """
    try:
        resp = requests.get(GITHUB_API_URL, timeout=CHECK_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        logger.debug("Update check failed: %s", exc)
        return None

    latest_tag = data.get("tag_name", "")
    if not latest_tag:
        return None

    latest_tuple = _parse_version(latest_tag)
    current_tuple = _parse_version(VERSION)
    is_newer = latest_tuple > current_tuple

    # Find .exe asset download URL
    download_url = data.get("html_url", "")
    for asset in data.get("assets", []):
        if asset.get("name", "").endswith(".exe"):
            download_url = asset.get("browser_download_url", download_url)
            break

    release_notes = data.get("body", "")[:500]  # truncate for display

    return UpdateInfo(
        current_version=VERSION,
        latest_version=latest_tag.lstrip("v"),
        download_url=download_url,
        release_notes=release_notes,
        is_update_available=is_newer,
    )


def check_for_update_async(callback: Callable[[Optional[UpdateInfo]], None]) -> None:
    """
    Run update check in a background thread and call callback with result.

    Args:
        callback: Called with UpdateInfo (or None) when check completes.
    """
    def _run():
        info = check_for_update()
        callback(info)

    t = threading.Thread(target=_run, daemon=True, name="bondflow-updater")
    t.start()


def open_download_page(info: UpdateInfo) -> None:
    """Open the release download page in the default browser."""
    if info.download_url:
        webbrowser.open(info.download_url)

"""
Network interface latency and bandwidth monitoring.

Provides:
  - ICMP ping latency measurement (uses icmplib on Windows)
  - Bandwidth speed test via HTTP download probe
"""

import time
import logging
import threading
import requests
from typing import Optional
from dataclasses import dataclass

from core.interfaces import NetworkInterface
from core.downloader import _make_bound_session

logger = logging.getLogger(__name__)

# Public speed-test probe URL — small file, fast CDN
PROBE_URL = "https://speed.cloudflare.com/__down?bytes=5000000"  # 5 MB
PROBE_TIMEOUT = 15  # seconds
PING_HOST = "8.8.8.8"
PING_COUNT = 4


@dataclass
class InterfaceStats:
    """Measured performance stats for a single interface."""

    interface_name: str
    ip: str
    latency_ms: float        # average ping RTT in ms, -1 if failed
    download_mbps: float     # measured download in Mbit/s, -1 if failed
    error: str = ""


def measure_latency(iface: NetworkInterface, host: str = PING_HOST, count: int = PING_COUNT) -> float:
    """
    Measure average ICMP ping latency from a specific interface.

    Uses icmplib if available, falls back to TCP connect time.

    Args:
        iface: Interface to test.
        host: Target host IP or hostname.
        count: Number of pings.

    Returns:
        Average RTT in milliseconds, or -1 on failure.
    """
    try:
        return _ping_icmplib(iface.ip, host, count)
    except Exception:
        pass

    # Fallback: TCP connect to port 80
    try:
        return _tcp_rtt(iface.ip, host, count)
    except Exception as exc:
        logger.warning("Latency measurement failed for %s: %s", iface.name, exc)
        return -1.0


def _ping_icmplib(source_ip: str, host: str, count: int) -> float:
    """Ping via icmplib (requires elevated privileges on Windows)."""
    import icmplib  # type: ignore
    result = icmplib.ping(host, count=count, interval=0.2, source=source_ip, privileged=True)
    if result.is_alive:
        return result.avg_rtt
    raise RuntimeError("Host unreachable")


def _tcp_rtt(source_ip: str, host: str, count: int) -> float:
    """Estimate RTT via repeated TCP connect/close on port 80."""
    import socket

    rtts = []
    for _ in range(count):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind((source_ip, 0))
        sock.settimeout(5)
        t0 = time.monotonic()
        try:
            sock.connect((host, 80))
            rtts.append((time.monotonic() - t0) * 1000)
        finally:
            sock.close()
        time.sleep(0.1)

    if not rtts:
        raise RuntimeError("No successful TCP connections")
    return sum(rtts) / len(rtts)


def measure_download_speed(iface: NetworkInterface, url: str = PROBE_URL) -> float:
    """
    Measure download speed on a specific interface by downloading a probe file.

    Args:
        iface: Interface to test.
        url: URL of probe file.

    Returns:
        Speed in Mbit/s, or -1 on failure.
    """
    session = _make_bound_session(iface.ip)
    try:
        total_bytes = 0
        t0 = time.monotonic()
        with session.get(url, stream=True, timeout=(10, PROBE_TIMEOUT)) as resp:
            resp.raise_for_status()
            for chunk in resp.iter_content(chunk_size=65536):
                total_bytes += len(chunk)
        elapsed = time.monotonic() - t0

        if elapsed <= 0:
            return -1.0

        mbps = (total_bytes * 8) / elapsed / 1_000_000
        logger.debug("%s: %.2f Mbit/s (%.1f MB in %.2fs)", iface.name, mbps, total_bytes / 1e6, elapsed)
        return mbps

    except Exception as exc:
        logger.warning("Speed test failed for %s: %s", iface.name, exc)
        return -1.0


def test_interfaces(
    iface_a: NetworkInterface,
    iface_b: NetworkInterface,
    progress_cb: Optional[callable] = None,
) -> tuple[InterfaceStats, InterfaceStats]:
    """
    Run latency + speed tests on both interfaces in parallel.

    Args:
        iface_a: First interface.
        iface_b: Second interface.
        progress_cb: Optional callable(message: str) for status updates.

    Returns:
        Tuple of (stats_a, stats_b).
    """
    results: dict[str, InterfaceStats] = {}
    errors: dict[str, str] = {}

    def _test(iface: NetworkInterface) -> None:
        if progress_cb:
            progress_cb(f"Testing {iface.display_name}…")
        latency = measure_latency(iface)
        speed = measure_download_speed(iface)
        results[iface.name] = InterfaceStats(
            interface_name=iface.name,
            ip=iface.ip,
            latency_ms=latency,
            download_mbps=speed,
        )

    t1 = threading.Thread(target=_test, args=(iface_a,), daemon=True)
    t2 = threading.Thread(target=_test, args=(iface_b,), daemon=True)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    return results[iface_a.name], results[iface_b.name]

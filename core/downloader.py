"""
Chunked HTTP download engine with per-interface socket binding.

Strategy:
  1. HEAD request to get Content-Length and verify Range support.
  2. Split file into chunks; assign to interfaces proportionally by speed ratio.
     If ratio is 1:1 (default), chunks alternate A-B-A-B.
     If A is twice as fast, A gets ~2/3 of chunks.
  3. Download each chunk in a thread pool, binding the socket to the
     source IP of the assigned interface.
  4. Real-time speed monitoring: every REBALANCE_INTERVAL seconds the engine
     checks measured throughput and rebalances remaining (not-yet-started) chunks.
  5. Assemble chunks into the final output file in order.

Speed stats are updated in real-time via callbacks so the GUI can
display per-interface throughput.
"""

import os
import time
import queue
import logging
import threading
import requests
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, Future, as_completed
from dataclasses import dataclass, field
from typing import Callable, Optional

from core.interfaces import NetworkInterface

logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

DEFAULT_CHUNK_SIZE  = 4 * 1024 * 1024       # 4 MB per chunk
MIN_CHUNK_SIZE      = 512 * 1024            # 512 KB minimum
MAX_WORKERS         = 4                     # simultaneous downloads
CONNECT_TIMEOUT     = 10                    # seconds
READ_TIMEOUT        = 30                    # seconds
SPEED_WINDOW        = 2.0                   # seconds for rolling speed average
REBALANCE_INTERVAL  = 4.0                   # seconds between dynamic rebalancing


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class ChunkTask:
    """Describes a single byte-range chunk to download."""

    index: int
    url: str
    start: int
    end: int                          # inclusive byte offset
    interface: NetworkInterface
    dest_path: Path                   # where to write this chunk

    @property
    def size(self) -> int:
        return self.end - self.start + 1


@dataclass
class ChunkResult:
    """Result of a completed chunk download."""

    index: int
    success: bool
    bytes_downloaded: int = 0
    error: str = ""
    duration: float = 0.0


@dataclass
class DownloadProgress:
    """Snapshot of current download state, emitted via callback."""

    total_bytes: int
    downloaded_bytes: int
    speed_a: float          # bytes/sec on interface A
    speed_b: float          # bytes/sec on interface B
    active_chunks: int
    finished_chunks: int
    total_chunks: int
    failed_chunks: int
    is_done: bool = False
    error: str = ""

    @property
    def percent(self) -> float:
        if self.total_bytes <= 0:
            return 0.0
        return min(100.0, self.downloaded_bytes / self.total_bytes * 100)

    @property
    def speed_total(self) -> float:
        return self.speed_a + self.speed_b


# ── Speed tracker ─────────────────────────────────────────────────────────────

class SpeedTracker:
    """
    Rolling-window bytes-per-second tracker for a single interface.

    Thread-safe — multiple chunk threads may call add_bytes() concurrently.
    """

    def __init__(self, window: float = SPEED_WINDOW) -> None:
        self._lock = threading.Lock()
        self._window = window
        self._samples: list[tuple[float, int]] = []  # (timestamp, bytes)

    def add_bytes(self, n: int) -> None:
        """Record n bytes received right now."""
        now = time.monotonic()
        with self._lock:
            self._samples.append((now, n))
            self._purge(now)

    def speed(self) -> float:
        """Return current bytes/sec estimate."""
        now = time.monotonic()
        with self._lock:
            self._purge(now)
            total = sum(b for _, b in self._samples)
        return total / self._window if self._samples else 0.0

    def _purge(self, now: float) -> None:
        cutoff = now - self._window
        self._samples = [(t, b) for t, b in self._samples if t >= cutoff]


# ── Socket-bound session factory ──────────────────────────────────────────────

def _make_bound_session(source_ip: str) -> requests.Session:
    """
    Return a requests.Session whose TCP connections originate from source_ip.

    Uses urllib3's native source_address support via a custom HTTPAdapter.
    This is the most reliable cross-version approach — no internal API hacks.
    """
    import urllib3
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry

    source_address = (source_ip, 0)
    retry = Retry(total=3, backoff_factor=0.5, allowed_methods={"GET", "HEAD"})

    class BoundHTTPAdapter(HTTPAdapter):
        def init_poolmanager(self, num_pools, maxsize, block=False, **kwargs):
            self.poolmanager = urllib3.PoolManager(
                num_pools=num_pools,
                maxsize=maxsize,
                block=block,
                source_address=source_address,
                **kwargs,
            )

        def proxy_manager_for(self, proxy, **kwargs):
            kwargs["source_address"] = source_address
            return super().proxy_manager_for(proxy, **kwargs)

    session = requests.Session()
    adapter = BoundHTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


# ── Download engine ───────────────────────────────────────────────────────────

class Downloader:
    """
    Multi-interface chunked HTTP downloader.

    Usage::

        dl = Downloader(iface_a, iface_b, progress_cb=my_callback)
        dl.start("https://example.com/big.iso", Path("big.iso"))
        dl.wait()
    """

    def __init__(
        self,
        iface_a: NetworkInterface,
        iface_b: NetworkInterface,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        max_workers: int = MAX_WORKERS,
        progress_cb: Optional[Callable[[DownloadProgress], None]] = None,
        speed_ratio: float = 1.0,
    ) -> None:
        """
        Args:
            iface_a: Primary network interface.
            iface_b: Secondary network interface.
            chunk_size: Bytes per chunk baseline.
            max_workers: Maximum parallel chunk downloads.
            progress_cb: Called periodically with DownloadProgress snapshots.
            speed_ratio: Initial A/B speed ratio hint (e.g. 2.0 means A is 2x faster).
                         Used to weight chunk sizes. Updated dynamically at runtime.
        """
        self.iface_a = iface_a
        self.iface_b = iface_b
        self.chunk_size = chunk_size
        self.max_workers = max_workers
        self.progress_cb = progress_cb
        self._speed_ratio = max(0.1, speed_ratio)  # A/B ratio, always positive

        self._tracker_a = SpeedTracker()
        self._tracker_b = SpeedTracker()

        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._downloaded_bytes = 0
        self._failed_chunks = 0
        self._finished_chunks = 0
        self._total_chunks = 0
        self._total_bytes = 0

        # Pending queue for dynamic rebalancing (chunks not yet submitted)
        self._pending_chunks: list[ChunkTask] = []

        self._thread: Optional[threading.Thread] = None

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self, url: str, output_path: Path) -> None:
        """
        Begin downloading url to output_path in a background thread.

        Returns immediately — call wait() or poll progress_cb.
        """
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            args=(url, output_path),
            daemon=True,
            name="bondflow-downloader",
        )
        self._thread.start()

    def stop(self) -> None:
        """Request cancellation. The background thread will exit soon."""
        self._stop_event.set()

    def wait(self, timeout: Optional[float] = None) -> None:
        """Block until download finishes (or timeout expires)."""
        if self._thread:
            self._thread.join(timeout=timeout)

    # ── Internals ─────────────────────────────────────────────────────────────

    def _run(self, url: str, output_path: Path) -> None:
        """Main download orchestrator (runs in background thread)."""
        try:
            total_size, supports_range = self._head_request(url)
        except Exception as exc:
            self._emit_error(str(exc))
            return

        if not supports_range or total_size <= 0:
            # Fallback: single-stream download on iface_a
            logger.warning(
                "Server doesn't support Range requests or content-length unknown. "
                "Falling back to single-stream download."
            )
            try:
                self._single_stream_download(url, output_path, total_size)
            except Exception as exc:
                self._emit_error(str(exc))
            return

        chunks = self._build_chunks(url, total_size, output_path)
        self._total_bytes = total_size
        self._total_chunks = len(chunks)

        logger.info(
            "Downloading %d bytes in %d chunks, initial A/B ratio=%.2f",
            total_size, len(chunks), self._speed_ratio,
        )

        # Start progress + rebalancing reporter
        progress_stop = threading.Event()
        progress_thread = threading.Thread(
            target=self._progress_loop,
            args=(progress_stop,),
            daemon=True,
        )
        progress_thread.start()

        # Submit chunks one by one so _pending_chunks stays accurate for rebalancing
        with ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="chunk") as pool:
            with self._lock:
                self._pending_chunks = list(chunks)

            futures: dict[Future, ChunkTask] = {}
            # Pre-fill the pool up to max_workers, then submit as slots free
            pending = list(chunks)
            submitted = 0

            # Submit initial batch
            for chunk in pending[:self.max_workers]:
                futures[pool.submit(self._download_chunk, chunk)] = chunk
                submitted += 1
            with self._lock:
                self._pending_chunks = pending[submitted:]

            remaining_pending = pending[submitted:]

            for fut in as_completed(futures):
                if self._stop_event.is_set():
                    break
                result: ChunkResult = fut.result()
                with self._lock:
                    if result.success:
                        self._finished_chunks += 1
                    else:
                        self._failed_chunks += 1
                        logger.error("Chunk %d failed: %s", result.index, result.error)

                # Submit next pending chunk
                if remaining_pending and not self._stop_event.is_set():
                    next_chunk = remaining_pending.pop(0)
                    futures[pool.submit(self._download_chunk, next_chunk)] = next_chunk
                    with self._lock:
                        self._pending_chunks = list(remaining_pending)

        progress_stop.set()
        progress_thread.join(timeout=1)

        if self._stop_event.is_set():
            logger.info("Download cancelled by user.")
            return

        if self._failed_chunks > 0:
            self._emit_error(f"{self._failed_chunks} chunk(s) failed to download.")
            return

        # Assemble chunks into final file
        try:
            self._assemble(chunks, output_path, total_size)
        except Exception as exc:
            self._emit_error(f"Assembly failed: {exc}")
            return

        # Final progress snapshot
        if self.progress_cb:
            self.progress_cb(
                DownloadProgress(
                    total_bytes=self._total_bytes,
                    downloaded_bytes=self._downloaded_bytes,
                    speed_a=0,
                    speed_b=0,
                    active_chunks=0,
                    finished_chunks=self._finished_chunks,
                    total_chunks=self._total_chunks,
                    failed_chunks=self._failed_chunks,
                    is_done=True,
                )
            )
        logger.info("Download complete: %s", output_path)

    def _head_request(self, url: str) -> tuple[int, bool]:
        """
        Issue a HEAD request to determine file size and Range support.

        Returns:
            (content_length, accepts_ranges)
        """
        session = _make_bound_session(self.iface_a.ip)
        resp = session.head(
            url,
            timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            allow_redirects=True,
        )
        resp.raise_for_status()

        content_length = int(resp.headers.get("Content-Length", 0))
        accepts_ranges = resp.headers.get("Accept-Ranges", "none").lower() == "bytes"
        return content_length, accepts_ranges

    def _build_chunks(self, url: str, total_size: int, output_path: Path) -> list[ChunkTask]:
        """
        Divide total_size into weighted chunks based on current speed_ratio.

        Interface A gets chunk_size * ratio_a bytes, B gets chunk_size * ratio_b,
        so faster interface downloads proportionally more data per round.
        Minimum chunk size is MIN_CHUNK_SIZE.
        """
        chunks: list[ChunkTask] = []
        chunk_dir = output_path.parent / f".bondflow_{output_path.name}"
        chunk_dir.mkdir(parents=True, exist_ok=True)

        ratio = self._speed_ratio  # A/B
        total_weight = 1.0 + ratio
        size_a = max(MIN_CHUNK_SIZE, int(self.chunk_size * ratio / total_weight * 2))
        size_b = max(MIN_CHUNK_SIZE, int(self.chunk_size * 1.0 / total_weight * 2))

        offset = 0
        idx = 0
        toggle = True  # True → iface_a, False → iface_b
        while offset < total_size:
            iface = self.iface_a if toggle else self.iface_b
            sz = size_a if toggle else size_b
            end = min(offset + sz - 1, total_size - 1)
            dest = chunk_dir / f"chunk_{idx:06d}"
            chunks.append(
                ChunkTask(
                    index=idx,
                    url=url,
                    start=offset,
                    end=end,
                    interface=iface,
                    dest_path=dest,
                )
            )
            offset = end + 1
            idx += 1
            toggle = not toggle

        logger.debug(
            "Chunks built: %d total, ratio A/B=%.2f, sizeA=%s, sizeB=%s",
            len(chunks), ratio, _fmt_bytes(size_a), _fmt_bytes(size_b),
        )
        return chunks

    def _rebalance_pending(self) -> None:
        """
        Reassign interfaces on pending (not yet downloading) chunks based on
        current measured speed ratio. Called periodically from progress loop.

        Only reassigns chunks that haven't started yet (still in _pending_chunks).
        """
        with self._lock:
            pending = list(self._pending_chunks)

        if len(pending) < 4:
            return  # too few remaining — not worth reshuffling

        speed_a = self._tracker_a.speed()
        speed_b = self._tracker_b.speed()

        if speed_a < 1024 or speed_b < 1024:
            return  # not enough data yet

        new_ratio = speed_a / speed_b
        old_ratio = self._speed_ratio

        # Only rebalance if ratio changed by more than 20%
        if abs(new_ratio - old_ratio) / old_ratio < 0.2:
            return

        self._speed_ratio = new_ratio
        logger.info("Rebalancing: new A/B ratio=%.2f (was %.2f)", new_ratio, old_ratio)

        # Reassign: A gets proportion proportional to ratio
        total = len(pending)
        n_a = max(1, round(total * new_ratio / (1 + new_ratio)))

        with self._lock:
            for i, chunk in enumerate(self._pending_chunks):
                chunk.interface = self.iface_a if i < n_a else self.iface_b

    def _download_chunk(self, chunk: ChunkTask) -> ChunkResult:
        """Download a single chunk to disk. Called from thread pool."""
        if self._stop_event.is_set():
            return ChunkResult(index=chunk.index, success=False, error="Cancelled")

        tracker = self._tracker_a if chunk.interface == self.iface_a else self._tracker_b
        session = _make_bound_session(chunk.interface.ip)
        headers = {"Range": f"bytes={chunk.start}-{chunk.end}"}

        start_time = time.monotonic()
        bytes_written = 0

        try:
            with session.get(
                chunk.url,
                headers=headers,
                stream=True,
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            ) as resp:
                resp.raise_for_status()

                with open(chunk.dest_path, "wb") as fh:
                    for data in resp.iter_content(chunk_size=65536):
                        if self._stop_event.is_set():
                            return ChunkResult(index=chunk.index, success=False, error="Cancelled")
                        fh.write(data)
                        n = len(data)
                        bytes_written += n
                        tracker.add_bytes(n)
                        with self._lock:
                            self._downloaded_bytes += n

        except Exception as exc:
            return ChunkResult(
                index=chunk.index,
                success=False,
                error=str(exc),
                duration=time.monotonic() - start_time,
            )

        return ChunkResult(
            index=chunk.index,
            success=True,
            bytes_downloaded=bytes_written,
            duration=time.monotonic() - start_time,
        )

    def _assemble(self, chunks: list[ChunkTask], output_path: Path, total_size: int) -> None:
        """Concatenate ordered chunk files into the final output file."""
        logger.info("Assembling %d chunks → %s", len(chunks), output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with open(output_path, "wb") as out:
            for chunk in sorted(chunks, key=lambda c: c.index):
                with open(chunk.dest_path, "rb") as part:
                    while True:
                        buf = part.read(1024 * 1024)
                        if not buf:
                            break
                        out.write(buf)

        # Verify size
        actual = os.path.getsize(output_path)
        if actual != total_size:
            raise IOError(
                f"Assembly size mismatch: expected {total_size}, got {actual}"
            )

        # Clean up temp chunk files
        chunk_dir = chunks[0].dest_path.parent
        for chunk in chunks:
            try:
                chunk.dest_path.unlink()
            except OSError:
                pass
        try:
            chunk_dir.rmdir()
        except OSError:
            pass

    def _single_stream_download(self, url: str, output_path: Path, total_size: int) -> None:
        """Fallback: download without Range headers using iface_a."""
        session = _make_bound_session(self.iface_a.ip)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with session.get(url, stream=True, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT)) as resp:
            resp.raise_for_status()
            with open(output_path, "wb") as fh:
                for data in resp.iter_content(chunk_size=65536):
                    if self._stop_event.is_set():
                        return
                    fh.write(data)
                    n = len(data)
                    self._tracker_a.add_bytes(n)
                    with self._lock:
                        self._downloaded_bytes += n

        if self.progress_cb:
            self.progress_cb(
                DownloadProgress(
                    total_bytes=total_size or self._downloaded_bytes,
                    downloaded_bytes=self._downloaded_bytes,
                    speed_a=0, speed_b=0,
                    active_chunks=0, finished_chunks=1,
                    total_chunks=1, failed_chunks=0,
                    is_done=True,
                )
            )

    def _progress_loop(self, stop_event: threading.Event) -> None:
        """Emit progress snapshots every 0.5 s and trigger rebalancing periodically."""
        last_rebalance = time.monotonic()
        while not stop_event.is_set():
            time.sleep(0.5)
            # Periodic rebalancing
            now = time.monotonic()
            if now - last_rebalance >= REBALANCE_INTERVAL:
                self._rebalance_pending()
                last_rebalance = now
            if self.progress_cb:
                with self._lock:
                    snap = DownloadProgress(
                        total_bytes=self._total_bytes,
                        downloaded_bytes=self._downloaded_bytes,
                        speed_a=self._tracker_a.speed(),
                        speed_b=self._tracker_b.speed(),
                        active_chunks=self.max_workers,
                        finished_chunks=self._finished_chunks,
                        total_chunks=self._total_chunks,
                        failed_chunks=self._failed_chunks,
                    )
                self.progress_cb(snap)

    def _emit_error(self, msg: str) -> None:
        """Emit a final progress snapshot with error set."""
        logger.error("Download error: %s", msg)
        if self.progress_cb:
            self.progress_cb(
                DownloadProgress(
                    total_bytes=self._total_bytes,
                    downloaded_bytes=self._downloaded_bytes,
                    speed_a=0, speed_b=0,
                    active_chunks=0,
                    finished_chunks=self._finished_chunks,
                    total_chunks=self._total_chunks,
                    failed_chunks=self._failed_chunks,
                    is_done=True,
                    error=msg,
                )
            )


# ── Helpers ───────────────────────────────────────────────────────────────────

def _fmt_bytes(n: int) -> str:
    """Format byte count as human-readable string."""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n //= 1024
    return f"{n:.1f} TB"

"""
BondFlow — entry point.

CLI usage (for testing Fáze 1):
    python main.py --list-interfaces
    python main.py --url <url> --output <file> --iface-a <ip_a> --iface-b <ip_b>

GUI mode (Fáze 2+):
    python main.py
"""

import sys
import logging
import argparse
from pathlib import Path

from version import APP_NAME, VERSION


def _setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def _cmd_list_interfaces() -> None:
    from core.interfaces import get_interfaces

    ifaces = get_interfaces()
    if not ifaces:
        print("No active interfaces found.")
        return
    print(f"{'#':<4} {'Name':<40} {'IP':<16} {'Speed (Mbps)'}")
    print("-" * 75)
    for i, iface in enumerate(ifaces):
        speed = str(iface.speed_mbps) if iface.speed_mbps else "?"
        print(f"{i:<4} {iface.name:<40} {iface.ip:<16} {speed}")


def _cmd_download(url: str, output: str, ip_a: str, ip_b: str, chunk_mb: int) -> None:
    from core.interfaces import find_interface_by_ip, validate_interface_pair
    from core.downloader import Downloader, DownloadProgress, _fmt_bytes

    iface_a = find_interface_by_ip(ip_a)
    iface_b = find_interface_by_ip(ip_b)

    if not iface_a:
        print(f"ERROR: No interface found with IP {ip_a}")
        sys.exit(1)
    if not iface_b:
        print(f"ERROR: No interface found with IP {ip_b}")
        sys.exit(1)

    ok, reason = validate_interface_pair(iface_a, iface_b)
    if not ok:
        print(f"ERROR: {reason}")
        sys.exit(1)

    def on_progress(p: DownloadProgress) -> None:
        bar_len = 30
        filled = int(bar_len * p.percent / 100)
        bar = "#" * filled + "-" * (bar_len - filled)
        a_speed = _fmt_bytes(int(p.speed_a)) + "/s"
        b_speed = _fmt_bytes(int(p.speed_b)) + "/s"
        total_speed = _fmt_bytes(int(p.speed_total)) + "/s"
        line = (
            f"\r[{bar}] {p.percent:5.1f}%  "
            f"A:{a_speed:>10}  B:{b_speed:>10}  Total:{total_speed:>12}  "
            f"Chunks:{p.finished_chunks}/{p.total_chunks}"
        )
        sys.stdout.write(line)
        sys.stdout.flush()
        if p.is_done:
            sys.stdout.write("\n")
            sys.stdout.flush()
            if p.error:
                print(f"ERROR: {p.error}")
            else:
                print(f"Done! Saved to {output}")

    chunk_bytes = chunk_mb * 1024 * 1024
    dl = Downloader(iface_a, iface_b, chunk_size=chunk_bytes, progress_cb=on_progress)

    print(f"{APP_NAME} v{VERSION} - Multi-Interface Downloader")
    print(f"URL    : {url}")
    print(f"Output : {output}")
    print(f"Iface A: {iface_a}")
    print(f"Iface B: {iface_b}")
    print(f"Chunks : {chunk_mb} MB each")
    print()

    dl.start(url, Path(output))
    dl.wait()


def _launch_gui() -> None:
    """Launch the CustomTkinter GUI (Fáze 2)."""
    try:
        from gui.app import BondFlowApp
        app = BondFlowApp()
        app.run()
    except ImportError:
        print("GUI not yet implemented. Use --help for CLI options.")
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="bondflow",
        description=f"{APP_NAME} v{VERSION} — Multi-interface download bonding",
    )
    parser.add_argument("--list-interfaces", action="store_true", help="List active network interfaces")
    parser.add_argument("--url", help="URL to download")
    parser.add_argument("--output", "-o", help="Output file path")
    parser.add_argument("--iface-a", metavar="IP", help="IP address of interface A")
    parser.add_argument("--iface-b", metavar="IP", help="IP address of interface B")
    parser.add_argument("--chunk-mb", type=int, default=4, metavar="MB", help="Chunk size in MB (default: 4)")
    parser.add_argument("--verbose", "-v", action="store_true")

    args = parser.parse_args()
    _setup_logging(args.verbose)

    if args.list_interfaces:
        _cmd_list_interfaces()
        return

    if args.url:
        if not args.output:
            print("ERROR: --output is required with --url")
            sys.exit(1)
        if not args.iface_a or not args.iface_b:
            print("ERROR: --iface-a and --iface-b are required with --url")
            print("Run with --list-interfaces to see available interfaces.")
            sys.exit(1)
        _cmd_download(args.url, args.output, args.iface_a, args.iface_b, args.chunk_mb)
        return

    # No CLI args → launch GUI
    _launch_gui()


if __name__ == "__main__":
    main()

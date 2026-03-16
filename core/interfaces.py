"""
Network interface detection and management for Windows.

Uses socket and psutil to enumerate available network interfaces
with their IP addresses, enabling socket binding for specific interfaces.
"""

import socket
import psutil
import logging
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


# Klíčová slova pro rozpoznání typu interfacu z názvu (Windows lokalizace)
_WIFI_KEYWORDS    = ("wi-fi", "wifi", "wireless", "wlan", "802.11")
_ETHERNET_KEYWORDS = ("ethernet", "lan", "local area", "gigabit", "realtek", "intel(r) ethernet")
_MOBILE_KEYWORDS  = ("mobile", "cellular", "lte", "4g", "5g", "tethering", "ndis")
_VPN_KEYWORDS     = ("vpn", "hamachi", "nordvpn", "expressvpn", "wireguard", "openvpn", "tap", "tun")
_VIRTUAL_KEYWORDS = ("vethernet", "hyper-v", "vmware", "virtualbox", "loopback", "pseudo",
                     "teredo", "isatap", "docker", "wsl")


def _detect_iface_type(name: str) -> str:
    """
    Heuristically classify an interface by its name.

    Returns one of: 'wifi' | 'ethernet' | 'mobile' | 'vpn' | 'virtual' | 'unknown'
    """
    lower = name.lower()
    if any(k in lower for k in _VIRTUAL_KEYWORDS):
        return "virtual"
    if any(k in lower for k in _VPN_KEYWORDS):
        return "vpn"
    if any(k in lower for k in _MOBILE_KEYWORDS):
        return "mobile"
    if any(k in lower for k in _WIFI_KEYWORDS):
        return "wifi"
    if any(k in lower for k in _ETHERNET_KEYWORDS):
        return "ethernet"
    return "unknown"


# Emoji/ikona pro GUI label (ASCII-safe fallback v závorce)
_TYPE_ICON = {
    "wifi":     "[W]",
    "ethernet": "[E]",
    "mobile":   "[M]",
    "vpn":      "[VPN]",
    "virtual":  "[V]",
    "unknown":  "[?]",
}


@dataclass
class NetworkInterface:
    """Represents a network interface with its properties."""

    name: str
    ip: str
    description: str = ""
    is_up: bool = True
    speed_mbps: int = 0  # NIC nominal speed, 0 if unknown
    iface_type: str = "unknown"  # 'wifi' | 'ethernet' | 'mobile' | 'vpn' | 'virtual' | 'unknown'

    def __str__(self) -> str:
        return f"{self.name} ({self.ip})"

    @property
    def type_icon(self) -> str:
        """Short tag for GUI display."""
        return _TYPE_ICON.get(self.iface_type, "[?]")

    @property
    def is_bondable(self) -> bool:
        """True if this interface makes sense to use for bonding (not VPN/virtual)."""
        return self.iface_type not in ("vpn", "virtual")

    @property
    def display_name(self) -> str:
        """Human-readable name for GUI display, with type tag."""
        label = self.description or self.name
        return f"{self.type_icon} {label} — {self.ip}"


def get_interfaces(skip_loopback: bool = True, skip_link_local: bool = True) -> list[NetworkInterface]:
    """
    Enumerate all active network interfaces with valid IPv4 addresses.

    Args:
        skip_loopback: Skip 127.x.x.x loopback addresses.
        skip_link_local: Skip 169.254.x.x link-local addresses.

    Returns:
        List of NetworkInterface objects sorted by name.
    """
    interfaces: list[NetworkInterface] = []

    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
    except Exception as exc:
        logger.error("Failed to enumerate network interfaces: %s", exc)
        return interfaces

    for iface_name, addr_list in addrs.items():
        for addr in addr_list:
            # Only IPv4
            if addr.family != socket.AF_INET:
                continue

            ip = addr.address

            if skip_loopback and ip.startswith("127."):
                continue

            if skip_link_local and ip.startswith("169.254."):
                continue

            # Check if interface is up
            stat = stats.get(iface_name)
            is_up = stat.isup if stat else False

            if not is_up:
                continue

            speed = stat.speed if stat and stat.speed > 0 else 0

            # Try to get a friendlier description on Windows via registry
            description = _get_interface_description(iface_name)
            iface_type = _detect_iface_type(iface_name)

            interfaces.append(
                NetworkInterface(
                    name=iface_name,
                    ip=ip,
                    description=description,
                    is_up=is_up,
                    speed_mbps=speed,
                    iface_type=iface_type,
                )
            )
            break  # One IPv4 per interface is enough

    interfaces.sort(key=lambda x: x.name)
    logger.debug("Found %d active interfaces", len(interfaces))
    return interfaces


def _get_interface_description(iface_name: str) -> str:
    """
    Attempt to retrieve a friendly interface description on Windows.

    Falls back to the raw interface name if registry access fails.
    """
    try:
        import winreg  # Windows-only

        key_path = r"SYSTEM\CurrentControlSet\Control\Network\{4D36E972-E325-11CE-BFC1-08002BE10318}"
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path)
        idx = 0
        while True:
            try:
                subkey_name = winreg.EnumKey(root, idx)
                idx += 1
                try:
                    conn_key = winreg.OpenKey(root, subkey_name + r"\Connection")
                    name_val, _ = winreg.QueryValueEx(conn_key, "Name")
                    if name_val == iface_name:
                        # Try PnpInstanceID → not always useful, just return Name
                        return name_val
                except OSError:
                    pass
            except OSError:
                break
    except Exception:
        pass

    return iface_name


def find_interface_by_ip(ip: str) -> Optional[NetworkInterface]:
    """
    Find an interface matching the given IP address.

    Args:
        ip: IPv4 address string.

    Returns:
        Matching NetworkInterface or None.
    """
    for iface in get_interfaces():
        if iface.ip == ip:
            return iface
    return None


def validate_interface_pair(iface_a: NetworkInterface, iface_b: NetworkInterface) -> tuple[bool, str]:
    """
    Validate that two interfaces are suitable for bonding.

    Args:
        iface_a: First interface.
        iface_b: Second interface.

    Returns:
        Tuple (is_valid, reason_message).
    """
    if iface_a.ip == iface_b.ip:
        return False, "Both interfaces have the same IP address."

    if iface_a.name == iface_b.name:
        return False, "Cannot bond an interface with itself."

    return True, "OK"


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG, format="%(levelname)s: %(message)s")
    print("Detected network interfaces:")
    for iface in get_interfaces():
        print(f"  {iface.display_name}  speed={iface.speed_mbps} Mbps")

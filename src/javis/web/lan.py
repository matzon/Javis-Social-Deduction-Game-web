"""LAN IP discovery and in-memory QR code PNG generation for local hosting."""

from __future__ import annotations

import io
import socket

import qrcode


def detect_lan_ip() -> str:
    """
    Find this machine's best LAN IP address (e.g. 192.168.1.42) without
    sending any actual network packets. Falls back to 127.0.0.1 if offline
    with no non-loopback interface.
    """
    # UDP connect() never sends packets; the OS routing table simply picks
    # the outbound interface IP that would reach a LAN/WAN address.
    for probe in ("8.8.8.8", "192.168.1.1", "10.255.255.255"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect((probe, 1))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        except OSError:
            pass
        finally:
            sock.close()

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass

    return "127.0.0.1"


def make_qr_png(url: str) -> bytes:
    """Generate a crisp high-contrast PNG QR code for the given URL."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=3,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#111827", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()

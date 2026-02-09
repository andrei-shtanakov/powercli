"""
PowerCtl Tray Indicator — system tray icon with status and quick controls.

Uses pystray (cross-platform) with fallback approaches.
Requires: pip install pystray Pillow
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from pathlib import Path
from typing import Optional

try:
    import pystray
    from PIL import Image, ImageDraw, ImageFont
    HAS_PYSTRAY = True
except ImportError:
    HAS_PYSTRAY = False

SOCKET_PATH = Path("/run/powerctl.sock")
USER_SOCKET_PATH = Path(f"/run/user/{os.getuid()}/powerctl.sock")

PRESETS = {
    "Maximum Lifespan (60%)": 60,
    "Balanced (80%)": 80,
    "Full Charge (100%)": 100,
    "Travel Mode (90%)": 90,
}


def get_socket_path() -> Path:
    if SOCKET_PATH.exists():
        return SOCKET_PATH
    return USER_SOCKET_PATH


def send_command_sync(command: str, **kwargs) -> dict:
    """Synchronous wrapper for daemon communication."""
    import socket as sock

    socket_path = get_socket_path()
    try:
        s = sock.socket(sock.AF_UNIX, sock.SOCK_STREAM)
        s.settimeout(5.0)
        s.connect(str(socket_path))

        request = json.dumps({"command": command, **kwargs}).encode()
        s.sendall(request)
        s.shutdown(sock.SHUT_WR)

        chunks = []
        while True:
            data = s.recv(4096)
            if not data:
                break
            chunks.append(data)

        s.close()
        return json.loads(b"".join(chunks).decode())
    except Exception as e:
        return {"error": str(e)}


def create_battery_icon(
    capacity: int,
    status: str = "Unknown",
    health: float = 100.0,
    size: int = 64,
) -> "Image.Image":
    """Generate a battery icon with capacity indicator."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Battery outline
    margin = size // 8
    bat_left = margin
    bat_right = size - margin
    bat_top = size // 4
    bat_bottom = size - size // 6
    bat_width = bat_right - bat_left

    # Terminal nub on top
    nub_w = bat_width // 3
    nub_h = size // 10
    nub_left = (size - nub_w) // 2
    draw.rectangle(
        [nub_left, bat_top - nub_h, nub_left + nub_w, bat_top],
        fill=(180, 180, 180, 255),
    )

    # Battery body outline
    draw.rectangle(
        [bat_left, bat_top, bat_right, bat_bottom],
        outline=(180, 180, 180, 255),
        width=2,
    )

    # Fill based on capacity
    fill_margin = 3
    fill_height = bat_bottom - bat_top - 2 * fill_margin
    filled_height = int(fill_height * capacity / 100)

    # Color based on capacity and status
    if status == "Charging":
        fill_color = (100, 200, 100, 255)  # Green
    elif capacity <= 20:
        fill_color = (220, 50, 50, 255)  # Red
    elif capacity <= 50:
        fill_color = (220, 180, 50, 255)  # Yellow
    else:
        fill_color = (100, 180, 100, 255)  # Green

    if health < 80:
        fill_color = (200, 100, 50, 255)  # Orange for degraded health

    fill_top = bat_bottom - fill_margin - filled_height
    draw.rectangle(
        [
            bat_left + fill_margin,
            fill_top,
            bat_right - fill_margin,
            bat_bottom - fill_margin,
        ],
        fill=fill_color,
    )

    # Charging bolt symbol
    if status == "Charging":
        cx, cy = size // 2, (bat_top + bat_bottom) // 2
        bolt = [
            (cx + 2, bat_top + 6),
            (cx - 4, cy + 2),
            (cx, cy),
            (cx - 2, bat_bottom - 6),
            (cx + 4, cy - 2),
            (cx, cy),
        ]
        draw.polygon(bolt, fill=(255, 255, 100, 220))

    # Capacity text
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size // 5)
    except (OSError, IOError):
        font = ImageFont.load_default()

    text = f"{capacity}%"
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    draw.text(
        ((size - text_w) // 2, bat_bottom + 1),
        text,
        fill=(220, 220, 220, 255),
        font=font,
    )

    return img


class TrayIndicator:
    def __init__(self):
        if not HAS_PYSTRAY:
            raise ImportError(
                "pystray and Pillow are required. "
                "Install with: pip install pystray Pillow"
            )

        self._status = {}
        self._running = False
        self._icon: Optional[pystray.Icon] = None

    def _refresh_status(self):
        """Fetch current status from daemon."""
        self._status = send_command_sync("status")

    def _build_menu(self) -> pystray.Menu:
        """Build the tray menu."""
        status = self._status
        cap = status.get("capacity", "?")
        bat_status = status.get("status", "Unknown")
        health = status.get("health", 0)
        threshold = status.get("threshold_end", -1)

        items = [
            pystray.MenuItem(
                f"Battery: {cap}% — {bat_status}",
                None,
                enabled=False,
            ),
            pystray.MenuItem(
                f"Health: {health}%",
                None,
                enabled=False,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Charge Limit",
                pystray.Menu(
                    *[
                        pystray.MenuItem(
                            f"{'● ' if threshold == val else '  '}{label}",
                            lambda _, v=val: self._set_threshold(v),
                        )
                        for label, val in PRESETS.items()
                    ]
                ),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Refresh", lambda: self._update()),
            pystray.MenuItem("Quit", lambda: self._quit()),
        ]

        return pystray.Menu(*items)

    def _set_threshold(self, value: int):
        """Set charge threshold via daemon."""
        result = send_command_sync("set-threshold", end=value)
        if result.get("success"):
            self._update()
        else:
            # Could show notification here
            pass

    def _update(self):
        """Update icon and menu."""
        self._refresh_status()

        if self._icon:
            cap = self._status.get("capacity", 50)
            status = self._status.get("status", "Unknown")
            health = self._status.get("health", 100)

            self._icon.icon = create_battery_icon(cap, status, health)
            self._icon.menu = self._build_menu()
            self._icon.title = (
                f"PowerCtl: {cap}% — {status}"
            )

    def _auto_refresh(self):
        """Background thread for periodic updates."""
        while self._running:
            time.sleep(30)
            if self._running:
                try:
                    self._update()
                except Exception:
                    pass

    def _quit(self):
        """Stop the tray indicator."""
        self._running = False
        if self._icon:
            self._icon.stop()

    def run(self):
        """Start the tray indicator."""
        self._running = True
        self._refresh_status()

        cap = self._status.get("capacity", 50)
        status = self._status.get("status", "Unknown")
        health = self._status.get("health", 100)

        icon = create_battery_icon(cap, status, health)

        self._icon = pystray.Icon(
            "powerctl",
            icon=icon,
            title=f"PowerCtl: {cap}% — {status}",
            menu=self._build_menu(),
        )

        # Start auto-refresh thread
        refresh_thread = threading.Thread(target=self._auto_refresh, daemon=True)
        refresh_thread.start()

        self._icon.run()


def run_tray():
    """Entry point for tray indicator."""
    indicator = TrayIndicator()
    indicator.run()


if __name__ == "__main__":
    run_tray()

# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

PowerCtl is a Linux battery management tool (analog of macOS AlDente). It sets battery charge thresholds, monitors health, and manages power profiles via Linux sysfs. Currently a Python prototype targeting Python >= 3.10.

## Development Commands

```bash
# Install for development
# Creates .venv with system Python + --system-site-packages (for PyGObject/gi)
# Then installs project deps via uv pip
make dev

# Run components via venv entry points (NOT uv run — it recreates the venv)
.venv/bin/powerctl status
.venv/bin/powerctld
.venv/bin/powerctl-tray           # or: make tray

# Installation
make install-user                 # User-level install with systemd user service
make install-system               # System-wide install with udev rules + systemd
make uninstall
```

Package manager is **uv** (lock file: `uv.lock`). Build backend is **hatchling**.

**Important:** Do not use `uv run` — it recreates the venv without `--system-site-packages`, breaking access to system `PyGObject` (`gi`) which is required for the appindicator tray backend.

No test suite exists yet.

## Architecture

```
CLI (cli.py) / Tray (tray.py)
        │
        │  JSON over Unix domain socket
        │  /run/powerctl.sock (root) or /run/user/{uid}/powerctl.sock (user)
        ▼
  Daemon (daemon.py)  ──→  Health tracker (health.py) ──→ SQLite DB
        │
        ▼
  Battery sysfs interface (battery.py)  ──→  /sys/class/power_supply/BAT0/
```

**battery.py** — Reads/writes Linux sysfs for battery data. Detects laptop vendor (ThinkPad, ASUS, Huawei, Samsung, LG, System76, Framework, Acer) via `/proc/modules` and DMI data. Each vendor has different threshold capabilities and sysfs paths. `resolve_battery_name()` provides automatic fallback from default `BAT0` to the first detected battery (e.g. `BAT1`).

**daemon.py** — asyncio-based daemon. Polls battery state (default 30s), enforces charge thresholds, logs health data to SQLite (default 5min intervals), sends desktop notifications via `notify-send`. Exposes a Unix socket server for IPC. Config lives at `/etc/powerctl/config.json` (system) or `~/.config/powerctl/config.json` (user).

**health.py** — SQLite storage and analysis. Tables: `battery_log`, `config`, `alerts`. Calculates degradation rates by comparing 30-day windows. DB at `/var/lib/powerctl/battery.db` (system) or `~/.local/share/powerctl/battery.db` (user).

**cli.py** — argparse CLI. Sends JSON commands to daemon via Unix socket. Falls back to direct sysfs reads if daemon is unavailable. Commands: `status`, `set`, `health`, `history`, `config`, `daemon`.

**tray.py** — pystray + Pillow system tray icon. Uses appindicator backend (requires system `python3-gobject` + `libappindicator-gtk3`). Generates dynamic 64x64 battery icons with capacity fill and charging bolt. Communicates with daemon synchronously. Background refresh thread (30s). Menu shows `{percent}% - {status}` and charge limit presets.

## Key Patterns

- Dataclasses for structured data (`BatteryInfo`, `ThresholdCapability`)
- Enums for states (`BatteryStatus`, `Vendor`)
- asyncio for daemon concurrency (Unix socket server + monitoring loop)
- Graceful fallback: CLI reads sysfs directly when daemon is down
- Config merging: system config loaded first, user config overrides
- Socket permissions set to 0o666 for non-root client access
- Battery name auto-detection: `resolve_battery_name()` falls back from BAT0 to first real battery

## Acer WMI Battery Support

Acer laptops use a binary `health_mode` toggle via the out-of-tree `acer-wmi-battery` kernel module ([github.com/frederik-h/acer-wmi-battery](https://github.com/frederik-h/acer-wmi-battery)), not standard sysfs charge thresholds. The sysfs path is `/sys/bus/wmi/drivers/acer-wmi-battery/health_mode` (1 = limit to 80%, 0 = charge to 100%).

In `battery.py`, Acer is handled specially:
- `detect_threshold_capability()` checks for the WMI health_mode path
- `get_battery_info()` translates health_mode 1→80%, 0→100% for `threshold_end`
- `set_charge_threshold()` writes "1" (if end<=80) or "0" (if end>80) instead of a percentage

The module requires DKMS for persistence across kernel updates. The health_mode value resets on reboot — a systemd oneshot service is needed to re-enable it at boot.

Writing health_mode requires root. The daemon needs to run as root or use a udev rule to grant write access.

## Known Constraints

- **pystray Xorg Latin-1**: The Xorg backend encodes WM_NAME as Latin-1. Avoid non-ASCII characters (em-dash, etc.) in `pystray.Icon` titles and menu labels.
- **pystray callbacks**: `MenuItem` callbacks receive `(icon, item)` — lambdas must accept both args.
- **System dependencies for tray**: Requires system packages `python3-gobject` and `libappindicator-gtk3` for the appindicator backend. The venv must be created with `--system-site-packages` to access `gi`.

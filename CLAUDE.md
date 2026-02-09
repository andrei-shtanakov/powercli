# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

PowerCtl is a Linux battery management tool (analog of macOS AlDente). It sets battery charge thresholds, monitors health, and manages power profiles via Linux sysfs. Currently a Python prototype targeting Python >= 3.10.

## Development Commands

```bash
# Install for development (creates .venv, installs deps + project in editable mode)
make dev                          # uv sync --extra all

# Run components via uv
uv run python -m src.cli status  # CLI (entry point: powerctl)
uv run python -m src.daemon      # Daemon (entry point: powerctld)
uv run python -m src.tray        # System tray (entry point: powerctl-tray)

# Or via entry points after sync
uv run powerctl status
uv run powerctld
uv run powerctl-tray

# Installation
make install-user                 # User-level install with systemd user service
make install-system               # System-wide install with udev rules + systemd
make uninstall
```

Package manager is **uv** (lock file: `uv.lock`). Build backend is **hatchling**.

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

**battery.py** — Reads/writes Linux sysfs for battery data. Detects laptop vendor (ThinkPad, ASUS, Huawei, Samsung, LG, System76, Framework) via `/proc/modules` and DMI data. Each vendor has different threshold capabilities and sysfs paths.

**daemon.py** — asyncio-based daemon. Polls battery state (default 30s), enforces charge thresholds, logs health data to SQLite (default 5min intervals), sends desktop notifications via `notify-send`. Exposes a Unix socket server for IPC. Config lives at `/etc/powerctl/config.json` (system) or `~/.config/powerctl/config.json` (user).

**health.py** — SQLite storage and analysis. Tables: `battery_log`, `config`, `alerts`. Calculates degradation rates by comparing 30-day windows. DB at `/var/lib/powerctl/battery.db` (system) or `~/.local/share/powerctl/battery.db` (user).

**cli.py** — argparse CLI. Sends JSON commands to daemon via Unix socket. Falls back to direct sysfs reads if daemon is unavailable. Commands: `status`, `set`, `health`, `history`, `config`, `daemon`.

**tray.py** — pystray + Pillow system tray icon. Generates dynamic battery icons. Communicates with daemon synchronously. Background refresh thread (30s).

## Key Patterns

- Dataclasses for structured data (`BatteryInfo`, `ThresholdCapability`)
- Enums for states (`BatteryStatus`, `Vendor`)
- asyncio for daemon concurrency (Unix socket server + monitoring loop)
- Graceful fallback: CLI reads sysfs directly when daemon is down
- Config merging: system config loaded first, user config overrides
- Socket permissions set to 0o666 for non-root client access

## Entry Point Mismatch

`pyproject.toml` entry points reference `src.cli:main`, `src.daemon:run_daemon`, `src.tray:run_tray` — but modules currently live in the project root, not a `src/` directory. This needs reconciliation if packaging is attempted.

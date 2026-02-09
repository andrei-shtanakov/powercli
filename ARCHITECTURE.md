# PowerCtl — Linux Battery Management Tool

## Overview

PowerCtl is a Linux analog of AlDente for macOS. It allows users to set battery charge thresholds, monitor battery health, manage power profiles, and extend battery lifespan through intelligent charge management.

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                    User Interface                     │
│  ┌──────────────┐  ┌──────────┐  ┌───────────────┐  │
│  │ System Tray  │  │   CLI    │  │  GTK4 Window  │  │
│  │  (Indicator) │  │ powerctl │  │  (Optional)   │  │
│  └──────┬───────┘  └────┬─────┘  └───────┬───────┘  │
│         │               │                │           │
│         └───────────┬───┴────────────────┘           │
│                     │ JSON over Unix socket          │
│         ┌───────────▼──────────────┐                 │
│         │     powerctld (daemon)   │                 │
│         │  ┌─────────────────────┐ │                 │
│         │  │  Battery Monitor    │ │                 │
│         │  │  Threshold Manager  │ │                 │
│         │  │  Power Profiler     │ │                 │
│         │  │  Health Tracker     │ │                 │
│         │  │  Event Logger       │ │                 │
│         │  └─────────────────────┘ │                 │
│         └───────────┬──────────────┘                 │
│                     │                                │
│    ┌────────────────┼────────────────┐               │
│    │                │                │               │
│    ▼                ▼                ▼               │
│  sysfs          power-profiles   UPower             │
│  /sys/class/    daemon (D-Bus)   (D-Bus)            │
│  power_supply/                                      │
└─────────────────────────────────────────────────────┘
```

## Components

### 1. powerctld — System Daemon (systemd service)
- Monitors battery state via sysfs polling (every 30s)
- Reads/writes charge thresholds to kernel sysfs (or Acer WMI health_mode)
- Exposes JSON API over Unix socket (`/run/powerctl.sock` or `/run/user/{uid}/powerctl.sock`)
- Logs battery health history to SQLite
- Sends desktop notifications (charge complete, threshold reached, health alerts)

### 2. powerctl — CLI Tool
- Communicates with daemon via Unix socket; falls back to direct sysfs reads
- Commands: `status`, `set`, `health`, `history`, `config`, `daemon`

### 3. System Tray Indicator
- Shows battery %, charging status, active threshold
- Quick-access menu for threshold presets
- Color-coded icon (green/yellow/red based on health)

### 4. GTK4 Window (optional, future)
- Detailed graphs of battery health over time
- Charge/discharge curves
- Temperature monitoring
- Settings UI

## Supported Hardware

| Vendor     | Kernel Module     | Threshold Support |
|------------|-------------------|-------------------|
| ThinkPad   | thinkpad_acpi     | ✅ Start + Stop   |
| ASUS       | asus-wmi / asus-nb-wmi | ✅ Stop only |
| Huawei     | huawei-wmi        | ✅ Start + Stop   |
| Samsung    | samsung-laptop    | ✅ Stop only      |
| LG         | lg-laptop         | ✅ Stop only      |
| System76   | system76_acpi     | ✅ Start + Stop   |
| Framework  | framework-laptop  | ✅ Start + Stop   |
| Acer       | acer-wmi-battery  | ❌ Binary: 80% or off (DKMS) |
| Other      | varies            | ⚠️ Check sysfs    |

## Sysfs Interface

```
/sys/class/power_supply/BAT*/
├── capacity              # Current charge %
├── status                # Charging/Discharging/Full/Not charging
├── voltage_now           # Current voltage (µV)
├── current_now           # Current draw (µA)
├── charge_full           # Full charge capacity (µAh)
├── charge_full_design    # Design capacity (µAh)
├── cycle_count           # Charge cycles
├── technology            # Li-ion, Li-poly, etc.
├── charge_control_start_threshold  # Start charging below this %
└── charge_control_end_threshold    # Stop charging at this %

# Acer WMI (out-of-tree module, binary toggle)
/sys/bus/wmi/drivers/acer-wmi-battery/
├── health_mode           # 1 = limit to 80%, 0 = charge to 100%
├── calibration_mode      # 1 = start calibration cycle
└── temperature           # Battery temperature
```

## Unix Socket API

Socket: `/run/powerctl.sock` (root) or `/run/user/{uid}/powerctl.sock` (user)

JSON request/response over Unix stream socket. Client sends JSON, daemon responds with JSON.

### Commands
- `{"command": "status"}` — full battery status
- `{"command": "set-threshold", "end": 80}` — set charge threshold
- `{"command": "set-threshold", "end": 80, "start": 75}` — with resume point
- `{"command": "get-threshold"}` — current thresholds
- `{"command": "health"}` — health metrics and degradation rate
- `{"command": "history", "hours": 24}` — historical data
- `{"command": "config"}` — get config
- `{"command": "config", "set": {"key": "value"}}` — update config
- `{"command": "ping"}` — health check

## Data Storage

SQLite database at `/var/lib/powerctl/battery.db`:

```sql
CREATE TABLE battery_log (
    timestamp   INTEGER PRIMARY KEY,
    capacity    INTEGER,
    voltage     REAL,
    current     REAL,
    temperature REAL,
    status      TEXT,
    charge_full INTEGER,
    cycle_count INTEGER
);

CREATE TABLE config (
    key   TEXT PRIMARY KEY,
    value TEXT
);
```

## Technology Choices

### Python Prototype (this repo)
- **Daemon**: asyncio (Unix socket server + monitoring loop)
- **CLI**: argparse
- **Tray**: pystray (appindicator backend) + Pillow
- **DB**: sqlite3

### Future Rust Rewrite
- **Daemon**: tokio + zbus
- **CLI**: clap
- **Tray**: ksni or libappindicator bindings
- **DB**: rusqlite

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
│                     │ D-Bus IPC                      │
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

### 1. powerctld — System Daemon (systemd service, runs as root)
- Monitors battery state via sysfs polling (every 30s)
- Reads/writes charge thresholds to kernel sysfs
- Exposes D-Bus API for unprivileged clients
- Logs battery health history to SQLite
- Sends desktop notifications (charge complete, threshold reached, health alerts)

### 2. powerctl — CLI Tool
- Communicates with daemon via D-Bus
- Commands: `status`, `set-threshold`, `profile`, `health`, `history`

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
| Other      | varies            | ⚠️ Check sysfs    |

## Sysfs Interface

```
/sys/class/power_supply/BAT0/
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
```

## D-Bus API

Service: `org.powerctl.Daemon`
Path: `/org/powerctl/Battery`

### Methods
- `GetStatus() → dict` — full battery status
- `SetThreshold(start: int, end: int)` — set charge thresholds
- `GetThreshold() → (start: int, end: int)`
- `GetHealth() → dict` — health metrics
- `GetHistory(days: int) → array` — historical data
- `SetProfile(name: string)` — power-saver/balanced/performance

### Signals
- `ThresholdReached(level: int)` — battery hit configured threshold
- `HealthAlert(message: string)` — battery health degradation warning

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
- **Daemon**: asyncio + sdbus (systemd D-Bus bindings)
- **CLI**: Click
- **Tray**: pystray + Pillow or GTK StatusIcon
- **DB**: sqlite3

### Future Rust Rewrite
- **Daemon**: tokio + zbus
- **CLI**: clap
- **Tray**: ksni or libappindicator bindings
- **DB**: rusqlite

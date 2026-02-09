# ⚡ PowerCtl

**Linux battery management tool — AlDente for Linux**

Control battery charge thresholds, monitor battery health, and extend your laptop battery lifespan.

## Features

- 🔋 **Charge Limiting** — stop charging at any percentage (60%, 80%, etc.)
- 📊 **Health Monitoring** — track battery degradation over time with SQLite logging
- 🔔 **Smart Notifications** — alerts for threshold reached, low battery, high temperature
- 🖥️ **System Tray** — quick-access indicator with charge presets
- 📈 **History** — view battery stats over time
- ⚙️ **CLI + Daemon** — lightweight architecture with Unix socket IPC

## Supported Hardware

| Vendor | Module | Start Threshold | Stop Threshold | Notes |
|--------|--------|:-:|:-:|-------|
| Lenovo ThinkPad | thinkpad_acpi | ✅ | ✅ | |
| ASUS | asus-wmi | ❌ | ✅ | |
| Huawei | huawei-wmi | ✅ | ✅ | |
| Samsung | samsung-laptop | ❌ | ✅ | |
| LG | lg-laptop | ❌ | ✅ | |
| System76 | system76_acpi | ✅ | ✅ | |
| Framework | framework-laptop | ✅ | ✅ | |
| Acer | acer-wmi-battery | ❌ | ✅ | Binary: 80% or off. Out-of-tree module via [DKMS](https://github.com/frederik-h/acer-wmi-battery) |

## Quick Start

```bash
# Clone and install
git clone https://github.com/you/powerctl
cd powerctl

# User install (monitoring only, no root)
make install-user

# System install (enables charge threshold control)
make install-system

# Or manually (uses system Python for PyGObject/gi access)
make dev
```

## Usage

```bash
# Check battery status
powerctl status

# Set charge limit to 80%
powerctl set 80

# Set with resume threshold (ThinkPad, Huawei, etc.)
powerctl set 80 --resume 75

# View battery health
powerctl health

# View history
powerctl history --hours 48

# Manage config
powerctl config
powerctl config threshold_end 80
```

## Example Output

```
PowerCtl Battery Status
─────────────────────────────────────────────
  ⚡ Charging    ████████████████████░░░░░░░░░░ 67%

  Vendor          thinkpad
  Technology      Li-poly
  Voltage         12.45 V
  Power           28.5 W
  Health          94.2%
  Cycles          187
  Capacity        48.32 / 51.30 Wh

  Charge limit:  80%
  Resume at:     75%
```

## Architecture

```
powerctld (daemon)  ←→  Unix socket (JSON)  ←→  powerctl (CLI)
    │                                              powerctl-tray (indicator)
    │
    ├── sysfs (/sys/class/power_supply/BAT*/)
    ├── Acer WMI (/sys/bus/wmi/drivers/acer-wmi-battery/)
    ├── SQLite (health logging)
    └── notify-send (notifications)
```

The daemon runs as a systemd service and handles all privileged operations (writing charge thresholds).
Clients communicate via a Unix socket at `/run/powerctl.sock`.

## Configuration

Config is stored at `~/.config/powerctl/config.json` (user) or `/etc/powerctl/config.json` (system):

```json
{
  "poll_interval": 30,
  "log_interval": 300,
  "threshold_end": 80,
  "threshold_start": 75,
  "notifications": true,
  "low_battery_level": 20,
  "battery_name": "BAT0"
}
```

## Threshold Without Root

The recommended approach is the included udev rule, which grants group-level write access:

```bash
sudo groupadd powerctl
sudo usermod -aG powerctl $USER
sudo cp systemd/99-powerctl-battery.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
# Log out and back in
```

## Roadmap

- [ ] GTK4 / libadwaita settings window with health graphs
- [ ] D-Bus API (replace Unix socket)
- [ ] Power profiles integration (power-profiles-daemon)
- [ ] Temperature-aware charging (pause in heat)
- [ ] Rust rewrite (daemon core)
- [ ] Flatpak/Snap packaging

## License

MIT

"""
PowerCtl Battery Interface — reads/writes Linux sysfs for battery management.
"""

from __future__ import annotations

import os
import re
import logging
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

POWER_SUPPLY_PATH = Path("/sys/class/power_supply")
ACER_WMI_HEALTH_MODE = Path("/sys/bus/wmi/drivers/acer-wmi-battery/health_mode")


class BatteryStatus(Enum):
    CHARGING = "Charging"
    DISCHARGING = "Discharging"
    NOT_CHARGING = "Not charging"
    FULL = "Full"
    UNKNOWN = "Unknown"


class Vendor(Enum):
    THINKPAD = "thinkpad"
    ASUS = "asus"
    HUAWEI = "huawei"
    SAMSUNG = "samsung"
    LG = "lg"
    SYSTEM76 = "system76"
    ACER = "acer"
    FRAMEWORK = "framework"
    GENERIC = "generic"


@dataclass
class ThresholdCapability:
    """What threshold controls the hardware supports."""
    supports_start: bool = False
    supports_end: bool = False
    start_path: Optional[Path] = None
    end_path: Optional[Path] = None
    min_value: int = 0
    max_value: int = 100
    vendor: Vendor = Vendor.GENERIC


@dataclass
class BatteryInfo:
    """Snapshot of current battery state."""
    name: str = "BAT0"
    present: bool = False
    status: BatteryStatus = BatteryStatus.UNKNOWN
    capacity: int = 0  # percent
    voltage_now: float = 0.0  # V
    current_now: float = 0.0  # A
    power_now: float = 0.0  # W
    charge_full: int = 0  # µAh
    charge_full_design: int = 0  # µAh
    energy_full: float = 0.0  # Wh
    energy_full_design: float = 0.0  # Wh
    cycle_count: int = -1
    technology: str = "Unknown"
    temperature: float = 0.0  # °C (if available)
    health_percent: float = 100.0  # charge_full / charge_full_design * 100
    threshold_start: int = -1  # -1 = not supported
    threshold_end: int = -1


def _read_sysfs(path: Path) -> Optional[str]:
    """Read a sysfs file, return None on failure."""
    try:
        return path.read_text().strip()
    except (OSError, PermissionError) as e:
        logger.debug(f"Cannot read {path}: {e}")
        return None


def _read_sysfs_int(path: Path, default: int = 0) -> int:
    val = _read_sysfs(path)
    if val is None:
        return default
    try:
        return int(val)
    except ValueError:
        return default


def _write_sysfs(path: Path, value: str) -> bool:
    """Write to a sysfs file. Requires root."""
    try:
        path.write_text(value)
        logger.info(f"Wrote '{value}' to {path}")
        return True
    except (OSError, PermissionError) as e:
        logger.error(f"Cannot write {path}: {e}")
        return False


def detect_batteries() -> list[str]:
    """Find all battery devices in sysfs."""
    batteries = []
    if not POWER_SUPPLY_PATH.exists():
        return batteries
    for entry in POWER_SUPPLY_PATH.iterdir():
        type_file = entry / "type"
        if type_file.exists():
            psu_type = _read_sysfs(type_file)
            if psu_type == "Battery":
                batteries.append(entry.name)
    return sorted(batteries)


def detect_vendor() -> Vendor:
    """Detect laptop vendor from DMI or loaded kernel modules."""
    # Check loaded modules
    modules_path = Path("/proc/modules")
    if modules_path.exists():
        modules = modules_path.read_text()
        if "thinkpad_acpi" in modules:
            return Vendor.THINKPAD
        if "asus_wmi" in modules or "asus_nb_wmi" in modules:
            return Vendor.ASUS
        if "huawei_wmi" in modules:
            return Vendor.HUAWEI
        if "samsung_laptop" in modules:
            return Vendor.SAMSUNG
        if "lg_laptop" in modules:
            return Vendor.LG
        if "system76_acpi" in modules:
            return Vendor.SYSTEM76
        if "acer_wmi" in modules:
            return Vendor.ACER

    # Check DMI
    dmi_vendor = Path("/sys/class/dmi/id/sys_vendor")
    if dmi_vendor.exists():
        vendor_str = _read_sysfs(dmi_vendor) or ""
        vendor_lower = vendor_str.lower()
        if "lenovo" in vendor_lower:
            return Vendor.THINKPAD
        if "asus" in vendor_lower:
            return Vendor.ASUS
        if "huawei" in vendor_lower:
            return Vendor.HUAWEI
        if "samsung" in vendor_lower:
            return Vendor.SAMSUNG
        if "lg" in vendor_lower:
            return Vendor.LG
        if "system76" in vendor_lower:
            return Vendor.SYSTEM76
        if "acer" in vendor_lower:
            return Vendor.ACER
        if "framework" in vendor_lower:
            return Vendor.FRAMEWORK

    return Vendor.GENERIC


def detect_threshold_capability(battery_name: str = "BAT0") -> ThresholdCapability:
    """Detect what charge threshold controls are available."""
    battery_name = resolve_battery_name(battery_name)
    bat_path = POWER_SUPPLY_PATH / battery_name
    cap = ThresholdCapability(vendor=detect_vendor())

    # Standard sysfs threshold paths
    end_candidates = [
        bat_path / "charge_control_end_threshold",
        bat_path / "charge_stop_threshold",
    ]
    start_candidates = [
        bat_path / "charge_control_start_threshold",
        bat_path / "charge_start_threshold",
    ]

    for p in end_candidates:
        if p.exists():
            cap.supports_end = True
            cap.end_path = p
            break

    for p in start_candidates:
        if p.exists():
            cap.supports_start = True
            cap.start_path = p
            break

    # Vendor-specific: ASUS via platform driver
    if not cap.supports_end:
        asus_path = Path("/sys/class/power_supply/BAT0/charge_control_end_threshold")
        asus_platform = Path("/sys/devices/platform/asus-nb-wmi/charge_control_end_threshold")
        for p in [asus_path, asus_platform]:
            if p.exists():
                cap.supports_end = True
                cap.end_path = p
                break

    # Vendor-specific: Acer WMI battery health_mode (binary: 0=off, 1=limit 80%)
    if not cap.supports_end and ACER_WMI_HEALTH_MODE.exists():
        cap.supports_end = True
        cap.end_path = ACER_WMI_HEALTH_MODE
        cap.vendor = Vendor.ACER

    return cap


def resolve_battery_name(battery_name: str = "BAT0") -> str:
    """Return battery_name if it exists, otherwise the first detected battery."""
    bat_path = POWER_SUPPLY_PATH / battery_name
    if bat_path.exists():
        return battery_name
    batteries = detect_batteries()
    return batteries[0] if batteries else battery_name


def get_battery_info(battery_name: str = "BAT0") -> BatteryInfo:
    """Read complete battery information from sysfs."""
    battery_name = resolve_battery_name(battery_name)
    bat_path = POWER_SUPPLY_PATH / battery_name
    info = BatteryInfo(name=battery_name)

    if not bat_path.exists():
        return info

    info.present = True

    # Status
    status_str = _read_sysfs(bat_path / "status") or "Unknown"
    try:
        info.status = BatteryStatus(status_str)
    except ValueError:
        info.status = BatteryStatus.UNKNOWN

    # Capacity
    info.capacity = _read_sysfs_int(bat_path / "capacity", 0)

    # Voltage (µV → V)
    info.voltage_now = _read_sysfs_int(bat_path / "voltage_now", 0) / 1_000_000

    # Current (µA → A) or Power (µW → W)
    current_ua = _read_sysfs_int(bat_path / "current_now", 0)
    power_uw = _read_sysfs_int(bat_path / "power_now", 0)
    if current_ua > 0:
        info.current_now = current_ua / 1_000_000
        info.power_now = info.voltage_now * info.current_now
    elif power_uw > 0:
        info.power_now = power_uw / 1_000_000
        if info.voltage_now > 0:
            info.current_now = info.power_now / info.voltage_now

    # Charge capacity (µAh)
    info.charge_full = _read_sysfs_int(bat_path / "charge_full", 0)
    info.charge_full_design = _read_sysfs_int(bat_path / "charge_full_design", 0)

    # Energy capacity (µWh → Wh)
    energy_full = _read_sysfs_int(bat_path / "energy_full", 0)
    energy_full_design = _read_sysfs_int(bat_path / "energy_full_design", 0)
    if energy_full > 0:
        info.energy_full = energy_full / 1_000_000
        info.energy_full_design = energy_full_design / 1_000_000

    # Health
    if info.charge_full_design > 0 and info.charge_full > 0:
        info.health_percent = (info.charge_full / info.charge_full_design) * 100
    elif info.energy_full_design > 0 and info.energy_full > 0:
        info.health_percent = (info.energy_full / info.energy_full_design) * 100

    # Cycle count
    info.cycle_count = _read_sysfs_int(bat_path / "cycle_count", -1)

    # Technology
    info.technology = _read_sysfs(bat_path / "technology") or "Unknown"

    # Temperature (if available, units vary — usually tenths of °C)
    temp = _read_sysfs_int(bat_path / "temp", 0)
    if temp > 0:
        info.temperature = temp / 10.0

    # Thresholds
    cap = detect_threshold_capability(battery_name)
    if cap.supports_start and cap.start_path:
        info.threshold_start = _read_sysfs_int(cap.start_path, -1)
    if cap.supports_end and cap.end_path:
        if cap.vendor == Vendor.ACER:
            # Acer health_mode: 1=limit 80%, 0=no limit (100%)
            health_mode = _read_sysfs_int(cap.end_path, 0)
            info.threshold_end = 80 if health_mode == 1 else 100
        else:
            info.threshold_end = _read_sysfs_int(cap.end_path, -1)

    return info


def set_charge_threshold(
    end: int,
    start: Optional[int] = None,
    battery_name: str = "BAT0",
) -> tuple[bool, str]:
    """
    Set charge thresholds. Returns (success, message).

    Args:
        end: Stop charging at this percentage (40-100)
        start: Start charging below this percentage (optional, vendor-dependent)
        battery_name: Battery device name
    """
    battery_name = resolve_battery_name(battery_name)
    cap = detect_threshold_capability(battery_name)

    if not cap.supports_end:
        return False, (
            f"Charge thresholds not supported for {battery_name}. "
            f"Vendor: {cap.vendor.value}. "
            f"Check if the appropriate kernel module is loaded."
        )

    if not (40 <= end <= 100):
        return False, "End threshold must be between 40 and 100"

    if start is not None and not (20 <= start < end):
        return False, f"Start threshold must be between 20 and {end - 1}"

    # Acer: binary health_mode (80% or off)
    if cap.vendor == Vendor.ACER and cap.end_path:
        health_mode = "1" if end <= 80 else "0"
        if not _write_sysfs(cap.end_path, health_mode):
            return False, f"Failed to write health_mode to {cap.end_path}"
        if health_mode == "1":
            return True, "Acer health mode enabled: charging limited to 80%"
        else:
            return True, "Acer health mode disabled: charging to 100%"

    # For vendors that support both, set start first (some require start < end)
    if start is not None and cap.supports_start and cap.start_path:
        if not _write_sysfs(cap.start_path, str(start)):
            return False, f"Failed to write start threshold to {cap.start_path}"

    if cap.end_path:
        if not _write_sysfs(cap.end_path, str(end)):
            return False, f"Failed to write end threshold to {cap.end_path}"

    msg = f"Threshold set: stop at {end}%"
    if start is not None and cap.supports_start:
        msg += f", resume at {start}%"

    return True, msg


def get_time_remaining() -> Optional[float]:
    """Estimate time remaining in hours (discharge) or to full (charge)."""
    info = get_battery_info()

    if not info.present or info.power_now <= 0:
        return None

    if info.status == BatteryStatus.DISCHARGING:
        if info.energy_full > 0:
            energy_now_wh = info.energy_full * (info.capacity / 100)
            return energy_now_wh / info.power_now
    elif info.status == BatteryStatus.CHARGING:
        if info.energy_full > 0:
            energy_remaining = info.energy_full * ((100 - info.capacity) / 100)
            return energy_remaining / info.power_now

    return None

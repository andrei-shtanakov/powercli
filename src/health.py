"""
PowerCtl Health Tracker — logs battery state to SQLite for long-term monitoring.
"""

from __future__ import annotations

import sqlite3
import time
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .battery import BatteryInfo, get_battery_info

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = Path("/var/lib/powerctl/battery.db")
USER_DB_PATH = Path.home() / ".local/share/powerctl/battery.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS battery_log (
    timestamp       INTEGER NOT NULL,
    battery_name    TEXT NOT NULL DEFAULT 'BAT0',
    capacity        INTEGER,
    status          TEXT,
    voltage         REAL,
    current_draw    REAL,
    power_draw      REAL,
    charge_full     INTEGER,
    charge_full_design INTEGER,
    energy_full     REAL,
    energy_full_design REAL,
    cycle_count     INTEGER,
    temperature     REAL,
    health_percent  REAL,
    threshold_start INTEGER,
    threshold_end   INTEGER,
    PRIMARY KEY (timestamp, battery_name)
);

CREATE TABLE IF NOT EXISTS config (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp INTEGER NOT NULL,
    level     TEXT NOT NULL,  -- info, warning, critical
    message   TEXT NOT NULL,
    acknowledged INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_battery_log_ts ON battery_log(timestamp);
CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(timestamp);
"""


@dataclass
class HealthSummary:
    current_health: float  # percentage
    design_capacity_wh: float
    current_capacity_wh: float
    cycle_count: int
    health_trend: str  # "stable", "declining", "good"
    degradation_rate: float  # % per month
    estimated_cycles_remaining: int
    first_log_date: Optional[int] = None  # timestamp
    total_logs: int = 0


class HealthTracker:
    def __init__(self, db_path: Optional[Path] = None):
        if db_path is None:
            # Use system path if writable, otherwise user path
            if DEFAULT_DB_PATH.parent.exists() and os.access(DEFAULT_DB_PATH.parent, os.W_OK):
                db_path = DEFAULT_DB_PATH
            else:
                db_path = USER_DB_PATH

        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.executescript(SCHEMA)

    def log_snapshot(self, info: Optional[BatteryInfo] = None) -> None:
        """Record current battery state."""
        if info is None:
            info = get_battery_info()

        if not info.present:
            return

        ts = int(time.time())

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO battery_log
                (timestamp, battery_name, capacity, status, voltage, current_draw,
                 power_draw, charge_full, charge_full_design, energy_full,
                 energy_full_design, cycle_count, temperature, health_percent,
                 threshold_start, threshold_end)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts, info.name, info.capacity, info.status.value,
                    info.voltage_now, info.current_now, info.power_now,
                    info.charge_full, info.charge_full_design,
                    info.energy_full, info.energy_full_design,
                    info.cycle_count, info.temperature, info.health_percent,
                    info.threshold_start, info.threshold_end,
                ),
            )

    def get_health_summary(self, battery_name: str = "BAT0") -> HealthSummary:
        """Compute health summary from historical data."""
        info = get_battery_info(battery_name)

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row

            # Get total logs and date range
            row = conn.execute(
                "SELECT COUNT(*) as cnt, MIN(timestamp) as first_ts "
                "FROM battery_log WHERE battery_name = ?",
                (battery_name,),
            ).fetchone()

            total_logs = row["cnt"] if row else 0
            first_ts = row["first_ts"] if row else None

            # Calculate degradation trend (last 30 days vs previous 30 days)
            now = int(time.time())
            month_ago = now - 30 * 86400
            two_months_ago = now - 60 * 86400

            recent_health = conn.execute(
                "SELECT AVG(health_percent) as avg_health FROM battery_log "
                "WHERE battery_name = ? AND timestamp > ?",
                (battery_name, month_ago),
            ).fetchone()

            older_health = conn.execute(
                "SELECT AVG(health_percent) as avg_health FROM battery_log "
                "WHERE battery_name = ? AND timestamp BETWEEN ? AND ?",
                (battery_name, two_months_ago, month_ago),
            ).fetchone()

        # Compute degradation rate
        degradation_rate = 0.0
        trend = "stable"

        if recent_health and older_health:
            rh = recent_health["avg_health"]
            oh = older_health["avg_health"]
            if rh is not None and oh is not None and oh > 0:
                degradation_rate = oh - rh  # positive = declining
                if degradation_rate > 1.0:
                    trend = "declining"
                elif degradation_rate < 0.1:
                    trend = "good"

        # Rough estimate of remaining cycles
        # Li-ion typically rated for 500-1000 cycles to 80% health
        remaining_health = info.health_percent - 80.0
        if degradation_rate > 0 and info.cycle_count > 0:
            estimated_remaining = int(remaining_health / degradation_rate * 30)
        else:
            estimated_remaining = max(0, int((remaining_health / 20) * 500))

        return HealthSummary(
            current_health=info.health_percent,
            design_capacity_wh=info.energy_full_design,
            current_capacity_wh=info.energy_full,
            cycle_count=info.cycle_count,
            health_trend=trend,
            degradation_rate=degradation_rate,
            estimated_cycles_remaining=estimated_remaining,
            first_log_date=first_ts,
            total_logs=total_logs,
        )

    def get_history(
        self,
        battery_name: str = "BAT0",
        hours: int = 24,
    ) -> list[dict]:
        """Get recent battery history."""
        since = int(time.time()) - hours * 3600

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM battery_log "
                "WHERE battery_name = ? AND timestamp > ? "
                "ORDER BY timestamp ASC",
                (battery_name, since),
            ).fetchall()

        return [dict(r) for r in rows]

    def add_alert(self, level: str, message: str) -> None:
        """Store an alert."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO alerts (timestamp, level, message) VALUES (?, ?, ?)",
                (int(time.time()), level, message),
            )

    def check_health_alerts(self, info: Optional[BatteryInfo] = None) -> list[str]:
        """Check for conditions that warrant alerts."""
        if info is None:
            info = get_battery_info()

        alerts = []

        if info.health_percent < 80:
            alerts.append(
                f"⚠️  Battery health is {info.health_percent:.1f}% — "
                f"consider replacing the battery"
            )
        elif info.health_percent < 90:
            alerts.append(
                f"ℹ️  Battery health is {info.health_percent:.1f}% — "
                f"some degradation detected"
            )

        if info.temperature > 45:
            alerts.append(
                f"🌡️  Battery temperature is {info.temperature:.1f}°C — "
                f"this accelerates degradation"
            )

        if info.cycle_count > 800:
            alerts.append(
                f"🔄 Battery has {info.cycle_count} cycles — "
                f"approaching end of rated lifespan"
            )

        return alerts


# Need this import for os.access check
import os

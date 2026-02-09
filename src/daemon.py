"""
PowerCtl Daemon — background service for battery monitoring and threshold management.

Runs as a systemd service. Periodically polls battery state, enforces thresholds,
logs health data, and sends desktop notifications.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
import time
from pathlib import Path
from typing import Optional

from .battery import (
    BatteryStatus,
    detect_batteries,
    detect_threshold_capability,
    detect_vendor,
    get_battery_info,
    set_charge_threshold,
)
from .health import HealthTracker

logger = logging.getLogger("powerctld")

CONFIG_PATH = Path("/etc/powerctl/config.json")
USER_CONFIG_PATH = Path.home() / ".config/powerctl/config.json"
SOCKET_PATH = Path("/run/powerctl.sock")
USER_SOCKET_PATH = Path(f"/run/user/{os.getuid()}/powerctl.sock")

DEFAULT_CONFIG = {
    "poll_interval": 30,  # seconds
    "log_interval": 300,  # log to DB every 5 minutes
    "threshold_end": 80,
    "threshold_start": 75,  # only used if hardware supports it
    "notifications": True,
    "notify_on_threshold": True,
    "notify_on_full": True,
    "notify_on_low": True,
    "low_battery_level": 20,
    "critical_battery_level": 5,
    "battery_name": "BAT0",
}


def load_config() -> dict:
    """Load configuration, merging defaults with user/system config."""
    config = DEFAULT_CONFIG.copy()

    for path in [CONFIG_PATH, USER_CONFIG_PATH]:
        if path.exists():
            try:
                with open(path) as f:
                    user_config = json.load(f)
                config.update(user_config)
                logger.info(f"Loaded config from {path}")
            except (json.JSONDecodeError, OSError) as e:
                logger.warning(f"Failed to load {path}: {e}")

    return config


def save_config(config: dict, system: bool = False) -> bool:
    """Save configuration."""
    path = CONFIG_PATH if system else USER_CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "w") as f:
            json.dump(config, f, indent=2)
        return True
    except OSError as e:
        logger.error(f"Failed to save config to {path}: {e}")
        return False


def send_notification(title: str, body: str, urgency: str = "normal") -> None:
    """Send desktop notification via notify-send."""
    try:
        os.system(
            f'notify-send -u {urgency} -a PowerCtl '
            f'-i battery "{title}" "{body}"'
        )
    except Exception as e:
        logger.debug(f"Notification failed: {e}")


class PowerCtlDaemon:
    def __init__(self):
        self.config = load_config()
        self.tracker = HealthTracker()
        self.running = False
        self._last_log_time = 0
        self._last_status = None
        self._threshold_notified = False

    async def handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ):
        """Handle incoming Unix socket commands."""
        try:
            data = await asyncio.wait_for(reader.read(4096), timeout=5.0)
            if not data:
                return

            request = json.loads(data.decode())
            command = request.get("command", "")
            response = await self._process_command(command, request)

            writer.write(json.dumps(response).encode())
            await writer.drain()
        except Exception as e:
            logger.error(f"Client handler error: {e}")
            try:
                writer.write(json.dumps({"error": str(e)}).encode())
                await writer.drain()
            except Exception:
                pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _process_command(self, command: str, request: dict) -> dict:
        """Process a command from CLI/GUI client."""
        bat_name = self.config["battery_name"]

        if command == "status":
            info = get_battery_info(bat_name)
            cap = detect_threshold_capability(bat_name)
            time_rem = None
            if info.power_now > 0:
                if info.status == BatteryStatus.DISCHARGING and info.energy_full > 0:
                    time_rem = (info.energy_full * info.capacity / 100) / info.power_now
                elif info.status == BatteryStatus.CHARGING and info.energy_full > 0:
                    time_rem = (info.energy_full * (100 - info.capacity) / 100) / info.power_now

            return {
                "battery": bat_name,
                "present": info.present,
                "status": info.status.value,
                "capacity": info.capacity,
                "voltage": round(info.voltage_now, 2),
                "current": round(info.current_now, 3),
                "power": round(info.power_now, 2),
                "health": round(info.health_percent, 1),
                "cycle_count": info.cycle_count,
                "technology": info.technology,
                "temperature": info.temperature,
                "energy_full": round(info.energy_full, 2),
                "energy_full_design": round(info.energy_full_design, 2),
                "threshold_start": info.threshold_start,
                "threshold_end": info.threshold_end,
                "threshold_supported_start": cap.supports_start,
                "threshold_supported_end": cap.supports_end,
                "vendor": detect_vendor().value,
                "time_remaining_hours": round(time_rem, 2) if time_rem else None,
            }

        elif command == "set-threshold":
            end = request.get("end", 80)
            start = request.get("start")
            success, msg = set_charge_threshold(end, start, bat_name)

            if success:
                self.config["threshold_end"] = end
                if start is not None:
                    self.config["threshold_start"] = start
                save_config(self.config)

            return {"success": success, "message": msg}

        elif command == "get-threshold":
            cap = detect_threshold_capability(bat_name)
            info = get_battery_info(bat_name)
            return {
                "start": info.threshold_start,
                "end": info.threshold_end,
                "configured_start": self.config.get("threshold_start"),
                "configured_end": self.config.get("threshold_end"),
                "supports_start": cap.supports_start,
                "supports_end": cap.supports_end,
            }

        elif command == "health":
            summary = self.tracker.get_health_summary(bat_name)
            alerts = self.tracker.check_health_alerts()
            return {
                "health_percent": round(summary.current_health, 1),
                "design_capacity_wh": round(summary.design_capacity_wh, 2),
                "current_capacity_wh": round(summary.current_capacity_wh, 2),
                "cycle_count": summary.cycle_count,
                "trend": summary.health_trend,
                "degradation_rate_per_month": round(summary.degradation_rate, 2),
                "estimated_cycles_remaining": summary.estimated_cycles_remaining,
                "total_logs": summary.total_logs,
                "alerts": alerts,
            }

        elif command == "history":
            hours = request.get("hours", 24)
            history = self.tracker.get_history(bat_name, hours)
            return {"entries": history, "count": len(history)}

        elif command == "config":
            if "set" in request:
                for key, value in request["set"].items():
                    if key in DEFAULT_CONFIG:
                        self.config[key] = value
                save_config(self.config)
                return {"success": True, "config": self.config}
            return {"config": self.config}

        elif command == "ping":
            return {"status": "ok", "uptime": time.time()}

        else:
            return {"error": f"Unknown command: {command}"}

    async def _monitor_loop(self):
        """Main monitoring loop."""
        while self.running:
            try:
                info = get_battery_info(self.config["battery_name"])

                if not info.present:
                    await asyncio.sleep(self.config["poll_interval"])
                    continue

                # Log to database periodically
                now = time.time()
                if now - self._last_log_time >= self.config["log_interval"]:
                    self.tracker.log_snapshot(info)
                    self._last_log_time = now

                # Notifications
                if self.config["notifications"]:
                    self._check_notifications(info)

                self._last_status = info.status

            except Exception as e:
                logger.error(f"Monitor loop error: {e}")

            await asyncio.sleep(self.config["poll_interval"])

    def _check_notifications(self, info):
        """Send notifications based on battery state."""
        # Threshold reached
        if (
            self.config["notify_on_threshold"]
            and info.threshold_end > 0
            and info.capacity >= info.threshold_end
            and info.status == BatteryStatus.NOT_CHARGING
            and not self._threshold_notified
        ):
            send_notification(
                "Charge Limit Reached",
                f"Battery at {info.capacity}% — charging stopped at {info.threshold_end}% to preserve battery health.",
            )
            self._threshold_notified = True

        # Reset notification flag when discharging
        if info.status == BatteryStatus.DISCHARGING:
            self._threshold_notified = False

        # Full charge
        if (
            self.config["notify_on_full"]
            and info.status == BatteryStatus.FULL
            and self._last_status != BatteryStatus.FULL
        ):
            send_notification(
                "Battery Fully Charged",
                "Consider unplugging to reduce battery wear.",
            )

        # Low battery
        if info.status == BatteryStatus.DISCHARGING:
            if (
                self.config["notify_on_low"]
                and info.capacity <= self.config["critical_battery_level"]
            ):
                send_notification(
                    "⚠️ Critical Battery",
                    f"Battery at {info.capacity}% — plug in immediately!",
                    urgency="critical",
                )
            elif (
                self.config["notify_on_low"]
                and info.capacity <= self.config["low_battery_level"]
            ):
                send_notification(
                    "Low Battery",
                    f"Battery at {info.capacity}% — consider plugging in.",
                    urgency="normal",
                )

    async def start(self):
        """Start the daemon."""
        self.running = True

        # Determine socket path
        socket_path = SOCKET_PATH if os.getuid() == 0 else USER_SOCKET_PATH
        socket_path.parent.mkdir(parents=True, exist_ok=True)

        # Clean up stale socket
        if socket_path.exists():
            socket_path.unlink()

        # Apply configured thresholds on startup
        cap = detect_threshold_capability(self.config["battery_name"])
        if cap.supports_end:
            end = self.config["threshold_end"]
            start = self.config.get("threshold_start") if cap.supports_start else None
            success, msg = set_charge_threshold(end, start, self.config["battery_name"])
            logger.info(f"Applied threshold on startup: {msg}")

        # Start Unix socket server
        server = await asyncio.start_unix_server(
            self.handle_client, path=str(socket_path)
        )
        os.chmod(socket_path, 0o666)  # Allow non-root clients
        logger.info(f"Daemon listening on {socket_path}")

        # Start monitor loop
        monitor_task = asyncio.create_task(self._monitor_loop())

        # Handle signals
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, lambda: asyncio.create_task(self.stop()))

        logger.info(
            f"PowerCtl daemon started. "
            f"Battery: {self.config['battery_name']}, "
            f"Vendor: {detect_vendor().value}, "
            f"Threshold: {self.config['threshold_end']}%"
        )

        try:
            await asyncio.gather(server.serve_forever(), monitor_task)
        except asyncio.CancelledError:
            pass
        finally:
            server.close()
            if socket_path.exists():
                socket_path.unlink()

    async def stop(self):
        """Stop the daemon gracefully."""
        logger.info("Shutting down PowerCtl daemon...")
        self.running = False
        # Cancel all tasks
        for task in asyncio.all_tasks():
            if task is not asyncio.current_task():
                task.cancel()


def run_daemon():
    """Entry point for the daemon."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )

    daemon = PowerCtlDaemon()
    asyncio.run(daemon.start())

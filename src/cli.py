"""
PowerCtl CLI — command-line interface for battery management.

Communicates with powerctld daemon via Unix socket.
Falls back to direct sysfs access for read-only operations.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

SOCKET_PATH = Path("/run/powerctl.sock")
USER_SOCKET_PATH = Path(f"/run/user/{os.getuid()}/powerctl.sock")

# ANSI colors
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
CYAN = "\033[96m"
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"


def get_socket_path() -> Path:
    """Find the daemon socket."""
    if SOCKET_PATH.exists():
        return SOCKET_PATH
    if USER_SOCKET_PATH.exists():
        return USER_SOCKET_PATH
    return USER_SOCKET_PATH  # default for connection attempt


async def send_command(command: str, **kwargs) -> dict:
    """Send a command to the daemon and return the response."""
    socket_path = get_socket_path()

    try:
        reader, writer = await asyncio.open_unix_connection(str(socket_path))

        request = {"command": command, **kwargs}
        writer.write(json.dumps(request).encode())
        await writer.drain()

        # Signal that we're done writing
        writer.write_eof()

        data = await asyncio.wait_for(reader.read(65536), timeout=10.0)
        writer.close()
        await writer.wait_closed()

        return json.loads(data.decode())
    except FileNotFoundError:
        return {"error": "Daemon not running. Start it with: powerctld"}
    except ConnectionRefusedError:
        return {"error": "Cannot connect to daemon. Is powerctld running?"}
    except asyncio.TimeoutError:
        return {"error": "Daemon did not respond in time."}
    except Exception as e:
        return {"error": f"Communication error: {e}"}


def color_percent(value: float, thresholds=(30, 60, 90)) -> str:
    """Colorize a percentage value."""
    if value >= thresholds[2]:
        return f"{GREEN}{value:.1f}%{RESET}"
    elif value >= thresholds[1]:
        return f"{YELLOW}{value:.1f}%{RESET}"
    elif value >= thresholds[0]:
        return f"{YELLOW}{value:.1f}%{RESET}"
    else:
        return f"{RED}{value:.1f}%{RESET}"


def format_time(hours: float) -> str:
    """Format hours into human-readable time."""
    if hours < 1:
        return f"{int(hours * 60)} min"
    h = int(hours)
    m = int((hours - h) * 60)
    return f"{h}h {m}min"


def cmd_status(args):
    """Show battery status."""
    result = asyncio.run(send_command("status"))

    if "error" in result:
        # Fallback to direct read
        from .battery import get_battery_info, detect_threshold_capability, detect_vendor
        info = get_battery_info()
        cap = detect_threshold_capability()
        result = {
            "present": info.present,
            "status": info.status.value,
            "capacity": info.capacity,
            "voltage": round(info.voltage_now, 2),
            "power": round(info.power_now, 2),
            "health": round(info.health_percent, 1),
            "cycle_count": info.cycle_count,
            "technology": info.technology,
            "temperature": info.temperature,
            "energy_full": round(info.energy_full, 2),
            "energy_full_design": round(info.energy_full_design, 2),
            "threshold_start": info.threshold_start,
            "threshold_end": info.threshold_end,
            "threshold_supported_end": cap.supports_end,
            "vendor": detect_vendor().value,
            "time_remaining_hours": None,
        }

    if not result.get("present", False):
        print(f"{RED}No battery detected{RESET}")
        return

    status = result["status"]
    status_icon = {
        "Charging": "⚡",
        "Discharging": "🔋",
        "Full": "✅",
        "Not charging": "🔌",
    }.get(status, "❓")

    cap = result["capacity"]
    bar_len = 30
    filled = int(cap / 100 * bar_len)
    bar_color = GREEN if cap > 50 else YELLOW if cap > 20 else RED
    bar = f"{bar_color}{'█' * filled}{'░' * (bar_len - filled)}{RESET}"

    print(f"\n{BOLD}PowerCtl Battery Status{RESET}")
    print(f"{'─' * 45}")
    print(f"  {status_icon} {BOLD}{status}{RESET}    {bar} {cap}%")
    print()

    # Details
    details = [
        ("Vendor", result.get("vendor", "unknown")),
        ("Technology", result.get("technology", "?")),
        ("Voltage", f"{result.get('voltage', 0)} V"),
        ("Power", f"{result.get('power', 0)} W"),
        ("Health", color_percent(result.get("health", 0))),
        ("Cycles", str(result.get("cycle_count", "N/A"))),
        ("Capacity", f"{result.get('energy_full', 0)} / {result.get('energy_full_design', 0)} Wh"),
    ]

    if result.get("temperature", 0) > 0:
        details.append(("Temperature", f"{result['temperature']}°C"))

    if result.get("time_remaining_hours"):
        label = "Time to full" if status == "Charging" else "Time remaining"
        details.append((label, format_time(result["time_remaining_hours"])))

    for label, value in details:
        print(f"  {DIM}{label:15}{RESET} {value}")

    # Threshold info
    print()
    th_end = result.get("threshold_end", -1)
    th_start = result.get("threshold_start", -1)
    supported = result.get("threshold_supported_end", False)

    if supported:
        if th_end > 0:
            print(f"  {CYAN}Charge limit:  {th_end}%{RESET}")
        if th_start > 0:
            print(f"  {CYAN}Resume at:     {th_start}%{RESET}")
        if th_end <= 0:
            print(f"  {DIM}No charge limit set (charging to 100%){RESET}")
    else:
        print(f"  {DIM}Charge thresholds not supported on this hardware{RESET}")

    print()


def cmd_set(args):
    """Set charge threshold."""
    result = asyncio.run(send_command(
        "set-threshold",
        end=args.limit,
        start=args.resume,
    ))

    if "error" in result:
        print(f"{RED}Error: {result['error']}{RESET}")
        sys.exit(1)

    if result.get("success"):
        print(f"{GREEN}✓ {result['message']}{RESET}")
    else:
        print(f"{RED}✗ {result.get('message', 'Failed')}{RESET}")
        sys.exit(1)


def cmd_health(args):
    """Show battery health report."""
    result = asyncio.run(send_command("health"))

    if "error" in result:
        print(f"{RED}Error: {result['error']}{RESET}")
        # Fallback
        from .battery import get_battery_info
        info = get_battery_info()
        print(f"\n{BOLD}Battery Health (direct read){RESET}")
        print(f"  Health:  {color_percent(info.health_percent)}")
        print(f"  Cycles:  {info.cycle_count}")
        return

    print(f"\n{BOLD}Battery Health Report{RESET}")
    print(f"{'─' * 45}")
    print(f"  Health:          {color_percent(result['health_percent'])}")
    print(f"  Design capacity: {result['design_capacity_wh']} Wh")
    print(f"  Current:         {result['current_capacity_wh']} Wh")
    print(f"  Cycles:          {result['cycle_count']}")
    print(f"  Trend:           {result['trend']}")

    if result["degradation_rate_per_month"] > 0:
        print(f"  Degradation:     {result['degradation_rate_per_month']}% / month")

    print(f"  Data points:     {result['total_logs']}")
    print()

    if result.get("alerts"):
        print(f"  {BOLD}Alerts:{RESET}")
        for alert in result["alerts"]:
            print(f"    {alert}")
        print()


def cmd_history(args):
    """Show battery history."""
    result = asyncio.run(send_command("history", hours=args.hours))

    if "error" in result:
        print(f"{RED}Error: {result['error']}{RESET}")
        return

    entries = result.get("entries", [])
    if not entries:
        print("No history data available yet.")
        return

    print(f"\n{BOLD}Battery History (last {args.hours}h) — {len(entries)} entries{RESET}")
    print(f"{'─' * 65}")
    print(f"  {'Time':20} {'%':>5} {'Status':15} {'Power':>7} {'Health':>8}")
    print(f"  {'─' * 20} {'─' * 5} {'─' * 15} {'─' * 7} {'─' * 8}")

    for entry in entries[-30:]:  # Show last 30
        ts = datetime.fromtimestamp(entry["timestamp"]).strftime("%Y-%m-%d %H:%M")
        print(
            f"  {ts:20} {entry['capacity']:>4}% "
            f"{entry['status']:15} "
            f"{entry.get('power_draw', 0):>6.1f}W "
            f"{entry.get('health_percent', 0):>6.1f}%"
        )

    if len(entries) > 30:
        print(f"  {DIM}... and {len(entries) - 30} more entries{RESET}")
    print()


def cmd_config(args):
    """View or modify configuration."""
    if args.key and args.value:
        # Try to parse value as JSON (for numbers, booleans)
        try:
            value = json.loads(args.value)
        except json.JSONDecodeError:
            value = args.value

        result = asyncio.run(send_command("config", set={args.key: value}))
    else:
        result = asyncio.run(send_command("config"))

    if "error" in result:
        print(f"{RED}Error: {result['error']}{RESET}")
        return

    config = result.get("config", {})
    print(f"\n{BOLD}PowerCtl Configuration{RESET}")
    print(f"{'─' * 45}")
    for key, value in sorted(config.items()):
        print(f"  {key:25} {value}")
    print()


def cmd_daemon(args):
    """Start the daemon."""
    from .daemon import run_daemon
    run_daemon()


def main():
    parser = argparse.ArgumentParser(
        prog="powerctl",
        description="PowerCtl — Linux battery management tool",
    )
    subparsers = parser.add_subparsers(dest="command", help="Command")

    # status
    subparsers.add_parser("status", help="Show battery status")

    # set
    set_parser = subparsers.add_parser("set", help="Set charge threshold")
    set_parser.add_argument("limit", type=int, help="Stop charging at this %% (40-100)")
    set_parser.add_argument("--resume", type=int, default=None,
                            help="Resume charging below this %% (optional)")

    # health
    subparsers.add_parser("health", help="Show battery health report")

    # history
    hist_parser = subparsers.add_parser("history", help="Show battery history")
    hist_parser.add_argument("--hours", type=int, default=24,
                             help="Hours of history to show (default: 24)")

    # config
    cfg_parser = subparsers.add_parser("config", help="View/modify configuration")
    cfg_parser.add_argument("key", nargs="?", help="Config key to set")
    cfg_parser.add_argument("value", nargs="?", help="New value")

    # daemon
    subparsers.add_parser("daemon", help="Start the background daemon")

    args = parser.parse_args()

    if args.command is None:
        # Default to status
        args.command = "status"
        cmd_status(args)
    elif args.command == "status":
        cmd_status(args)
    elif args.command == "set":
        cmd_set(args)
    elif args.command == "health":
        cmd_health(args)
    elif args.command == "history":
        cmd_history(args)
    elif args.command == "config":
        cmd_config(args)
    elif args.command == "daemon":
        cmd_daemon(args)


if __name__ == "__main__":
    main()

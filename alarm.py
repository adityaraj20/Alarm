#!/usr/bin/env python3
"""
alarm.py — A minimal but complete CLI alarm clock.

Design decisions:
  - Alarms stored in ~/.alarms.json so they persist across runs
  - Background thread per alarm so the CLI stays responsive
  - Sound via 'playsound' if available, falls back to terminal bell (\a)
  - Human-friendly time parsing: "9:30am", "14:00", "in 5 minutes"
  - Named alarms so users can cancel by label, not by opaque ID
"""

import argparse
import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

STORE = Path.home() / ".alarms.json"


# ── Storage helpers ────────────────────────────────────────────────────────────

def load_alarms() -> dict:
    if STORE.exists():
        try:
            return json.loads(STORE.read_text())
        except json.JSONDecodeError:
            return {}
    return {}


def save_alarms(alarms: dict) -> None:
    STORE.write_text(json.dumps(alarms, indent=2))


# ── Time parsing ───────────────────────────────────────────────────────────────

def parse_time(raw: str) -> datetime:
    """
    Accept several human-friendly formats:
      "9:30am"  "14:05"  "in 5 minutes"  "in 2 hours"
    Always returns a datetime in the local timezone for today
    (or tomorrow if the time has already passed today).
    """
    raw = raw.strip().lower()

    # "in X minutes" / "in X hours"
    if raw.startswith("in "):
        parts = raw[3:].split()
        if len(parts) == 2 and parts[0].isdigit():
            value = int(parts[0])
            unit = parts[1].rstrip("s")          # "minute" or "hour"
            if unit == "minute":
                return datetime.now().astimezone() + timedelta(minutes=value)
            if unit == "hour":
                return datetime.now().astimezone() + timedelta(hours=value)
        raise ValueError(f"Cannot parse relative time: '{raw}'. Try 'in 5 minutes'.")

    # Absolute time: try several formats
    for fmt in ("%I:%M%p", "%I%p", "%H:%M", "%H%M"):
        try:
            t = datetime.strptime(raw, fmt)
            now = datetime.now().astimezone()
            candidate = now.replace(
                hour=t.hour, minute=t.minute, second=0, microsecond=0
            )
            if candidate <= now:
                candidate += timedelta(days=1)   # schedule for tomorrow
            return candidate
        except ValueError:
            continue

    raise ValueError(
        f"Cannot parse '{raw}'. Try '9:30am', '14:00', or 'in 10 minutes'."
    )


# ── Sound ──────────────────────────────────────────────────────────────────────

def ring(label: str) -> None:
    """Print a visual alert and try to play a sound."""
    border = "=" * 50
    print(f"\n{border}")
    print(f"  🔔  ALARM: {label}")
    print(f"  🕐  {datetime.now().strftime('%H:%M:%S')}")
    print(f"{border}\n")

    # Try playsound (optional dep), fall back to terminal bell
    try:
        from playsound import playsound
        # Use a built-in system sound if available
        sounds = [
            "/usr/share/sounds/alsa/Front_Center.wav",    # Linux
            "/System/Library/Sounds/Glass.aiff",          # macOS
        ]
        for path in sounds:
            if os.path.exists(path):
                playsound(path, block=False)
                break
        else:
            print("\a", end="", flush=True)
    except Exception:
        # Terminal bell — works everywhere, subtle but functional
        for _ in range(3):
            print("\a", end="", flush=True)
            time.sleep(0.4)


# ── Alarm thread ───────────────────────────────────────────────────────────────

def alarm_thread(label: str, fire_at: datetime, alarms: dict) -> None:
    """Sleep until fire_at, ring, then remove the alarm from the store."""
    now = datetime.now().astimezone()
    delay = (fire_at - now).total_seconds()
    if delay > 0:
        time.sleep(delay)
    ring(label)
    # Remove from persistent store after firing
    current = load_alarms()
    current.pop(label, None)
    save_alarms(current)


# ── Commands ───────────────────────────────────────────────────────────────────

def cmd_set(args) -> None:
    label = args.label
    try:
        fire_at = parse_time(args.time)
    except ValueError as e:
        print(f"Error: {e}")
        sys.exit(1)

    alarms = load_alarms()
    if label in alarms:
        print(f"An alarm named '{label}' already exists. Cancel it first.")
        sys.exit(1)

    alarms[label] = fire_at.isoformat()
    save_alarms(alarms)

    delta = fire_at - datetime.now().astimezone()
    mins = int(delta.total_seconds() // 60)
    secs = int(delta.total_seconds() % 60)
    print(f"✓ Alarm '{label}' set for {fire_at.strftime('%H:%M on %d %b')} "
          f"(in {mins}m {secs}s)")

    # Spawn background thread for this session
    t = threading.Thread(
        target=alarm_thread, args=(label, fire_at, alarms), daemon=True
    )
    t.start()
    print("  Alarm is running. Keep this terminal open, or use 'alarm wait'.")


def cmd_list(args) -> None:
    alarms = load_alarms()
    if not alarms:
        print("No alarms set.")
        return
    now = datetime.now().astimezone()
    print(f"\n{'NAME':<20} {'FIRES AT':<20} {'IN'}")
    print("-" * 52)
    for label, iso in sorted(alarms.items(), key=lambda x: x[1]):
        fire_at = datetime.fromisoformat(iso)
        delta = fire_at - now
        if delta.total_seconds() < 0:
            eta = "overdue"
        else:
            m = int(delta.total_seconds() // 60)
            eta = f"{m // 60}h {m % 60}m" if m >= 60 else f"{m}m"
        print(f"{label:<20} {fire_at.strftime('%H:%M on %d %b'):<20} {eta}")
    print()


def cmd_cancel(args) -> None:
    alarms = load_alarms()
    label = args.label
    if label not in alarms:
        print(f"No alarm named '{label}' found.")
        cmd_list(args)
        return
    del alarms[label]
    save_alarms(alarms)
    print(f"✓ Alarm '{label}' cancelled.")


def cmd_wait(args) -> None:
    """
    Load all persisted alarms and block until all have fired.
    Useful for running alarm.py in a dedicated terminal.
    """
    alarms = load_alarms()
    if not alarms:
        print("No alarms to wait for.")
        return

    threads = []
    now = datetime.now().astimezone()
    for label, iso in alarms.items():
        fire_at = datetime.fromisoformat(iso)
        if fire_at > now:
            t = threading.Thread(
                target=alarm_thread, args=(label, fire_at, alarms), daemon=False
            )
            t.start()
            threads.append(t)
        else:
            print(f"Skipping overdue alarm '{label}'.")

    if threads:
        print(f"Waiting for {len(threads)} alarm(s). Press Ctrl+C to exit.")
        try:
            for t in threads:
                t.join()
        except KeyboardInterrupt:
            print("\nStopped waiting. Alarms remain saved.")


def cmd_clear(args) -> None:
    save_alarms({})
    print("✓ All alarms cleared.")


# ── Entry point ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        prog="alarm",
        description="A minimal CLI alarm clock. Alarms persist in ~/.alarms.json.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  alarm set standup "9:30am"
  alarm set deploy  "in 45 minutes"
  alarm set lunch   "13:00"
  alarm list
  alarm cancel standup
  alarm wait          # block this terminal until all alarms fire
  alarm clear         # remove all alarms
        """,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # set
    p_set = sub.add_parser("set", help="Set a new alarm")
    p_set.add_argument("label", help="Name for this alarm (e.g. 'standup')")
    p_set.add_argument("time",  help="When to fire: '9:30am', '14:00', 'in 5 minutes'")
    p_set.set_defaults(func=cmd_set)

    # list
    p_list = sub.add_parser("list", help="List all pending alarms")
    p_list.set_defaults(func=cmd_list)

    # cancel
    p_cancel = sub.add_parser("cancel", help="Cancel an alarm by name")
    p_cancel.add_argument("label", help="Name of the alarm to cancel")
    p_cancel.set_defaults(func=cmd_cancel)

    # wait
    p_wait = sub.add_parser("wait", help="Block until all alarms fire (run in a dedicated terminal)")
    p_wait.set_defaults(func=cmd_wait)

    # clear
    p_clear = sub.add_parser("clear", help="Remove all alarms")
    p_clear.set_defaults(func=cmd_clear)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

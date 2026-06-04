# alarm — CLI Alarm Clock

A minimal, production-quality CLI alarm clock written in Python.  
Built as a 30-minute engineering exercise for Better (Bettrhq).

---

## Design decisions

Before writing any code, I used AI to refine the requirements and make explicit scoping choices:

**What counts as "done" for an alarm clock CLI?**  
A useful alarm clock needs: set, list, cancel, and actually fire. Persistence across terminal sessions is essential — an alarm that vanishes when you close the tab is useless.

**Scope I committed to (and why):**

| Decision | Choice | Reasoning |
|---|---|---|
| Multiple alarms? | Yes | Single-alarm is a toy; named alarms are immediately useful |
| Persistence? | Yes — `~/.alarms.json` | Core to real-world use; JSON keeps it human-readable and debuggable |
| Sound? | Terminal bell + `playsound` fallback | Bell works everywhere with zero deps; `playsound` is an optional upgrade |
| Snooze / recurring? | Excluded | Out of scope for 30 min; clean extension point exists |
| Time formats? | `9:30am`, `14:00`, `in 5 minutes` | Cover the three most natural ways a person describes time |

**What I deliberately left out:**  
Snooze, recurring alarms, timezone flags, and a config file. These are natural next steps but would dilute focus in a 30-minute build.

---

## Usage

```bash
# Set an alarm
python alarm.py set standup "9:30am"
python alarm.py set lunch   "13:00"
python alarm.py set deploy  "in 45 minutes"

# List all pending alarms
python alarm.py list

# Cancel by name
python alarm.py cancel standup

# Block this terminal until all alarms fire
python alarm.py wait

# Remove everything
python alarm.py clear
```

**Two-terminal workflow (recommended):**
```bash
# Terminal 1 — set your alarms
python alarm.py set standup "9:30am"
python alarm.py set lunch "13:00"

# Terminal 2 — leave this running to catch them
python alarm.py wait
```

Or use `set` + keep that terminal open — each `set` command spawns a background thread for the current session.

---

## Installation

```bash
# No dependencies required for core functionality
python alarm.py --help

# Optional: real audio playback (falls back to terminal bell without it)
pip install playsound
```

Requires Python 3.9+ (uses `zoneinfo`, f-strings, `argparse`).

---

## How it works

```
alarm set standup "9:30am"
        │
        ├─ parse_time()       human time string → datetime (with tomorrow rollover)
        │
        ├─ load/save_alarms() read/write ~/.alarms.json
        │
        └─ alarm_thread()     daemon thread: sleep until fire_at → ring()
                                                                      │
                                                              visual alert + sound
                                                              remove from store
```

**Persistence model:** Alarms are written to `~/.alarms.json` immediately on `set`. This means they survive terminal restarts — use `alarm wait` in a new terminal to re-attach background threads to persisted alarms.

---

## Running tests

```bash
pip install pytest
python -m pytest tests/ -v
```

22 tests covering: time parsing (all formats + edge cases), storage round-trip, corrupt JSON recovery, and CLI command routing. Threading and sound playback are mocked — tests are fast and deterministic.

---

## Project structure

```
alarmclock/
├── alarm.py          # entire application (~200 lines)
├── tests/
│   └── test_alarm.py # 22 unit tests
└── README.md
```

---

## What I'd add next

- `--snooze N` flag on the ring output (5-minute default)
- Recurring alarms: `alarm set standup "9:30am" --repeat weekdays`  
- `--timezone` flag for travel / remote team use
- Config file for default sound path
- `alarm.py` as an installable script via `pyproject.toml`

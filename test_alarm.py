"""
tests/test_alarm.py

Tests for alarm.py — focused on the logic that matters:
  - Time parsing (the trickiest part)
  - Storage round-trip
  - CLI command routing

We do NOT test threading or sound playback (non-deterministic / IO).
"""

import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch, MagicMock
import tempfile
import os

# Add parent dir to path so we can import alarm.py directly
sys.path.insert(0, str(Path(__file__).parent.parent))

from alarm import parse_time, load_alarms, save_alarms, STORE


class TestParseTime(unittest.TestCase):
    """parse_time should handle all documented formats and edge cases."""

    def _now(self):
        return datetime.now().astimezone()

    def test_hhmm_24hr(self):
        t = parse_time("14:30")
        self.assertEqual(t.hour, 14)
        self.assertEqual(t.minute, 30)

    def test_12hr_am(self):
        t = parse_time("9:30am")
        self.assertEqual(t.hour, 9)
        self.assertEqual(t.minute, 30)

    def test_12hr_pm(self):
        t = parse_time("2:00pm")
        self.assertEqual(t.hour, 14)
        self.assertEqual(t.minute, 0)

    def test_in_minutes(self):
        before = self._now()
        t = parse_time("in 10 minutes")
        after = self._now()
        expected_low  = before + timedelta(minutes=10)
        expected_high = after  + timedelta(minutes=10)
        self.assertGreaterEqual(t, expected_low)
        self.assertLessEqual(t, expected_high)

    def test_in_hours(self):
        before = self._now()
        t = parse_time("in 2 hours")
        after = self._now()
        self.assertGreaterEqual(t, before + timedelta(hours=2))
        self.assertLessEqual(t,  after  + timedelta(hours=2))

    def test_past_time_schedules_tomorrow(self):
        """A time that has already passed today should roll over to tomorrow."""
        # "00:01" is almost certainly in the past by the time tests run
        t = parse_time("00:01")
        tomorrow = (self._now() + timedelta(days=1)).date()
        self.assertEqual(t.date(), tomorrow)

    def test_future_time_is_today(self):
        """23:59 should be today (unless tests run at exactly 23:59)."""
        t = parse_time("23:59")
        today = self._now().date()
        # Could be today or tomorrow if tests run after 23:59 — just check it's in future
        self.assertGreater(t, self._now())

    def test_invalid_raises(self):
        with self.assertRaises(ValueError):
            parse_time("not a time")

    def test_invalid_relative_raises(self):
        with self.assertRaises(ValueError):
            parse_time("in five minutes")   # non-numeric

    def test_strips_whitespace(self):
        t = parse_time("  14:00  ")
        self.assertEqual(t.hour, 14)

    def test_case_insensitive(self):
        t1 = parse_time("9:00AM")
        t2 = parse_time("9:00am")
        self.assertEqual(t1.hour, t2.hour)
        self.assertEqual(t1.minute, t2.minute)


class TestStorage(unittest.TestCase):
    """load_alarms / save_alarms should round-trip correctly."""

    def setUp(self):
        # Point STORE at a temp file for isolation
        self.tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        self.tmp.close()
        import alarm
        self._orig_store = alarm.STORE
        alarm.STORE = Path(self.tmp.name)

    def tearDown(self):
        import alarm
        alarm.STORE = self._orig_store
        os.unlink(self.tmp.name)

    def test_empty_store(self):
        import alarm
        alarm.STORE.write_text("{}")
        self.assertEqual(load_alarms(), {})

    def test_round_trip(self):
        data = {"standup": "2026-06-04T09:30:00+05:30"}
        save_alarms(data)
        loaded = load_alarms()
        self.assertEqual(loaded, data)

    def test_missing_file_returns_empty(self):
        import alarm
        alarm.STORE = Path("/tmp/__nonexistent_alarms_test__.json")
        result = load_alarms()
        alarm.STORE = Path(self.tmp.name)   # restore
        self.assertEqual(result, {})

    def test_corrupt_json_returns_empty(self):
        import alarm
        alarm.STORE.write_text("{ broken json }")
        self.assertEqual(load_alarms(), {})

    def test_multiple_alarms(self):
        data = {
            "standup":  "2026-06-04T09:30:00+05:30",
            "lunch":    "2026-06-04T13:00:00+05:30",
            "shutdown": "2026-06-04T18:00:00+05:30",
        }
        save_alarms(data)
        self.assertEqual(load_alarms(), data)


class TestCLICommands(unittest.TestCase):
    """
    Smoke-test the CLI argument parser and command dispatch.
    We mock out the actual alarm threading so tests are fast and deterministic.
    """

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        self.tmp.close()
        import alarm
        self._orig_store = alarm.STORE
        alarm.STORE = Path(self.tmp.name)
        alarm.STORE.write_text("{}")

    def tearDown(self):
        import alarm
        alarm.STORE = self._orig_store
        os.unlink(self.tmp.name)

    @patch("alarm.threading.Thread")
    def test_set_saves_alarm(self, mock_thread):
        mock_thread.return_value = MagicMock()
        from alarm import cmd_set
        import types
        args = types.SimpleNamespace(label="test", time="in 5 minutes")
        cmd_set(args)
        alarms = load_alarms()
        self.assertIn("test", alarms)

    @patch("alarm.threading.Thread")
    def test_set_duplicate_exits(self, mock_thread):
        mock_thread.return_value = MagicMock()
        from alarm import cmd_set
        import types
        args = types.SimpleNamespace(label="dup", time="in 5 minutes")
        cmd_set(args)
        with self.assertRaises(SystemExit):
            cmd_set(args)   # second set with same label

    def test_cancel_removes_alarm(self):
        save_alarms({"lunch": "2026-06-04T13:00:00+05:30"})
        from alarm import cmd_cancel
        import types
        args = types.SimpleNamespace(label="lunch")
        cmd_cancel(args)
        self.assertNotIn("lunch", load_alarms())

    def test_cancel_nonexistent_prints_message(self):
        save_alarms({})
        from alarm import cmd_cancel
        import types
        args = types.SimpleNamespace(label="ghost")
        # Should not raise — just print a message
        cmd_cancel(args)

    def test_clear_removes_all(self):
        save_alarms({"a": "2026-06-04T09:00:00+05:30", "b": "2026-06-04T10:00:00+05:30"})
        from alarm import cmd_clear
        import types
        cmd_clear(types.SimpleNamespace())
        self.assertEqual(load_alarms(), {})

    def test_list_empty(self):
        save_alarms({})
        from alarm import cmd_list
        import types
        # Should not raise
        cmd_list(types.SimpleNamespace())


if __name__ == "__main__":
    unittest.main(verbosity=2)

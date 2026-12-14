import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from bridge import run, timestamp


class BridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "demo"
        run(self.root, "init")
        run(self.root, "submit", "doc", "writer", text="draft", now=0)

    def step(self, action, at=1, member="writer", attempt=1, text=None):
        return run(self.root, action, "doc", member, attempt, text, now=at)

    def test_review(self):
        self.step("claim")
        self.step("finish", text="draft ready")
        self.assertEqual(self.step("check", 999), [])
        self.assertEqual(self.step("accept")["status"], "done")
        self.assertRaises(ValueError, self.step, "retry", 999)

    def test_reject(self):
        self.step("claim")
        self.step("finish", text="draft ready")
        self.step("reject", text="missing tests")
        self.assertEqual(self.step("retry")["run_id"], 2)

    def test_race(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("bridge.py")),
               str(self.root), "claim", "doc", "writer", "1"]
        workers = [subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                   for _ in range(4)]
        for worker in workers:
            worker.communicate(timeout=10)
        self.assertEqual(sorted(w.returncode for w in workers), [0, 2, 2, 2])

    def test_outbox(self):
        self.step("claim")
        self.step("beat", 60)
        self.assertEqual(self.step("check", 659), [])
        self.assertEqual(self.step("check", 660), self.step("check", 661))
        files = list((self.root / "outbox").glob("*.json"))
        self.assertEqual(len(files), 1)
        self.assertEqual(json.loads(files[0].read_text())["kind"], "stall")

    def test_recovery(self):
        self.step("claim")
        self.assertRaises(ValueError, self.step, "retry", 600)
        self.step("retry", 601, "backup")
        self.step("claim", 602, "backup", 2)
        self.assertRaises(ValueError, self.step, "finish", 603, text="late")
        self.step("fail", 604, "backup", 2, "offline")
        self.assertEqual(self.step("retry", 605, "writer", 2)["run_id"], 3)

    def test_guardrails(self):
        self.assertRaises(FileExistsError, run, self.root, "init")
        self.assertRaises(ValueError, self.step, "claim", member="other")
        self.assertRaises(ValueError, self.step, "submit", text="duplicate")
        self.assertRaises(ValueError, self.step, "finish")
        self.assertRaises(ValueError, timestamp, "2026-01-01T00:00:00")
        self.step("claim")
        self.assertRaises(ValueError, self.step, "check", 0)

    def test_failed_save(self):
        with patch("bridge.os.replace", side_effect=OSError):
            self.assertRaises(OSError, self.step, "claim")
        self.assertEqual(self.step("list")[0]["status"], "queued")

    def test_unreadable(self):
        with patch("pathlib.Path.read_text", side_effect=PermissionError):
            self.assertRaises(PermissionError, self.step, "check")
        self.assertFalse((self.root / "outbox").exists())

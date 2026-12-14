"""SYN-WORLD-01 aggregate report: counts match the manifest and no identifying value leaks."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
import session_report  # noqa: E402
import world_demo  # noqa: E402


class SessionReportTests(unittest.TestCase):
    def test_report_on_synthetic_session(self):
        with tempfile.TemporaryDirectory() as temp:
            path = world_demo.record(Path(temp) / "home")
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(session_report.main([str(path)]), 0)
            text = out.getvalue()
            data = json.loads(text)
            manifest = json.loads(Path(path).read_bytes())
        self.assertEqual(data["status"], "complete")
        self.assertEqual(data["frames"], manifest["summary"]["frames"])
        self.assertEqual(sum(k["tracks"] for k in data["kinds"].values()), manifest["summary"]["tracks"])
        self.assertEqual(sum(data["events_by_code"].values()), manifest["summary"]["events"])
        self.assertEqual(data["breaks"], {"loading": 1, "stop": 1})
        self.assertNotIn("player", data["kinds"])
        # The hero loses its health reading once: unknown is a share, not a zero health value.
        self.assertLess(data["kinds"]["ally"]["known_state_share"]["hp"], 1.0)
        for forbidden in (manifest["session"], temp, "name_ref\": 9", "-1000"):
            self.assertNotIn(forbidden, text)

    def test_damaged_input_is_refused_without_details(self):
        with tempfile.TemporaryDirectory() as temp:
            bad = Path(temp) / ("0" * 64 + ".json")
            bad.write_bytes(b"{}")
            err = io.StringIO()
            from contextlib import redirect_stderr
            with redirect_stderr(err):
                self.assertEqual(session_report.main([str(bad)]), 2)
            self.assertNotIn(temp, err.getvalue())


if __name__ == "__main__":
    unittest.main()

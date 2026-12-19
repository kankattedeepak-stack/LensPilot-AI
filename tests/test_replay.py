"""Replay a downloaded result without trusting it as an instruction."""
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import replay_challenge as replay


class ReplayTests(unittest.TestCase):
    def test_import_accepts_presets_and_rejects_unsanitized_data(self):
        for scenario, expected in replay.EXPECTED.items():
            body = dict(version=1, scenario=scenario, expected=expected)
            self.assertEqual(replay.parse_case(json.dumps(body).encode()), (scenario, expected))
        for extra in ({"scenario": "unknown"}, {"version": True}, {"quote_id": "unsafe"},
                      {"text": "arbitrary"}, {"expected": dict(expected, profile={})}):
            with self.assertRaises(ValueError):
                replay.parse_case(json.dumps(dict(body, **extra)).encode())
        with self.assertRaises(ValueError):
            replay.parse_case(b'{"version":1,"version":1}')
        with self.assertRaises(ValueError):
            replay.parse_case(b" " * 8193)

    def test_cli_reads_comparison_and_detects_modified_expected_result(self):
        for days, code in ((2, 0), (8, 1)):
            expected = dict(replay.EXPECTED["reroute"], eta_days=days)
            saved = json.dumps(dict(version=1, scenario="reroute", expected=expected))
            out = StringIO()
            with patch.object(Path, "open", autospec=True, side_effect=self.reader(saved)), redirect_stdout(out):
                self.assertEqual(replay.main(["download.json"]), code)
            report = json.loads(out.getvalue())
            self.assertEqual(report["results"][0]["actual"]["eta_days"], 2)
            self.assertEqual("eta_days" in report["results"][0]["differences"], bool(code))
            self.assertNotIn("quote_id", out.getvalue())

    @staticmethod
    def reader(saved, source=Path.open):
        def read(path, *args, **kwargs):
            if path == Path("download.json"):
                return BytesIO(saved.encode())
            return source(path, *args, **kwargs)
        return read

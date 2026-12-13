#!/usr/bin/env python3
"""Unit tests for the zero-Minis ChatGPT -> Gemini -> GitHub workflow CLI."""

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge_media
import workflow_cli


class TestWorkflowCli(unittest.TestCase):
    def _sample(self):
        return {
            "schema_version": 1,
            "repository": "alice/my-project",
            "task_id": "demo-task-01",
            "attempt": 1,
            "goal": "Create a hello world helper.",
            "base_branch": "main",
            "allowed_write_paths": ["src/hello.py"],
            "acceptance": ["python3 -m py_compile src/hello.py passes"],
        }

    def test_validate_and_prompt(self):
        v = workflow_cli.validate_contract_dict(self._sample())
        self.assertEqual(v["repository"], "alice/my-project")
        self.assertEqual(v["job_branch"], "gpt-gemini/jobs/demo-task-01")
        prompt = workflow_cli.build_dispatch_prompt(v)
        self.assertIn(v["task_marker"], prompt)
        self.assertIn("alice/my-project", prompt)

    def test_reject_invalid_repo_and_forbidden_paths(self):
        bad = self._sample()
        bad["repository"] = "not-a-repo"
        with self.assertRaises(workflow_cli.ValidationError):
            workflow_cli.validate_contract_dict(bad)

        bad2 = self._sample()
        bad2["allowed_write_paths"] = [".github/workflows/ci.yml"]
        with self.assertRaises(workflow_cli.ValidationError):
            workflow_cli.validate_contract_dict(bad2)

    def test_reject_duplicate_json_keys(self):
        with self.assertRaises(workflow_cli.ValidationError):
            workflow_cli.loads_strict_json('{"a": 1, "a": 2}')

    def test_verify_result_and_media_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            img = tmp_path / "sample.png"
            raw_bytes = b"\x89PNG\r\n\x1a\n" + b"0123456789abcdef" * 1024
            img.write_bytes(raw_bytes)

            packed = bridge_media.pack_files([img], tmp_path / "out")
            self.assertEqual(len(packed["archives"]), 1)
            reconstructed = bytearray()
            for arc in packed["archives"]:
                with zipfile.ZipFile(arc, "r") as zf:
                    reconstructed.extend(zf.read("payload"))
            self.assertEqual(bytes(reconstructed), raw_bytes)
            digest = hashlib.sha256(raw_bytes).hexdigest()

            contract = self._sample()
            contract["attachments"] = packed["attachments"]
            v = workflow_cli.validate_contract_dict(contract)

            good_result = {
                "task_id": "demo-task-01",
                "attempt": 1,
                "contract_sha256": v["contract_sha256"],
                "status": "completed",
                "summary": "Done",
                "artifacts": ["src/hello.py"],
                "tests": ["ok"],
                "attachment_receipts": [digest],
            }
            out = workflow_cli.verify_result_dict(good_result, v)
            self.assertTrue(out["ok"])
            self.assertFalse(out["accepted"])

            bad_result = dict(good_result, commit_sha="a" * 40)
            with self.assertRaises(workflow_cli.ValidationError):
                workflow_cli.verify_result_dict(bad_result, v)


if __name__ == "__main__":
    unittest.main()

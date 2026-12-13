#!/usr/bin/env python3
"""Fail-closed ChatGPT -> Gemini Web Agent -> GitHub workflow CLI.

Zero external dependencies (Python 3 standard library only). Works in ChatGPT
Code Interpreter or any local terminal without Minis dependencies.

Subcommands:
  validate       Validate a task contract JSON and compute canonical hash/marker.
  prompt         Build the exact dispatch prompt for Gemini / Antigravity.
  pack-media     Losslessly chunk original images/videos into <=8 MiB ZIP resources.
  verify-result  Validate a returned result.json against the task contract.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import bridge_media

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
RESERVED_TASK_IDS = {"main", "master", "head"}
FORBIDDEN_PATH_SEGMENTS = {
    ".git", ".github", ".gitlab", ".gitmodules", ".ssh", ".aws", ".gnupg",
    "workflow", "workflows", "secret", "secrets",
}
FORBIDDEN_FILENAMES = {
    ".env", ".npmrc", ".pypirc", ".netrc", "id_rsa", "id_ed25519", "credentials.json",
}
FORBIDDEN_SUFFIXES = (".pem", ".key", ".p12", ".pfx")
ALLOWED_CONTRACT_KEYS = {
    "schema_version", "repository", "task_id", "attempt", "goal",
    "base_branch", "job_branch", "branch", "allowed_write_paths",
    "acceptance", "notes", "context_files", "attachments",
}
ALLOWED_RESULT_STATUSES = {"completed", "blocked"}
FORBIDDEN_RESULT_SHA_KEYS = {"commit", "commit_sha", "head_sha", "sha"}


class ValidationError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def loads_strict_json(raw_text: str) -> Any:
    """Parse JSON while rejecting duplicate keys."""
    def _no_dupes(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        obj: Dict[str, Any] = {}
        for k, v in pairs:
            if k in obj:
                raise ValidationError("duplicate_json_key", f"Duplicate JSON key: {k}")
            obj[k] = v
        return obj

    try:
        return json.loads(raw_text, object_pairs_hook=_no_dupes)
    except ValidationError:
        raise
    except json.JSONDecodeError as exc:
        raise ValidationError("invalid_json", f"Invalid JSON: {exc}") from exc


def validate_repository(repo: Any) -> str:
    if not isinstance(repo, str) or not REPO_RE.match(repo) or ".." in repo:
        raise ValidationError(
            "invalid_repository",
            "repository must be 'owner/repo' (set in task.json, --repo, or GEMINI_BRIDGE_REPO).",
        )
    owner, name = repo.split("/", 1)
    if owner in (".", "..") or name in (".", ".."):
        raise ValidationError("invalid_repository", f"Invalid repository identifier: {repo}")
    return repo


def validate_task_id(task_id: Any) -> str:
    if not isinstance(task_id, str) or not TASK_ID_RE.match(task_id) or task_id.lower() in RESERVED_TASK_IDS:
        raise ValidationError("invalid_task_id", "task_id must match [A-Za-z0-9][A-Za-z0-9_-]{0,63} and not be reserved.")
    return task_id


def validate_attempt(attempt: Any) -> int:
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1 or attempt > 99:
        raise ValidationError("invalid_attempt", "attempt must be an integer between 1 and 99.")
    return attempt


def validate_branch_name(branch: Any, field: str) -> str:
    if not isinstance(branch, str) or not BRANCH_RE.match(branch) or ".." in branch or branch.endswith("/"):
        raise ValidationError(f"invalid_{field}", f"{field} is not a valid git branch name.")
    return branch


def validate_relative_path(raw_path: Any, *, allow_jobs_prefix: bool) -> str:
    if not isinstance(raw_path, str) or not raw_path.strip() or "\x00" in raw_path:
        raise ValidationError("invalid_path", "Path must be a non-empty relative string.")
    if raw_path.startswith("/") or "\\" in raw_path:
        raise ValidationError("invalid_path", f"Absolute or backslash path rejected: {raw_path}")
    parts = [p for p in raw_path.split("/") if p != ""]
    if not parts or raw_path.endswith("/") or "//" in raw_path:
        raise ValidationError("invalid_path", f"Malformed path: {raw_path}")
    if not allow_jobs_prefix and parts[0].lower() == "jobs":
        raise ValidationError("forbidden_path", f"Path under jobs/ is reserved: {raw_path}")
    for seg in parts:
        if seg in (".", "..") or seg.lower() in FORBIDDEN_PATH_SEGMENTS:
            raise ValidationError("forbidden_path", f"Forbidden path segment '{seg}' in: {raw_path}")
    leaf = parts[-1].lower()
    if leaf in FORBIDDEN_FILENAMES or leaf.endswith(FORBIDDEN_SUFFIXES):
        raise ValidationError("forbidden_path", f"Forbidden filename '{parts[-1]}' in: {raw_path}")
    return "/".join(parts)


def _check_path_collisions(paths: Sequence[str]) -> None:
    lowered = sorted(p.lower() for p in paths)
    for i in range(len(lowered) - 1):
        if lowered[i + 1].startswith(lowered[i] + "/"):
            raise ValidationError("path_prefix_collision", f"File/directory prefix collision: {lowered[i]} vs {lowered[i+1]}")


def validate_contract_dict(raw: Any, *, repo_override: Optional[str] = None) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValidationError("malformed_contract", "Contract must be a JSON object.")
    unknown = sorted(set(raw.keys()) - ALLOWED_CONTRACT_KEYS)
    if unknown:
        raise ValidationError("unknown_contract_fields", f"Unsupported field(s): {', '.join(unknown)}")
    required = ("task_id", "attempt", "goal", "base_branch", "allowed_write_paths", "acceptance")
    missing = [k for k in required if k not in raw]
    if missing:
        raise ValidationError("missing_contract_fields", f"Missing required field(s): {', '.join(missing)}")

    contract_repo = raw.get("repository")
    env_repo = os.environ.get("GEMINI_BRIDGE_REPO", "").strip() or None
    if repo_override and contract_repo and repo_override != contract_repo:
        raise ValidationError(
            "mismatched_repository",
            f"--repo '{repo_override}' does not match contract repository '{contract_repo}'.",
        )
    repo = validate_repository(repo_override or contract_repo or env_repo)

    task_id = validate_task_id(raw["task_id"])
    attempt = validate_attempt(raw["attempt"])

    goal = raw["goal"]
    if not isinstance(goal, str) or not goal.strip() or "\x00" in goal or len(goal) > 16000:
        raise ValidationError("invalid_goal", "goal must be a non-empty string (<= 16000 chars).")

    base_branch = validate_branch_name(raw["base_branch"], "base_branch")
    job_branch = f"gpt-gemini/jobs/{task_id}"
    if base_branch == job_branch:
        raise ValidationError("invalid_base_branch", "base_branch must not equal job_branch.")

    for bf in ("job_branch", "branch"):
        if bf in raw:
            val = raw[bf]
            if not isinstance(val, str) or val in ("main", "master") or val != job_branch:
                raise ValidationError("mismatched_job_branch", f"{bf} must equal '{job_branch}'.")

    raw_paths = raw["allowed_write_paths"]
    if not isinstance(raw_paths, list) or not raw_paths:
        raise ValidationError("invalid_allowed_write_paths", "allowed_write_paths must be a non-empty list.")
    seen_lower = set()
    allowed_write_paths: List[str] = []
    for item in raw_paths:
        cleaned = validate_relative_path(item, allow_jobs_prefix=False)
        if cleaned.lower() in seen_lower:
            raise ValidationError("duplicate_path", f"Duplicate allowed_write_paths entry: {cleaned}")
        seen_lower.add(cleaned.lower())
        allowed_write_paths.append(cleaned)
    _check_path_collisions(allowed_write_paths)

    raw_acc = raw["acceptance"]
    if not isinstance(raw_acc, list) or not raw_acc:
        raise ValidationError("invalid_acceptance", "acceptance must be a non-empty list of strings.")
    acceptance: List[str] = []
    for idx, item in enumerate(raw_acc):
        if not isinstance(item, str) or not item.strip() or "\x00" in item:
            raise ValidationError("invalid_acceptance", f"acceptance[{idx}] must be a non-empty string.")
        acceptance.append(item)

    if "schema_version" in raw and (isinstance(raw["schema_version"], bool) or raw["schema_version"] != 1):
        raise ValidationError("invalid_schema_version", "schema_version must be integer 1.")

    canonical: Dict[str, Any] = {
        "schema_version": 1,
        "repository": repo,
        "task_id": task_id,
        "attempt": attempt,
        "goal": goal,
        "base_branch": base_branch,
        "job_branch": job_branch,
        "allowed_write_paths": sorted(allowed_write_paths),
        "acceptance": acceptance,
    }
    if "attachments" in raw:
        try:
            canonical["attachments"] = bridge_media.validate(raw["attachments"])
        except ValueError as exc:
            raise ValidationError("invalid_attachments", str(exc)) from exc
    if "notes" in raw:
        notes = raw["notes"]
        if not isinstance(notes, str) or "\x00" in notes or len(notes) > 8000:
            raise ValidationError("invalid_notes", "notes must be a string <= 8000 chars.")
        canonical["notes"] = notes
    if "context_files" in raw:
        ctx = raw["context_files"]
        if not isinstance(ctx, list):
            raise ValidationError("invalid_context_files", "context_files must be a list of relative paths.")
        ctx_seen = set()
        ctx_paths: List[str] = []
        for item in ctx:
            cleaned = validate_relative_path(item, allow_jobs_prefix=True)
            if cleaned.lower() in ctx_seen:
                raise ValidationError("duplicate_context_path", f"Duplicate context_files entry: {cleaned}")
            ctx_seen.add(cleaned.lower())
            ctx_paths.append(cleaned)
        canonical["context_files"] = sorted(ctx_paths)

    canonical_json = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    contract_sha256 = sha256_text(canonical_json)
    task_snapshot_path = f"jobs/{task_id}/attempt-{attempt:02d}/task.json"
    result_snapshot_path = f"jobs/{task_id}/attempt-{attempt:02d}/result.json"
    task_marker = f"GPT-GEMINI-TASK:{task_id}:attempt-{attempt:02d}:{contract_sha256[:12]}"

    return {
        "contract": canonical,
        "canonical_json": canonical_json,
        "contract_sha256": contract_sha256,
        "repository": repo,
        "task_id": task_id,
        "attempt": attempt,
        "base_branch": base_branch,
        "job_branch": job_branch,
        "task_snapshot_path": task_snapshot_path,
        "result_snapshot_path": result_snapshot_path,
        "allowed_write_paths": sorted(allowed_write_paths),
        "task_marker": task_marker,
    }


def load_contract(path: str, *, repo_override: Optional[str] = None) -> Dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise ValidationError("contract_not_found", f"Contract file not found: {path}")
    raw = loads_strict_json(p.read_text(encoding="utf-8"))
    return validate_contract_dict(raw, repo_override=repo_override)


def build_dispatch_prompt(validated: Dict[str, Any]) -> str:
    c = validated["contract"]
    lines = [
        f"Task Marker: {validated['task_marker']}",
        f"Repository: {validated['repository']}",
        f"Base Branch: {validated['base_branch']}",
        f"Job Branch: {validated['job_branch']} (NEVER commit to main/master)",
        f"Task Snapshot Path: {validated['task_snapshot_path']}",
        f"Result Manifest Path: {validated['result_snapshot_path']}",
        f"Contract SHA-256: {validated['contract_sha256']}",
        "",
        "## Goal",
        c["goal"],
        "",
        "## Allowed Write Paths (STRICT)",
        *[f"- {p}" for p in validated["allowed_write_paths"]],
        "",
        "## Acceptance Criteria",
        *[f"- {a}" for a in c["acceptance"]],
    ]
    if c.get("context_files"):
        lines += ["", "## Context Files", *[f"- {p}" for p in c["context_files"]]]
    if c.get("notes"):
        lines += ["", "## Notes", c["notes"]]
    if c.get("attachments"):
        lines += [
            "",
            "## Original Media Attachments",
            bridge_media.INSTRUCTIONS,
            json.dumps(c["attachments"], indent=2, ensure_ascii=False),
        ]
    lines += [
        "",
        "## Required Result Manifest Format",
        f"Commit `{validated['result_snapshot_path']}` on branch `{validated['job_branch']}` containing valid JSON:",
        json.dumps(
            {
                "task_id": validated["task_id"],
                "attempt": validated["attempt"],
                "contract_sha256": validated["contract_sha256"],
                "status": "completed | blocked",
                "summary": "Concise summary of work done or blocker encountered",
                "artifacts": validated["allowed_write_paths"],
                "tests": ["Command and observed result"],
                **({"attachment_receipts": ["<measured-sha256-in-order>"]} if c.get("attachments") else {}),
            },
            indent=2,
            ensure_ascii=False,
        ),
        "",
        f"Begin your final reply with `{validated['task_marker']}`.",
    ]
    return "\n".join(lines)


def verify_result_dict(raw_result: Any, validated: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(raw_result, dict):
        raise ValidationError("malformed_result", "result.json must be a JSON object.")
    bad_sha = sorted(FORBIDDEN_RESULT_SHA_KEYS & set(raw_result.keys()))
    if bad_sha:
        raise ValidationError("forbidden_self_sha", f"result.json must not embed self-referential SHA field(s): {', '.join(bad_sha)}")
    if raw_result.get("task_id") != validated["task_id"]:
        raise ValidationError("mismatched_task_id", "result.json task_id does not match contract.")
    if raw_result.get("attempt") != validated["attempt"]:
        raise ValidationError("mismatched_attempt", "result.json attempt does not match contract.")
    if raw_result.get("contract_sha256") != validated["contract_sha256"]:
        raise ValidationError("mismatched_contract_sha256", "result.json contract_sha256 does not match contract.")
    status = raw_result.get("status")
    if status not in ALLOWED_RESULT_STATUSES:
        raise ValidationError("invalid_status", "result.json status must be 'completed' or 'blocked'.")
    summary = raw_result.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise ValidationError("invalid_summary", "result.json summary must be a non-empty string.")

    allowed = set(validated["allowed_write_paths"])
    artifacts = raw_result.get("artifacts", [])
    if not isinstance(artifacts, list):
        raise ValidationError("invalid_artifacts", "result.json artifacts must be a list.")
    if status == "completed" and not artifacts:
        raise ValidationError("empty_artifacts", "Completed result.json must declare at least one artifact.")
    for art in artifacts:
        if not isinstance(art, str) or art not in allowed:
            raise ValidationError("out_of_scope_artifact", f"Artifact '{art}' is not in allowed_write_paths.")

    expected_attachments = validated["contract"].get("attachments")
    if expected_attachments and status == "completed":
        receipts = raw_result.get("attachment_receipts")
        expected_hashes = [a["sha256"] for a in expected_attachments]
        if receipts != expected_hashes:
            raise ValidationError("attachment_receipt_mismatch", "attachment_receipts do not match contract attachments in order.")

    return {
        "ok": True,
        "accepted": False,
        "review_required": True,
        "status": status,
        "task_id": validated["task_id"],
        "attempt": validated["attempt"],
        "artifacts": artifacts,
        "summary": summary,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="workflow_cli.py", description="ChatGPT -> Gemini -> GitHub workflow CLI.")
    sub = p.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Validate a task contract JSON.")
    p_val.add_argument("--contract", required=True)
    p_val.add_argument("--repo", default=None, help="Override/provide owner/repo.")

    p_pr = sub.add_parser("prompt", help="Generate the Gemini dispatch prompt from a task contract.")
    p_pr.add_argument("--contract", required=True)
    p_pr.add_argument("--repo", default=None)

    p_pk = sub.add_parser("pack-media", help="Package original images/videos into <=8 MiB lossless ZIP chunks.")
    p_pk.add_argument("--out-dir", required=True, help="Directory to write bridge-<sha256>-NNN.zip files.")
    p_pk.add_argument("files", nargs="+", help="Original image or video file paths.")

    p_vr = sub.add_parser("verify-result", help="Validate a returned result.json against the contract.")
    p_vr.add_argument("--contract", required=True)
    p_vr.add_argument("--result", required=True)
    p_vr.add_argument("--repo", default=None)

    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "validate":
            v = load_contract(args.contract, repo_override=args.repo)
            print(json.dumps({
                "ok": True,
                "repository": v["repository"],
                "task_id": v["task_id"],
                "attempt": v["attempt"],
                "job_branch": v["job_branch"],
                "task_snapshot_path": v["task_snapshot_path"],
                "result_snapshot_path": v["result_snapshot_path"],
                "contract_sha256": v["contract_sha256"],
                "task_marker": v["task_marker"],
            }, indent=2, ensure_ascii=False))
            return 0
        if args.command == "prompt":
            v = load_contract(args.contract, repo_override=args.repo)
            print(build_dispatch_prompt(v))
            return 0
        if args.command == "pack-media":
            res = bridge_media.pack_files([Path(f) for f in args.files], Path(args.out_dir))
            print(json.dumps({"ok": True, **res}, indent=2, ensure_ascii=False))
            return 0
        if args.command == "verify-result":
            v = load_contract(args.contract, repo_override=args.repo)
            r_path = Path(args.result)
            if not r_path.is_file():
                raise ValidationError("result_not_found", f"Result file not found: {args.result}")
            raw_res = loads_strict_json(r_path.read_text(encoding="utf-8"))
            out = verify_result_dict(raw_res, v)
            print(json.dumps(out, indent=2, ensure_ascii=False))
            return 0
    except (ValidationError, ValueError) as exc:
        code = getattr(exc, "code", "error")
        msg = getattr(exc, "message", str(exc))
        print(json.dumps({"ok": False, "error_code": code, "error": msg}, indent=2, ensure_ascii=False))
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())

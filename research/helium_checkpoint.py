"""Independent external checkpoint adapters for ALFA HELIUM V3 integrity verification.

Local checksums inside a single directory cannot detect a simultaneous rollback
of ``state.json``, ``manifest.json``, and ``transaction.json``. This module
provides an independent checkpoint boundary storing a minimal non-sensitive
witness (``tx_id``, ``cycles``, ``cursor_source``, ``cursor_ts``,
``manifest_sha256``, ``seq``) outside the local ledger directory.

Adapters:
  - ``FileCheckpointStore``: ready-to-use separate external directory/volume
    (0700/0600) with strict schema validation and monotonic transition checks.
  - ``GitHubAppCheckpointAdapter``: INTERFACE CONTRACT / STUB ONLY. Requires
    explicit wiring to ALFA's existing private GitHub App transport
    (``ops/alfa_shadow_transport.py``) and is NOT a ready-to-use live
    integration out of the box.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping, Protocol


class CheckpointError(RuntimeError):
    """Raised when independent checkpoint verification, transition, or I/O fails."""


class CheckpointStore(Protocol):
    def read(self) -> dict[str, Any] | None: ...
    def write(self, witness: Mapping[str, Any]) -> None: ...


def _is_non_neg_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and val >= 0


def validate_witness_schema(witness: Any) -> dict[str, Any]:
    """Validate witness structure and field types strictly (no bools, negative ints, or empty hashes)."""
    if not isinstance(witness, Mapping):
        raise CheckpointError("CHECKPOINT_INVALID_SCHEMA: witness must be a JSON object")
    tx_id = witness.get("tx_id")
    manifest_sha = witness.get("manifest_sha256")
    cycles = witness.get("cycles")
    seq = witness.get("seq")
    cursor_ts = witness.get("cursor_ts")
    cursor_source = witness.get("cursor_source")
    if not isinstance(tx_id, str) or not tx_id:
        raise CheckpointError("CHECKPOINT_INVALID_SCHEMA: missing tx_id")
    if not isinstance(manifest_sha, str) or len(manifest_sha) != 64:
        raise CheckpointError("CHECKPOINT_INVALID_SCHEMA: invalid manifest_sha256")
    if not _is_non_neg_int(cycles):
        raise CheckpointError("CHECKPOINT_INVALID_SCHEMA: invalid cycles")
    if not _is_non_neg_int(seq) or seq < 1:
        raise CheckpointError("CHECKPOINT_INVALID_SCHEMA: seq must be integer >= 1")
    if not _is_non_neg_int(cursor_ts):
        raise CheckpointError("CHECKPOINT_INVALID_SCHEMA: invalid cursor_ts")
    if not isinstance(cursor_source, str) or not cursor_source:
        raise CheckpointError("CHECKPOINT_INVALID_SCHEMA: missing cursor_source")
    return dict(witness)


def build_witness(manifest: Mapping[str, Any], manifest_bytes: bytes, prev_seq: int = 0) -> dict[str, Any]:
    if not _is_non_neg_int(prev_seq):
        raise CheckpointError("CHECKPOINT_INVALID_TRANSITION: prev_seq must be integer >= 0")
    cursor = manifest.get("cursor") or {}
    wit = {
        "version": str(manifest.get("version") or ""),
        "tx_id": str(manifest.get("tx_id") or ""),
        "cycles": int(manifest.get("cycles") or 0),
        "cursor_source": str(cursor.get("source") or ""),
        "cursor_ts": int(cursor.get("ts") or 0),
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "seq": int(prev_seq) + 1,
    }
    return validate_witness_schema(wit)


def verify_witness_transition(
    prev_witness: Mapping[str, Any] | None,
    next_witness: Mapping[str, Any],
) -> None:
    """Enforce strictly monotonic seq, non-decreasing cycles/ts, and no rewrite of an existing cycle."""
    nxt = validate_witness_schema(next_witness)
    if prev_witness is None:
        if nxt["seq"] != 1:
            raise CheckpointError(
                f"CHECKPOINT_INVALID_TRANSITION: initial seq must be 1, got {nxt['seq']}"
            )
        return
    prev = validate_witness_schema(prev_witness)
    if nxt["seq"] != prev["seq"] + 1:
        raise CheckpointError(
            f"CHECKPOINT_NON_MONOTONIC_SEQ: prev seq={prev['seq']} -> next seq={nxt['seq']}"
        )
    if nxt["cycles"] < prev["cycles"]:
        raise CheckpointError(
            f"CHECKPOINT_ROLLBACK_BLOCKED: next cycles={nxt['cycles']} < prev cycles={prev['cycles']}"
        )
    if nxt["cursor_ts"] < prev["cursor_ts"]:
        raise CheckpointError(
            f"CHECKPOINT_NON_MONOTONIC_TS: next cursor_ts={nxt['cursor_ts']} < prev cursor_ts={prev['cursor_ts']}"
        )
    if nxt["cycles"] == prev["cycles"]:
        for key in ("tx_id", "manifest_sha256", "cursor_source", "cursor_ts"):
            if nxt[key] != prev[key]:
                raise CheckpointError(
                    f"CHECKPOINT_CYCLE_MUTATION_BLOCKED: {key} changed at cycles={nxt['cycles']}"
                )


def verify_against_witness(
    manifest: Mapping[str, Any],
    manifest_bytes: bytes,
    witness: Mapping[str, Any] | None,
    *,
    require_present: bool = False,
) -> None:
    """Reject missing (when required), full local rollback, divergence, or tampered checkpoint witness."""
    if witness is None:
        if require_present:
            raise CheckpointError("CHECKPOINT_MISSING_FOR_EXISTING_STATE")
        return
    wit = validate_witness_schema(witness)
    local_cycles = int(manifest.get("cycles") or 0)
    wit_cycles = wit["cycles"]
    if local_cycles < wit_cycles:
        raise CheckpointError(
            f"LOCAL_ROLLBACK_DETECTED: local cycles={local_cycles} < checkpoint cycles={wit_cycles}"
        )
    local_sha = hashlib.sha256(manifest_bytes).hexdigest()
    local_tx = str(manifest.get("tx_id") or "")
    if local_cycles == wit_cycles:
        if local_tx != wit["tx_id"] or local_sha != wit["manifest_sha256"]:
            raise CheckpointError(
                f"CHECKPOINT_MISMATCH: local tx/sha ({local_tx}) != checkpoint ({wit['tx_id']})"
            )


def _write_0600_atomic(path: Path, data: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        tmp = path.with_suffix(path.suffix + ".tmp")
        fd = os.open(str(tmp), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
        os.chmod(path, 0o600)
        dfd = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError as exc:
        raise CheckpointError(f"CHECKPOINT_UNAVAILABLE: write failed ({exc})") from exc


class FileCheckpointStore:
    """External filesystem checkpoint witness (must live outside state_dir)."""

    def __init__(self, path: str | Path, *, forbid_inside: str | Path | None = None) -> None:
        self.path = Path(path).resolve()
        if forbid_inside is not None:
            ledger_root = Path(forbid_inside).resolve()
            try:
                self.path.relative_to(ledger_root)
            except ValueError:
                pass
            else:
                raise CheckpointError(
                    "Independent checkpoint must NOT reside inside the local ledger directory"
                )

    def read(self) -> dict[str, Any] | None:
        try:
            if not self.path.exists():
                return None
            if self.path.is_dir():
                raise CheckpointError("CHECKPOINT_UNAVAILABLE: checkpoint path is a directory")
            raw = self.path.read_text(encoding="utf-8")
        except CheckpointError:
            raise
        except OSError as exc:
            raise CheckpointError(f"CHECKPOINT_UNAVAILABLE: read failed ({exc})") from exc
        try:
            data = json.loads(raw)
        except Exception as exc:
            raise CheckpointError(f"CHECKPOINT_CORRUPTED: {exc}") from exc
        return validate_witness_schema(data)

    def write(self, witness: Mapping[str, Any]) -> None:
        nxt = validate_witness_schema(witness)
        prev = self.read()
        verify_witness_transition(prev, nxt)
        data = (json.dumps(nxt, indent=2, sort_keys=True) + "\n").encode("utf-8")
        _write_0600_atomic(self.path, data)


class GitHubAppCheckpointAdapter:
    """INTERFACE CONTRACT / STUB ONLY for ALFA's private GitHub App witness repo.

    NOT a ready-to-use live integration: contains zero authentication, HTTP, or
    retry logic and never stores tokens. To use in production, wire ``reader``
    and ``writer`` callbacks to ALFA's existing private transport
    (``ops/alfa_shadow_transport.py``).
    """

    INTEGRATION_STATUS = "CONTRACT_STUB_REQUIRES_EXISTING_ALFA_TRANSPORT"

    def __init__(self, repo: str, ref: str, *, reader=None, writer=None) -> None:
        self.repo = repo
        self.ref = ref
        self._reader = reader
        self._writer = writer

    def read(self) -> dict[str, Any] | None:
        if self._reader is None:
            raise CheckpointError("GITHUB_APP_CHECKPOINT_NOT_CONFIGURED")
        data = self._reader(self.repo, self.ref)
        return validate_witness_schema(data) if data is not None else None

    def write(self, witness: Mapping[str, Any]) -> None:
        if self._writer is None:
            raise CheckpointError("GITHUB_APP_CHECKPOINT_NOT_CONFIGURED")
        nxt = validate_witness_schema(witness)
        prev = self.read()
        verify_witness_transition(prev, nxt)
        self._writer(self.repo, self.ref, nxt)

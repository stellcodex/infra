"""Read-only Foundation snapshot inspector. No scheduler, candidate, or AWS API.
Live entrypoint has no arguments and only reads a fixed owner-managed directory.
"""
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time

ROOT = Path("/etc/stellcodex/academy-status-v1")
ACADEMY_COMMIT = "e0d04a0387d4dc273c6528d61f490637f0a09c00"
EXAM_VERSION = "foundation-smoke-v1"
PHASE = "CONTINUATION_AND_MAINTENANCE"
IDS = frozenset(prefix + str(i) for prefix in "pcfsidlm uvar".replace(" ", "") for i in (1, 2))
INTERVAL = 600
MAX_DB = 16 * 1024 * 1024
MAX_JSON = 16 * 1024
MAX_SLOTS = 100_000
MAX_AGE = 600
TIME_BUDGET = 15

class Blocked(Exception):
    def __init__(self, reason):
        self.reason = reason

class Wait(Blocked):
    pass

def require(condition, reason="invalid_evidence"):
    if not condition:
        raise Blocked(reason)

def pairs(items):
    result = {}
    for key, value in items:
        require(key not in result, "duplicate_json_key")
        result[key] = value
    return result

def bad_constant(_):
    raise Blocked("invalid_json")

def obj(raw):
    value = json.loads(raw, object_pairs_hook=pairs, parse_constant=bad_constant)
    require(type(value) is dict)
    return value

def exact(value, keys):
    require(set(value) == set(keys.split()))

def token(x):
    return type(x) is str and 0 < len(x) <= 256 and x.strip() == x

def hexstr(value, size):
    return type(value) is str and re.fullmatch("[0-9a-f]{" + str(size) + "}", value) is not None

def valid_time(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0

def fresh(value, now, threshold):
    return valid_time(value) and 0 <= now - value <= threshold

def stamp(path):
    s = path.stat()
    require(stat.S_ISREG(s.st_mode), "unsafe_file")
    require(s.st_nlink == 1, "unsafe_file")
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)

def protected(path, *, directory=False):
    """Live only: reject all symlink components, non-root owner or group/other writes."""
    for p in (*reversed(path.parents), path):
        s = p.lstat()
        require(not stat.S_ISLNK(s.st_mode), "unsafe_file")
        require(s.st_uid == 0 and not s.st_mode & 0o022, "unsafe_permissions")
        require(stat.S_ISDIR(s.st_mode) if p != path or directory else stat.S_ISREG(s.st_mode), "unsafe_file")
        if p == path:
            require(not s.st_mode & 0o077, "unsafe_permissions")

def read_json(path, secure):
    if secure:
        protected(path)
    before = stamp(path)
    require(before[2] <= MAX_JSON, "evidence_too_large")
    with path.open("rb") as f:
        raw = f.read(MAX_JSON + 1)
    require(len(raw) <= MAX_JSON and stamp(path) == before, "evidence_changed")
    return obj(raw)

def check_deadline(deadline):
    if time.monotonic() >= deadline:
        raise Wait("time_budget")

def hashed(path, expected, deadline, secure, *, limit):
    if secure:
        protected(path)
    before = stamp(path)
    require(0 < before[2] <= limit, "evidence_too_large")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            check_deadline(deadline)
            h.update(block)
    require(stamp(path) == before, "evidence_changed")
    require(h.hexdigest() == expected, "digest_mismatch")
    return before

def no_sidecars(path):
    # immutable=1 is safe ONLY for a standalone, published snapshot, never the live DB.
    for suffix in ("-wal", "-shm", "-journal"):
        require(not os.path.lexists(str(path) + suffix), "snapshot_has_sidecar")

def verify_config(conf):
    exact(conf, "approval_id operator_id target_instance_id source_db_id session_id model_digest exam_version academy_commit canonical_commit state_sha256 preflight_sha256 baseline_sha256 baseline_captured_at")
    require(all(token(conf[k]) for k in ("approval_id", "operator_id", "source_db_id", "session_id", "model_digest")))
    require(type(conf["target_instance_id"]) is str and re.fullmatch(r"i-(?:[0-9a-f]{8}|[0-9a-f]{17})", conf["target_instance_id"]) is not None)
    require(conf["academy_commit"] == ACADEMY_COMMIT and conf["exam_version"] == EXAM_VERSION, "unsupported_foundation")
    require(hexstr(conf["canonical_commit"], 40), "invalid_commit")
    require(all(hexstr(conf[k], 64) for k in ("state_sha256", "preflight_sha256", "baseline_sha256")))
    require(valid_time(conf["baseline_captured_at"]))

def check_gate(root, conf, gate, now, deadline, secure):
    exact(gate, "approval_id operator_id target_instance_id canonical_commit preflight_sha256 preflight_output_sha256 phase v10_closed context_marker preflight_exit checked_at authority exclusive lease_until stop_requested cad_busy interactive_busy telemetry_at")
    require(all(gate[k] == conf[k] for k in ("approval_id", "operator_id", "target_instance_id", "canonical_commit", "preflight_sha256")), "gate_identity_mismatch")
    state = root / "SYSTEM_STATE.json"
    state_stamp = hashed(state, conf["state_sha256"], deadline, secure, limit=MAX_JSON)
    state_value = read_json(state, secure)
    require(stamp(state) == state_stamp, "evidence_changed")
    require(state_value.get("current_phase") == PHASE and state_value.get("completed_phases_locked") is True, "canonical_phase_mismatch")
    require(gate["phase"] == PHASE and gate["v10_closed"] is True, "canonical_phase_mismatch")
    require(gate["context_marker"] == "CONTEXT_OK=1" and type(gate["preflight_exit"]) is int and gate["preflight_exit"] == 0 and fresh(gate["checked_at"], now, MAX_AGE), "context_not_verified")
    transcript = root / "preflight.txt"
    require(hexstr(gate["preflight_output_sha256"], 64), "context_not_verified")
    before = hashed(transcript, gate["preflight_output_sha256"], deadline, secure, limit=MAX_JSON)
    with transcript.open("rb") as f:
        lines = f.read(MAX_JSON + 1).splitlines()
    require(stamp(transcript) == before, "evidence_changed")
    require(lines.count(b"CONTEXT_OK=1") == 1 and not any(line.startswith(b"CONTEXT_FAIL=") for line in lines), "context_not_verified")
    require(gate["authority"] == "Orchestra" and gate["exclusive"] is True and valid_time(gate["lease_until"]) and gate["lease_until"] >= now + TIME_BUDGET and gate["lease_until"] <= now + MAX_AGE, "exclusive_owner_unverified")
    require(type(gate["stop_requested"]) is bool, "invalid_stop_state")
    if gate["stop_requested"]:
        raise Wait("stop_requested")
    require(type(gate["cad_busy"]) is bool and type(gate["interactive_busy"]) is bool and fresh(gate["telemetry_at"], now, 30), "foreground_unknown")
    if gate["cad_busy"] or gate["interactive_busy"]:
        raise Wait("foreground_priority")

def check_snapshot_receipt(receipt, conf, now):
    exact(receipt, "approval_id target_instance_id source_db_id session_id model_digest exam_version academy_commit snapshot_sha256 captured_at method")
    require(all(receipt[k] == conf[k] for k in ("approval_id", "target_instance_id", "source_db_id", "session_id", "model_digest", "exam_version", "academy_commit")), "snapshot_identity_mismatch")
    require(receipt["method"] in ("sqlite-backup", "quiesced-copy"), "inconsistent_snapshot_method")
    require(hexstr(receipt["snapshot_sha256"], 64))
    require(fresh(receipt["captured_at"], now, MAX_AGE), "stale_snapshot")
    require(conf["baseline_captured_at"] <= receipt["captured_at"], "snapshot_regression")

def read_snapshot(path, digest, captured_at, conf, deadline, secure):
    no_sidecars(path)
    before = hashed(path, digest, deadline, secure, limit=MAX_DB)
    # Cannot create a DB or WAL/SHM. Publisher must provide an immutable, coherent copy.
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=0)) as db:
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16384)
        db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA cache_size=-2048")
        require(db.execute("PRAGMA quick_check(1)").fetchone() == ("ok",), "snapshot_corrupt")
        for table, fields in (
            ("foundation_checkpoints", ("session_id", "model_digest", "exam_version", "answers")),
            ("foundation_schedule", ("slot",)),
        ):
            schema = db.execute("SELECT type, sql FROM sqlite_schema WHERE name=?", (table,)).fetchone()
            require(schema is not None and schema[0] == "table" and schema[1].upper().startswith("CREATE TABLE "), "foundation_schema_missing")
            info = db.execute("PRAGMA table_info(" + table + ")").fetchall()
            require(tuple(row[1] for row in info) == fields and info[0][5] == 1, "foundation_schema_mismatch")
        def authorize(action, table, col, *_):
            if action == sqlite3.SQLITE_SELECT:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ and (
                (table == "foundation_checkpoints" and col in {"session_id", "model_digest", "exam_version", "answers"}) or
                (table == "foundation_schedule" and col in {"slot", ""})
            ):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY
        db.set_authorizer(authorize)
        rows = db.execute("SELECT model_digest, exam_version, answers FROM foundation_checkpoints WHERE session_id=?", (conf["session_id"],)).fetchmany(2)
        require(len(rows) == 1, "original_session_missing")
        model, exam, raw = rows[0]
        require(model == conf["model_digest"] and exam == conf["exam_version"], "checkpoint_identity_mismatch")
        require(type(raw) is str and len(raw.encode("utf-8")) <= 8192, "invalid_checkpoint")
        answers = obj(raw)
        require(all(k in IDS and type(v) is str and v in ("A", "B") for k, v in answers.items()), "invalid_checkpoint")
        slots = []
        for (slot,) in db.execute("SELECT slot FROM foundation_schedule ORDER BY slot"):
            check_deadline(deadline)
            require(type(slot) is int and 0 <= slot <= int(captured_at) // INTERVAL and (not slots or slot > slots[-1]), "invalid_schedule")
            require(len(slots) < MAX_SLOTS, "schedule_too_large")
            slots.append(slot)
    no_sidecars(path)
    require(stamp(path) == before, "evidence_changed")
    return answers, slots, before

def linux_resources():
    # Read-only; same threshold as Academy's HostState admission policy.
    with open("/proc/meminfo", encoding="ascii") as f:
        avail = next(int(line.split()[1]) * 1024 for line in f if line.startswith("MemAvailable:"))
    def counters():
        with open("/proc/stat", encoding="ascii") as f:
            values = [int(i) for i in f.readline().split()[1:9]]
        require(len(values) == 8, "resource_unknown")
        return sum(values), values[3] + values[4]
    a, idle_a = counters()
    time.sleep(0.25)
    b, idle_b = counters()
    require(0 <= idle_b - idle_a <= b - a and b > a, "resource_unknown")
    return avail, 100 * (1 - (idle_b - idle_a) / (b - a))

def summary(status, reason, **fields):
    return {"schema": "academy-status-v1", "status": status, "reason": reason,
            "live_training_verified": False, "foundation_certified": False,
            "activation_permitted": False, **fields}

def inspect(root, now, resources, *, secure=False):
    """Purely local read. secure=False is only used by synthetic offline tests."""
    deadline = time.monotonic() + TIME_BUDGET
    try:
        require(valid_time(now))
        if secure:
            protected(root, directory=True)
        conf = read_json(root / "config.json", secure)
        verify_config(conf)
        gate = read_json(root / "gate.json", secure)
        check_gate(root, conf, gate, now, deadline, secure)
        available, cpu = resources()
        require(type(available) is int and available >= 0 and type(cpu) in (int, float) and math.isfinite(cpu) and 0 <= cpu <= 100, "resource_unknown")
        if available < 2 * 1024**3:
            raise Wait("low_memory")
        if cpu >= 60:
            raise Wait("high_cpu")
        receipt = read_json(root / "snapshot.json", secure)
        check_snapshot_receipt(receipt, conf, now)
        previous, old_slots, baseline_stamp = read_snapshot(root / "baseline.sqlite", conf["baseline_sha256"], conf["baseline_captured_at"], conf, deadline, secure)
        current, slots, current_stamp = read_snapshot(root / "current.sqlite", receipt["snapshot_sha256"], receipt["captured_at"], conf, deadline, secure)
        require(all(current.get(k) == v for k, v in previous.items()), "checkpoint_regression")
        require(slots[:len(old_slots)] == old_slots, "schedule_regression")
        # A different publisher generation/stop signal must not produce a positive read.
        require(read_json(root / "config.json", secure) == conf and read_json(root / "gate.json", secure) == gate and read_json(root / "snapshot.json", secure) == receipt, "evidence_changed")
        for name, expected_stamp in (("baseline.sqlite", baseline_stamp), ("current.sqlite", current_stamp)):
            path = root / name
            no_sidecars(path)
            require(stamp(path) == expected_stamp, "evidence_changed")
        hashed(root / "SYSTEM_STATE.json", conf["state_sha256"], deadline, secure, limit=MAX_JSON)
        hashed(root / "preflight.txt", gate["preflight_output_sha256"], deadline, secure, limit=MAX_JSON)
        check_deadline(deadline)
        return summary("snapshot_consistent", "checkpoint_matches_operator_pins",
                       answers_recorded=len(current), answers_previously_recorded=len(previous),
                       question_count=len(IDS), claimed_slots=len(slots),
                       latest_claim_slot=slots[-1] if slots else None,
                       adjacent_claims=len(slots) >= 2 and slots[-1] == slots[-2] + 1,
                       evaluation_evidence="unavailable_in_foundation_schema")
    except Wait as e:
        return summary("waiting", e.reason)
    except Blocked as e:
        return summary("blocked", e.reason)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, RuntimeError, StopIteration, OverflowError, MemoryError):
        return summary("blocked", "unreadable_or_invalid_evidence")

def run_live(root, now, resources):
    """Nonblocking read-descriptor lock, not a replacement for Orchestra coordination."""
    import fcntl  # Linux AWS host only; never imported by Windows offline tests
    try:
        protected(root, directory=True)
        lock_path = root / "probe.lock"
        protected(lock_path)
        before = stamp(lock_path)
        with lock_path.open("rb") as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return summary("waiting", "probe_busy")
            require(stamp(lock_path) == before, "evidence_changed")
            result = inspect(root, now, resources, secure=True)
            require(stamp(lock_path) == before, "evidence_changed")
            return result
    except Blocked as e:
        return summary("blocked", e.reason)
    except (OSError, ValueError, MemoryError):
        return summary("blocked", "lock_unavailable")

def main():
    # No caller-controlled paths, IDs, stdin, environment flags or arbitrary commands.
    if len(sys.argv) != 1 or sys.platform != "linux":
        result = summary("blocked", "unsupported_entrypoint")
    else:
        try:
            result = run_live(ROOT, time.time(), linux_resources)
        except Exception:
            # Never emit local paths, identities or traceback to a remote command log.
            result = summary("blocked", "unexpected_verifier_error")
    print(json.dumps(result, separators=(",", ":"), allow_nan=False))
    return {"snapshot_consistent": 0, "waiting": 3, "blocked": 2}[result["status"]]

if __name__ == "__main__":
    raise SystemExit(main())

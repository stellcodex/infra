import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import academy_status as a

NOW = 1_800_001_200
SLOT = NOW // 600
SESSION = "private-session-test"
MODEL = "private-model-test"
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

class StatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = {"current_phase": a.PHASE, "completed_phases_locked": True}
        self.write("SYSTEM_STATE.json", self.state)
        self.db("baseline.sqlite", {"p1": "A"}, [SLOT-2])
        self.db("current.sqlite", {"p1": "A", "p2": "B"}, [SLOT-2, SLOT-1, SLOT])
        self.conf = {
            "approval_id": "approved-test", "operator_id": "operator-test",
            "target_instance_id": "i-00000000000000000", "source_db_id": "source-test",
            "session_id": SESSION, "model_digest": MODEL, "exam_version": a.EXAM_VERSION,
            "academy_commit": a.ACADEMY_COMMIT, "canonical_commit": "1"*40,
            "state_sha256": sha(self.root/"SYSTEM_STATE.json"), "preflight_sha256": "2"*64,
            "baseline_sha256": sha(self.root/"baseline.sqlite"), "baseline_captured_at": NOW-1000,
        }
        self.gate = {k:self.conf[k] for k in ("approval_id", "operator_id", "target_instance_id", "canonical_commit", "preflight_sha256")}
        (self.root/"preflight.txt").write_bytes(b"reviewed synthetic fixture\nCONTEXT_OK=1\n")
        self.gate.update(preflight_output_sha256=sha(self.root/"preflight.txt"),phase=a.PHASE, v10_closed=True, context_marker="CONTEXT_OK=1",
                         preflight_exit=0, checked_at=NOW-30, authority="Orchestra",
                         exclusive=True, lease_until=NOW+100, stop_requested=False,
                         cad_busy=False, interactive_busy=False, telemetry_at=NOW-1)
        self.receipt = {k:self.conf[k] for k in ("approval_id", "target_instance_id", "source_db_id", "session_id", "model_digest", "exam_version", "academy_commit")}
        self.receipt.update(snapshot_sha256=sha(self.root/"current.sqlite"), captured_at=NOW, method="sqlite-backup")
        self.publish()
    def write(self, name, value):
        (self.root/name).write_text(json.dumps(value), encoding="utf-8")
    def publish(self):
        self.write("config.json",self.conf)
        self.write("gate.json",self.gate)
        self.write("snapshot.json",self.receipt)
    def db(self, name, answers, slots, session=SESSION, model=MODEL, exam=a.EXAM_VERSION, raw=None):
        p = self.root/name
        if p.exists():
            p.unlink()
        with sqlite3.connect(p) as db:
            db.execute("CREATE TABLE foundation_checkpoints (session_id TEXT PRIMARY KEY, model_digest TEXT NOT NULL, exam_version TEXT NOT NULL, answers TEXT NOT NULL)")
            db.execute("CREATE TABLE foundation_schedule (slot INTEGER PRIMARY KEY)")
            db.execute("INSERT INTO foundation_checkpoints VALUES (?,?,?,?)",(session,model,exam,json.dumps(answers) if raw is None else raw))
            db.executemany("INSERT INTO foundation_schedule VALUES (?)",[(s,) for s in slots])
        db.close()
    def update(self, *args, **kwargs):
        self.db("current.sqlite",*args,**kwargs)
        self.receipt["snapshot_sha256"] = sha(self.root/"current.sqlite")
        self.publish()
    def status(self, resources=lambda:(3*1024**3, 10)):
        out=a.inspect(self.root, NOW, resources)
        self.assertIs(out["live_training_verified"],False)
        self.assertIs(out["foundation_certified"],False)
        self.assertIs(out["activation_permitted"],False)
        self.assertNotIn(SESSION,json.dumps(out))
        self.assertNotIn(MODEL,json.dumps(out))
        return out
    def reason(self, message):
        self.assertEqual(self.status()["reason"],message)
    def test_preservation_and_two_claims_are_not_results(self):
        files = {p.name:sha(p) for p in self.root.iterdir()}
        r=self.status()
        self.assertEqual(r["status"],"snapshot_consistent")
        self.assertEqual(r["answers_recorded"],2)
        self.assertEqual(r["answers_previously_recorded"],1)
        self.assertTrue(r["adjacent_claims"])
        self.assertEqual(r["evaluation_evidence"],"unavailable_in_foundation_schema")
        self.assertEqual(r,self.status())  # reopen without reset / duplicate work
        self.assertEqual(files,{p.name:sha(p) for p in self.root.iterdir()})
    def test_missing_context_despite_env(self):
        (self.root/"gate.json").unlink()
        with mock.patch.dict(os.environ,{"CONTEXT_OK":"1"}):
            self.assertEqual(self.status()["status"],"blocked")
    def test_phase_conflict(self):
        self.write("SYSTEM_STATE.json", {"current_phase":"SELF_LEARNING_ACTIVE","completed_phases_locked":True})
        self.conf["state_sha256"]=sha(self.root/"SYSTEM_STATE.json")
        self.publish()
        self.reason("canonical_phase_mismatch")
    def test_context_invalid_stale_or_unbound(self):
        original=self.gate.copy()
        for k,v,reason in [("context_marker","CONTEXT_OK=0","context_not_verified"),
                            ("preflight_exit",1,"context_not_verified"),
                            ("preflight_exit",False,"context_not_verified"),
                            ("checked_at",NOW-601,"context_not_verified"),
                            ("checked_at",NOW+1,"context_not_verified"),
                            ("canonical_commit","f"*40,"gate_identity_mismatch"),
                            ("preflight_sha256","f"*64,"gate_identity_mismatch")]:
            with self.subTest(k=k,v=v):
                self.gate=original.copy(); self.gate[k]=v; self.publish(); self.reason(reason)
    def test_context_raw_transcript_required_and_checked(self):
        p=self.root/"preflight.txt"
        for raw in (b"CONTEXT_OK=1\nCONTEXT_FAIL=1\n",b"CONTEXT_OK=1\nCONTEXT_OK=1\n",b"not a marker CONTEXT_OK=1\n"):
            p.write_bytes(raw)
            self.gate["preflight_output_sha256"]=sha(p); self.publish()
            self.reason("context_not_verified")
        p.unlink()
        self.assertEqual(self.status()["status"],"blocked")
    def test_context_transcript_hash(self):
        (self.root/"preflight.txt").write_bytes(b"CONTEXT_OK=1\nother")
        self.reason("digest_mismatch")
    def test_lease_and_collision(self):
        for k,v in [("exclusive",False),("authority","another-agent"),("lease_until",NOW+1)]:
            original=self.gate.copy(); self.gate[k]=v; self.publish()
            self.reason("exclusive_owner_unverified")
            self.gate=original
    def test_stop_foreground_and_stale_telemetry(self):
        for k,v,why in [("stop_requested",True,"stop_requested"),("cad_busy",True,"foreground_priority"),
                        ("interactive_busy",True,"foreground_priority"),("telemetry_at",NOW-31,"foreground_unknown")]:
            original=self.gate.copy(); self.gate[k]=v; self.publish()
            self.reason(why); self.gate=original
    def test_resource_limits(self):
        for resources,why in [(lambda:(2*1024**3-1,10),"low_memory"),(lambda:(3*1024**3,60),"high_cpu"),
                              (lambda:(True,10),"resource_unknown"),(lambda:(3*1024**3,float("nan")),"resource_unknown")]:
            self.assertEqual(self.status(resources)["reason"],why)
    def test_invalid_clock(self):
        self.assertEqual(a.inspect(self.root,float("nan"),lambda:None)["status"],"blocked")
    def test_missing_original_does_not_create(self):
        self.update({"p1":"A"},[SLOT-2],session="different")
        self.reason("original_session_missing")
    def test_model_or_exam_changed(self):
        for kw in ({"model":"new-model"},{"exam":"foundation-v2"}):
            self.update({"p1":"A"},[SLOT-2],**kw)
            self.reason("checkpoint_identity_mismatch")
    def test_lost_or_changed_answers(self):
        for answers in ({},{"p1":"B"}):
            self.update(answers,[SLOT-2,SLOT-1])
            self.reason("checkpoint_regression")
    def test_rolled_back_claims(self):
        self.update({"p1":"A"},[SLOT-1,SLOT])
        self.reason("schedule_regression")
    def test_claim_in_future(self):
        self.update({"p1":"A"},[SLOT-2,SLOT+1])
        self.reason("invalid_schedule")
    def test_claim_gap_not_adjacency(self):
        self.update({"p1":"A"},[SLOT-2,SLOT])
        self.assertFalse(self.status()["adjacent_claims"])
    def test_duplicate_or_unknown_answers(self):
        for raw,reason in [('{"p1":"A","p1":"A"}',"duplicate_json_key"),('{"x1":"A"}',"invalid_checkpoint"),('{"p1":true}',"invalid_checkpoint")]:
            self.update({},[SLOT-2],raw=raw)
            self.reason(reason)
    def test_wrong_snapshot_identity_or_method(self):
        for k,v,why in [("source_db_id","another-db","snapshot_identity_mismatch"),("target_instance_id","i-11111111","snapshot_identity_mismatch"),
                        ("method","live-file-copy","inconsistent_snapshot_method"),("captured_at",NOW-601,"stale_snapshot")]:
            original=self.receipt.copy(); self.receipt[k]=v; self.publish()
            self.reason(why); self.receipt=original
    def test_bad_digest(self):
        self.receipt["snapshot_sha256"]="f"*64; self.publish()
        self.reason("digest_mismatch")
    def test_sidecars_never_touched(self):
        for suffix in ("-wal","-shm","-journal"):
            p=self.root/("current.sqlite"+suffix); p.write_bytes(b"do not touch")
            self.reason("snapshot_has_sidecar")
            self.assertEqual(p.read_bytes(),b"do not touch"); p.unlink()
    def test_missing_snapshot_never_created(self):
        p=self.root/"current.sqlite"; p.unlink()
        self.assertEqual(self.status()["status"],"blocked")
        self.assertFalse(p.exists())
    def test_malformed_snapshot(self):
        p=self.root/"current.sqlite"; p.write_bytes(b"not a db")
        self.receipt["snapshot_sha256"]=sha(p); self.publish()
        self.assertEqual(self.status()["status"],"blocked")
    def test_coordinator_db_is_not_foundation(self):
        p=self.root/"current.sqlite"; p.unlink()
        db=sqlite3.connect(p); db.execute("CREATE TABLE jobs (slot INTEGER PRIMARY KEY, topic TEXT, status TEXT, evidence TEXT)"); db.close()
        self.receipt["snapshot_sha256"]=sha(p); self.publish()
        self.reason("foundation_schema_missing")
    def test_change_during_read(self):
        original=a.read_snapshot
        def changed(*args,**kwargs):
            result=original(*args,**kwargs)
            if args[0].name=="current.sqlite":
                self.gate["stop_requested"]=True; self.publish()
            return result
        with mock.patch.object(a,"read_snapshot",side_effect=changed):
            self.reason("evidence_changed")
    def test_bounded_database_size(self):
        with mock.patch.object(a,"MAX_DB",32):
            self.reason("evidence_too_large")
    def test_budget(self):
        with mock.patch.object(a,"TIME_BUDGET",0):
            self.assertEqual(self.status()["status"],"waiting")
    def test_entrypoint_rejects_caller_paths(self):
        with mock.patch.object(a,"ROOT",self.root),mock.patch.object(a.sys,"argv",["status","--db","evil"]):
            self.assertEqual(a.main(),2)
    @unittest.skipUnless(sys.platform == "linux", "Linux AWS lock")
    def test_local_probe_lock_does_not_write(self):
        import fcntl
        lock=self.root/"probe.lock"
        lock.write_bytes(b"")
        with mock.patch.object(a,"protected"), lock.open("rb") as held:
            fcntl.flock(held.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertEqual(a.run_live(self.root,NOW,lambda:(3*1024**3,10))["reason"],"probe_busy")
        with mock.patch.object(a,"protected"):
            result=a.run_live(self.root,NOW,lambda:(3*1024**3,10))
        self.assertEqual(result["status"],"snapshot_consistent")
        self.assertEqual(lock.read_bytes(),b"")
    @unittest.skipUnless(sys.platform == "linux", "Linux file permissions")
    def test_protected_rejects_symlink_and_nonroot(self):
        import stat
        from types import SimpleNamespace
        target=Path("/etc/stellcodex/academy-status-v1/gate.json")
        def fake_lstat(path):
            return SimpleNamespace(st_uid=0,st_mode=(stat.S_IFLNK|0o700) if path==target else (stat.S_IFDIR|0o700))
        with mock.patch.object(Path,"lstat",fake_lstat), self.assertRaises(a.Blocked) as caught:
            a.protected(target)
        self.assertEqual(caught.exception.reason,"unsafe_file")
        def fake_owner(path):
            return SimpleNamespace(st_uid=1000 if path==target else 0, st_mode=(stat.S_IFREG|0o600) if path==target else (stat.S_IFDIR|0o700))
        with mock.patch.object(Path,"lstat",fake_owner), self.assertRaises(a.Blocked) as caught:
            a.protected(target)
        self.assertEqual(caught.exception.reason,"unsafe_permissions")
    def test_hardlink_rejected(self):
        if not hasattr(os,"link"):
            self.skipTest("hard links not supported")
        try:
            os.link(self.root/"baseline.sqlite",self.root/"alias")
        except OSError as exc:
            self.skipTest(str(exc))
        self.reason("unsafe_file")
    def test_slot_cap(self):
        with mock.patch.object(a,"MAX_SLOTS",2):
            self.reason("schedule_too_large")
    def test_large_schedule_under_bound(self):
        self.update({"p1":"A"},[SLOT-2,SLOT-1,SLOT])
        # Realistic history limit: baseline is a prefix of a long historical fixture.
        slots=list(range(SLOT-99_999,SLOT+1))
        self.db("baseline.sqlite",{"p1":"A"},slots[:50_000])
        self.conf["baseline_sha256"]=sha(self.root/"baseline.sqlite")
        self.update({"p1":"A","p2":"B"},slots)
        self.assertEqual(self.status()["claimed_slots"],100_000)
    def test_false_certification_even_full_answer_set(self):
        self.update({k:"A" for k in a.IDS},[SLOT-2,SLOT-1,SLOT])
        self.assertEqual(self.status()["answers_recorded"],24)

if __name__=="__main__":
    unittest.main()

"""Opt-in offline exact upstream contract test. No model calls or production files."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest

import test_academy_status as fixtures
from test_academy_status import NOW, SLOT, SESSION, MODEL, sha, a

SOURCE=os.environ.get("ACADEMY_SOURCE")
@unittest.skipUnless(SOURCE, "Set ACADEMY_SOURCE to reviewed e0d04a0 checkout")
class FoundationContractTest(unittest.TestCase):
    def test_actual_service_pause_reopen_and_next_slot(self):
        sys.path.insert(0,str(Path(SOURCE).resolve()))
        self.addCleanup(lambda:sys.path.pop(0))
        from academy_runner.foundation_service import service_tick
        from academy_runner.foundation_exam import CASES, EXAM_VERSION
        from runtime_app.academy_resources import HostState
        self.assertEqual(a.IDS,{row[0] for row in CASES})
        self.assertEqual(a.EXAM_VERSION,EXAM_VERSION)
        fixture=fixtures.StatusTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        def snapshot(source, output):
            output.unlink()
            with sqlite3.connect(source) as src, sqlite3.connect(output) as dst:
                src.backup(dst)
            src.close(); dst.close()
        path=fixture.root/"upstream.sqlite"
        db=sqlite3.connect(path)
        calls=[]
        def fake_candidate(prompt):
            calls.append(prompt)
            return json.dumps({q["id"]:"A" for q in json.loads(prompt)["questions"]})
        def host():
            # After first category, simulate foreground work / low available memory.
            return HostState(3*1024**3 if not calls else 1,10,False,False,0)
        initial=service_tick(db,(SLOT-1)*600,SESSION,MODEL,fake_candidate,host,lambda:True)
        self.assertEqual(initial["result"]["status"],"paused")
        self.assertEqual(len(calls),1)
        db.close()
        snapshot(path,fixture.root/"baseline.sqlite")
        fixture.conf["baseline_sha256"]=sha(fixture.root/"baseline.sqlite")
        fixture.conf["baseline_captured_at"]=(SLOT-1)*600
        db=sqlite3.connect(path)
        same=service_tick(db,(SLOT-1)*600+1,SESSION,MODEL,fake_candidate,lambda:HostState(3*1024**3,10,False,False,0),lambda:True)
        self.assertEqual(same["status"],"waiting")
        self.assertEqual(len(calls),1)
        stop=service_tick(db,NOW,SESSION,MODEL,fake_candidate,lambda:HostState(3*1024**3,10,False,False,0),lambda:False)
        self.assertEqual(stop["status"],"disabled")
        done=service_tick(db,NOW,SESSION,MODEL,fake_candidate,lambda:HostState(3*1024**3,10,False,False,0),lambda:True)
        self.assertEqual(done["result"]["status"],"smoke_finished")
        self.assertEqual(len(calls),12)  # 11 new batches, original batch not repeated
        db.close()
        snapshot(path,fixture.root/"current.sqlite")
        fixture.receipt["snapshot_sha256"]=sha(fixture.root/"current.sqlite")
        fixture.publish()
        original=sha(path)
        result=fixture.status()
        self.assertEqual(result["status"],"snapshot_consistent")
        self.assertEqual(result["answers_previously_recorded"],2)
        self.assertEqual(result["answers_recorded"],24)
        self.assertEqual(result["claimed_slots"],2)
        self.assertTrue(result["adjacent_claims"])
        self.assertFalse(result["live_training_verified"])
        self.assertEqual(sha(path),original)

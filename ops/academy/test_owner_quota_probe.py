import json
import unittest
import owner_quota_probe as p
def make(**change):
    row={"model":"qwen4-max","type":"text","remaining":990000,"total":1000000,"usagePercent":1,"remainingPercent":99,"usageBand":"low","expires":"2027-03-25","autoStop":True}
    row.update(change)
    return json.dumps({"items":[row],"pagination":{"page":1,"total":1,"hasMore":False}}).encode()
class ProbeTests(unittest.TestCase):
    def test_read_is_never_training_authorization(self):
        q=p.parse(make());self.assertEqual(q["remaining"],990000);self.assertFalse(q["trainingAuthorized"]);self.assertEqual(q["status"],"OBSERVED_UNBOUND")
    def test_autostop_off(self): self.assertFalse(p.parse(make(autoStop=False))["freeQuotaOnly"])
    def test_exhausted(self): self.assertFalse(p.parse(make(remaining=0,usageBand="exhausted"))["validQuota"])
    def test_wrong_model(self):
        with self.assertRaises(p.Blocked):p.parse(make(model="qwen-plus"))
    def test_invalid_amount(self):
        for x in [-1,True,1000001]:
            with self.assertRaises(p.Blocked):p.parse(make(remaining=x))
    def test_partial(self):
        d=json.loads(make());d["pagination"]["hasMore"]=True
        with self.assertRaises(p.Blocked):p.parse(json.dumps(d).encode())
    def test_duplicate(self):
        with self.assertRaises(p.Blocked):p.parse(b'{"items":[],"items":[]}')
    def test_empty(self):
        with self.assertRaises(p.Blocked):p.parse(b'{}')
    def test_no_model_call(self):
        with self.assertRaises(p.Blocked):p.read(["chat","--model","qwen4-max"])
if __name__=="__main__":unittest.main(verbosity=2)

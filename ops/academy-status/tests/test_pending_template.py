import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import unittest

try:
    import yaml
except ImportError:
    yaml=None

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(yaml, "Optional offline static template test requires PyYAML")
class PendingTemplateTests(unittest.TestCase):
    def setUp(self):
        class Loader(yaml.SafeLoader):
            pass
        for tag in ("!Ref","!Sub","!GetAtt","!Equals"):
            Loader.add_constructor(tag,lambda l,n:l.construct_sequence(n) if isinstance(n,yaml.SequenceNode) else l.construct_scalar(n))
        self.cfn=yaml.load((ROOT/"academy-ssm-status.yml.pending").read_text(),Loader=Loader)
        self.resources=self.cfn["Resources"]
    def test_separate_fixed_resources(self):
        self.assertEqual(set(self.resources),{"AcademyStatusDocument","AcademyStatusDispatchRole"})
        for value in self.resources.values():
            self.assertEqual(value["Condition"],"InStockholm")
        self.assertEqual(self.cfn["Conditions"]["InStockholm"],["AWS::Region","eu-north-1"])
        doc=self.resources["AcademyStatusDocument"]["Properties"]
        self.assertEqual(doc["Name"],"Stellcodex-Stockholm-AcademyStatus-v1")
        content=doc["Content"]
        self.assertNotIn("parameters",content)
        self.assertEqual(len(content["mainSteps"]),1)
        step=content["mainSteps"][0]
        self.assertEqual(step["action"],"aws:runShellScript")
        script=step["inputs"]["runCommand"][0]
        self.assertEqual(step["inputs"]["timeoutSeconds"],"25")
        self.assertIn(hashlib.sha256((ROOT/"academy_status.py").read_bytes()).hexdigest(),script)
        self.assertIn("ulimit -v 131072",script)
        self.assertIn("exec /usr/bin/python3 -I -B",script)
        self.assertNotIn("{{",script)
        self.assertNotIn("AWS-RunShellScript",script)
        if shutil.which("bash"):
            subprocess.run(["bash","-n"],input=script,text=True,check=True)
    def test_exact_role_no_wild_read(self):
        role=self.resources["AcademyStatusDispatchRole"]["Properties"]
        st=role["Policies"][0]["PolicyDocument"]["Statement"]
        self.assertEqual(len(st),1)
        self.assertEqual(st[0]["Action"],"ssm:SendCommand")
        self.assertEqual(st[0]["Condition"]["StringEquals"],{"aws:RequestedRegion":"eu-north-1"})
        self.assertEqual(st[0]["Resource"],[
            "arn:aws:ec2:eu-north-1:${AWS::AccountId}:instance/${TargetInstanceId}",
            "arn:aws:ssm:eu-north-1:${AWS::AccountId}:document/${AcademyStatusDocument}"])
        trust=role["AssumeRolePolicyDocument"]["Statement"][0]
        self.assertEqual(trust["Action"],"sts:AssumeRoleWithWebIdentity")
        self.assertEqual(trust["Condition"]["StringEquals"],{"token.actions.githubusercontent.com:aud":"sts.amazonaws.com","token.actions.githubusercontent.com:sub":"AcademyOidcSubject"})
        values=self.cfn["Parameters"]["AcademyOidcSubject"]["AllowedValues"]
        self.assertTrue(all(x.endswith(":environment:aws-academy-status") and "*" not in x for x in values))
        self.assertNotIn("GetCommandInvocation",str(role))

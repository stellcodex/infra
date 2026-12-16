import pathlib
import subprocess
import yaml
p=pathlib.Path(__file__).resolve().parents[1]
class CfnLoader(yaml.SafeLoader): pass
for tag in ['!Ref','!Sub','!GetAtt']:
    CfnLoader.add_constructor(tag,lambda l,n: l.construct_scalar(n))
c=yaml.load((p/'ssm-bootstrap.yml').read_text(),Loader=CfnLoader)
w=yaml.load((p/'aws-ssm-diagnostics.yml.pending').read_text(),Loader=yaml.BaseLoader)
assert set(w['on'])=={'workflow_dispatch','push'}
assert w['on']['push']['branches']==['ops/aws-ssm-bootstrap']
assert w['jobs']['probe']['permissions']=={'id-token':'write'}
r=c['Resources']
assert set(r)=={'InstanceRole','InstanceProfile','ProbeDocument','GitHubProbeRole'}
statements=r['GitHubProbeRole']['Properties']['Policies'][0]['PolicyDocument']['Statement']
assert c['Parameters']['TargetInstanceId']['AllowedPattern'] == '^i-([0-9a-f]{8}|[0-9a-f]{17})$'
assert w['jobs']['probe']['env']['INSTANCE_ID'] == '${{ secrets.AWS_SSM_TARGET_INSTANCE_ID }}'
assert statements[0]['Action']=='ssm:SendCommand'
assert len(statements[0]['Resource'])==2
assert '${TargetInstanceId}' in statements[0]['Resource'][0]
assert statements[1]['Action']=='ssm:GetCommandInvocation'
assert all(s['Condition']['StringEquals']['aws:RequestedRegion']=='eu-north-1' for s in statements)
doc=r['ProbeDocument']['Properties']['Content']
assert 'parameters' not in doc
script=doc['mainSteps'][0]['inputs']['runCommand'][0]
assert subprocess.check_output(['bash','-c',script],text=True)=='STELLCODEX_SSM_OK\n'
subprocess.run(['bash','-n'],input=w['jobs']['probe']['steps'][0]['run'],text=True,check=True)
print('PASS: YAML parsing, static permission and trigger checks, bash syntax, local read-only probe.')

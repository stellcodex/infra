"""Read-only model quota observation, NOT worker authorization. No inference."""
import datetime as dt
import json
import os
import pathlib
import selectors
import subprocess
import time

CLI="/opt/stell-quota-cli/bin/bl"
HOME="/var/lib/stell-quota-cli"
ENV={"HOME":HOME,"PATH":"/usr/bin:/bin","TZ":"UTC","LANG":"C.UTF-8","DO_NOT_TRACK":"1","NO_COLOR":"1"}
ARGS=["benefit","free-tier","--model","qwen4-max","--quota-status","all","--console-region","ap-southeast-1","--console-site","international","--output","json"]
MAX_BYTES=65536
class Blocked(Exception): pass
def read(args):
    if args not in (ARGS, ["--version"]): raise Blocked("COMMAND_NOT_ALLOWED")
    p=subprocess.Popen([CLI,*args],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=ENV,cwd=HOME)
    sel=selectors.DefaultSelector()
    out=bytearray(); err=bytearray()
    end=time.monotonic()+25
    try:
        sel.register(p.stdout,selectors.EVENT_READ,out)
        sel.register(p.stderr,selectors.EVENT_READ,err)
        while sel.get_map():
            remaining=end-time.monotonic()
            if remaining<=0: raise Blocked("CLI_TIMEOUT")
            events=sel.select(remaining)
            for key,_ in events:
                b=os.read(key.fd,4096)
                if not b:sel.unregister(key.fileobj);continue
                key.data.extend(b)
                if len(out)+len(err)>MAX_BYTES:raise Blocked("CLI_OUTPUT_LIMIT")
        if p.wait(timeout=max(0.1,end-time.monotonic()))!=0 or err.strip():
            raise Blocked("CLI_QUERY_FAILED")
        return bytes(out)
    finally:
        sel.close()
        if p.poll() is None:p.kill();p.wait()
        p.stdout.close();p.stderr.close()
def pairs(values):
    d={}
    for k,v in values:
        if k in d:raise Blocked("DUPLICATE_KEY")
        d[k]=v
    return d
def parse(raw):
    root=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda x: (_ for _ in ()).throw(Blocked("NONFINITE_JSON")))
    if type(root)!=dict or set(root)!={"items","pagination"}:raise Blocked("SCHEMA")
    rows,p=root["items"],root["pagination"]
    if type(rows)!=list or len(rows)!=1 or type(p)!=dict or p.get("hasMore") is not False or type(p.get("total")) is not int or p["total"]!=1 or type(p.get("page")) is not int or p["page"]!=1:raise Blocked("NONUNIQUE")
    r=rows[0]
    if type(r)!=dict or set(r)!={"model","type","remaining","total","usagePercent","remainingPercent","usageBand","expires","autoStop"} or r["model"]!="qwen4-max" or r["type"] not in ("text","multimodal","vision"):raise Blocked("MODEL_SCHEMA")
    n,t=r["remaining"],r["total"]
    if type(n)!=int or type(t)!=int or not 0<=n<=t<=2**53-1 or t==0:raise Blocked("AMOUNT")
    if r["usageBand"] not in ("low","medium","high","exhausted",None):raise Blocked("BAND")
    if type(r["autoStop"]) is not bool and r["autoStop"] not in ("unsupported",None):raise Blocked("AUTO_STOP")
    expires=dt.date.fromisoformat(r["expires"])
    if expires.isoformat()!=r["expires"]:raise Blocked("EXPIRY")
    return {"status":"OBSERVED_UNBOUND","model":"qwen4-max","region":"ap-southeast-1","remaining":n,"total":t,"expiryDate":expires.isoformat(),"freeQuotaOnly":r["autoStop"] is True,"validQuota":r["usageBand"] in ("low","medium","high"),"trainingAuthorized":False}
def main():
    try:
        if os.geteuid()==0 or pathlib.Path(HOME).stat().st_uid!=os.geteuid() or pathlib.Path(HOME).stat().st_mode&0o077: raise Blocked("PRIVATE_ACCOUNT_REQUIRED")
        if read(["--version"]).decode().strip()!="bl 2.28.0":raise Blocked("VERSION_MISMATCH")
        print(json.dumps(parse(read(ARGS))))
    except Blocked as e: print(json.dumps({"status":"BLOCKED","reason":str(e),"trainingAuthorized":False}))
    except Exception:print(json.dumps({"status":"BLOCKED","reason":"INVALID_OR_UNAVAILABLE","trainingAuthorized":False}))
if __name__=="__main__":main()

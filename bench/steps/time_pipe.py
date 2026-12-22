import json, subprocess, time, statistics, sys, os
H=os.path.dirname(os.path.abspath(__file__)); R=os.path.join(H,"..","..")
S=os.environ.get("SCULTA","sculta"); B=os.path.abspath(os.environ.get("BOB",os.path.join(R,"bazel-bin","bob")))
P=json.load(open("plan.json")); N=21; out={}
def run(cmd):
    t=time.perf_counter(); r=subprocess.run(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); dt=(time.perf_counter()-t)*1000
    assert r.returncode==0, cmd; return dt
for p,d in P.items():
    files=[f"{p}_{i}.pipe" for i in range(len(d["stages"]))]+[os.path.join(R,"bench","tasks",p+".pipe")]
    for f in files:
        for e in ("forma","bob"): run([S if e=="forma" else B,"eval","--out",f"/tmp/w_{e}.glb",f])
        ts={"forma":[],"bob":[]}
        for k in range(N):
            for e in (("forma","bob") if k%2==0 else ("bob","forma")):
                ts[e].append(run([S if e=="forma" else B,"eval","--out",f"/tmp/w_{e}.glb",f]))
        out[os.path.basename(f)]={e:statistics.median(v) for e,v in ts.items()}
        print(os.path.basename(f), {e:round(v,2) for e,v in out[os.path.basename(f)].items()}, flush=True)
json.dump(out,open("times.json","w"),indent=1)

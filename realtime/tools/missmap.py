# Where are missed reference frames: before the first traced one (start), in gaps, after, or the whole shot.
# Run from the work folder holding runs/<name>/*.json (bench --out) and gt/*.json.
import json,glob,os,sys,numpy as np
run=sys.argv[1]; tol=77

T={'start':0,'mid':0,'end':0,'none':0,'tot':0}
rows=[]
for p in sorted(glob.glob(f'runs/{run}/*.json')):
    n=os.path.basename(p)[:-5]
    gp='/home/claude/fingagolf-trail/realtime/testdata/shot432_gt.json' if n=='432' else f'gt/{n}.json'
    g=json.load(open(gp)); pts={int(k):v for k,v in g['points'].items()}
    d=json.load(open(p)); drawn={s:(x,y) for seg in d['trail'] for s,x,y in seg}
    ks=sorted(pts)
    ok=[k for k in ks if k in drawn and np.hypot(drawn[k][0]-pts[k][0],drawn[k][1]-pts[k][1])<=tol]
    T['tot']+=len(ks)
    if not ok:
        T['none']+=len(ks); rows.append((n,len(ks),len(ks),0,0,'NONE')); continue
    a,b=ok[0],ok[-1]
    st=sum(1 for k in ks if k<a); en=sum(1 for k in ks if k>b); mid=sum(1 for k in ks if a<k<b and k not in ok)
    T['start']+=st;T['end']+=en;T['mid']+=mid
    rows.append((n,len(ks),st,mid,en,''))
for r in rows: print(*r)
print(T)

# Where are wrong drawn points: on frames the reference covers, or before/after it.
# Run from the work folder holding runs/<name>/*.json (bench --out) and gt/*.json.
import json,glob,os,sys,numpy as np
tol=77
for run in sys.argv[1:]:
    tot={}
    for p in glob.glob(f'runs/{run}/*.json'):
        n=os.path.basename(p)[:-5]
        gp='/home/claude/fingagolf-trail/realtime/testdata/shot432_gt.json' if n=='432' else f'gt/{n}.json'
        g=json.load(open(gp)); pts={int(k):v for k,v in g['points'].items()}; ks=sorted(pts); P=np.array([pts[k] for k in ks],float)
        d=json.load(open(p)); drawn={s:(x,y) for seg in d['trail'] for s,x,y in seg}
        for s,(x,y) in drawn.items():
            if ks[0]<=s<=ks[-1]:
                if s in pts:
                    k='in' if np.hypot(x-pts[s][0],y-pts[s][1])>tol else None
                else:
                    k='in-gap' if np.min(np.hypot(P[:,0]-x,P[:,1]-y))>tol else None
            else:
                k=('after' if s>ks[-1] else 'before') if np.min(np.hypot(P[:,0]-x,P[:,1]-y))>tol else None
            if k: tot[k]=tot.get(k,0)+1
        tot['drawn']=tot.get('drawn',0)+len(drawn)
    print(run,tot)

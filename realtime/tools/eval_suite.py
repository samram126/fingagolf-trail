"""Per-clip accuracy against reference paths. A drawn point is WRONG when,
during the reference's time span, it is more than 3% of the frame width
(77 px at 2560) from the ball, or, outside that span, it is that far from
every point of the ball's path. Points outside the span but on the path are
the ball before/after the reference ends and are counted as 'extra'."""
import json,sys,glob,os,numpy as np
run=sys.argv[1]; W=2560; tol=0.03*W
T=dict(flight=0,flight_traced=0,roll=0,roll_traced=0,drawn=0,wrong=0,extra=0)
rows=[]
for p in sorted(glob.glob(f'runs/{run}/*.json')):
    n=os.path.basename(p)[:-5]
    gp='/home/claude/fingagolf-trail/realtime/testdata/shot432_gt.json' if n=='432' else f'gt/{n}.json'
    g=json.load(open(gp)); pts={int(k):v for k,v in g['points'].items()}; kind={int(k):v for k,v in g.get('kind',{}).items()}
    d=json.load(open(p)); drawn={s:(x,y) for seg in d['trail'] for s,x,y in seg}
    ks=sorted(pts); P=np.array([pts[k] for k in ks],float)
    def ref(s):
        if s in pts: return pts[s]
        lo=[k for k in ks if k<s]; hi=[k for k in ks if k>s]
        if not lo or not hi or hi[0]-lo[-1]>3: return None
        a,b=lo[-1],hi[0]; t=(s-a)/(b-a); return [pts[a][0]*(1-t)+pts[b][0]*t, pts[a][1]*(1-t)+pts[b][1]*t]
    wrong=extra=0
    for s,(x,y) in drawn.items():
        r=ref(s)
        if r is None:
            if np.min(np.hypot(P[:,0]-x,P[:,1]-y))>tol: wrong+=1
            else: extra+=1
        elif np.hypot(x-r[0],y-r[1])>tol: wrong+=1
    fl=[k for k in ks if kind.get(k,'flight')=='flight']; ro=[k for k in ks if kind.get(k)=='roll']
    tr=lambda k: k in drawn and k in pts and np.hypot(drawn[k][0]-pts[k][0],drawn[k][1]-pts[k][1])<=tol
    a=sum(map(tr,fl)); b=sum(map(tr,ro))
    first=[k for k in sorted(drawn) if tr(k)]
    lag=(first[0]-ks[0]) if first else None
    rows.append(n)
    print(f"{n}: flight {a}/{len(fl)}  roll {b}/{len(ro)}  drawn {len(drawn)}  wrong {wrong}  extra {extra}  first-on-ball {lag}")
    for k,v in zip(T,[len(fl),a,len(ro),b,len(drawn),wrong,extra]): T[k]+=int(v)
print('TOTAL',T, 'flight %.0f%%'%(100*T['flight_traced']/T['flight']),'roll %.0f%%'%(100*T['roll_traced']/T['roll']),'wrong %.0f%%'%(100*T['wrong']/max(1,T['drawn'])))

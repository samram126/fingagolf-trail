import sys,re,subprocess
G={'dec19':'415 416 417 418 420 422 423 424 425 426 428 429 430 432 433 435 438 440 442','dec11':'421 427 434 436 437 439 441 443 444 445 446','oct36':'295 296 297 298 299 300 301 302 303 304 305 306 307 308 309 310 311 313 314 355 356 357 358 359 360 361 362 363 364 365 366 367 368 369 370 371'}
out=subprocess.run(['python3','eval3.py',sys.argv[1]],capture_output=True,text=True).stdout
T={g:[0]*6 for g in G}
for l in out.splitlines():
    m=re.match(r'(\d+): flight (\d+)/(\d+)  roll (\d+)/(\d+)  drawn (\d+)  wrong (\d+)',l)
    if not m: continue
    for g,ns in G.items():
        if m.group(1) in ns.split(): T[g]=[a+int(b) for a,b in zip(T[g],m.groups()[1:])]
for g,v in T.items(): print(sys.argv[1],g,'flight %d/%d (%.0f%%) roll %d/%d (%.0f%%) wrong %d/%d (%.0f%%)'%(v[0],v[1],100*v[0]/max(1,v[1]),v[2],v[3],100*v[2]/max(1,v[3]),v[5],v[4],100*v[5]/max(1,v[4])))
a=[sum(x) for x in zip(*T.values())]; print(sys.argv[1],'ALL','flight %.0f%% roll %.0f%% wrong %.0f%%'%(100*a[0]/a[1],100*a[2]/a[3],100*a[5]/a[4]))

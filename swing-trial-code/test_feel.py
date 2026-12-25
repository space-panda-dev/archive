import numpy as np, feel
r=np.random.default_rng(1)
def song(bpm=110,drift=0,n=200,at=.5,j=.012,six=False,lag=.01):
    t=[0.]
    for i in range(n): t.append(t[-1]+60/(bpm*(1+drift*i/n)))
    b=np.array(t); on=[]
    for i in range(n):
        g=b[i+1]-b[i]
        for ph,pr in ((0,.9),(at,.7))+(((.25,.35),(.75,.35)) if six else ()):
            if r.random()<pr: on.append(b[i]+ph*g+r.normal(0,j)-lag)
    return b+r.normal(0,.008,len(b)),np.sort(on)
for at in (.5,.55,.6,.667): 
    s=feel.swing(*song(at=at)[::-1]); print(at,{k:round(v,3) for k,v in s.items() if k!='density'})
s=feel.swing(*song(six=True)[::-1]); print('sixteenths',{k:round(v,3) for k,v in s.items() if k!='density'})
for d in (0,.05,-.08):
    s=feel.steadiness(song(drift=d)[0]); print(d,{k:round(v,2) for k,v in s.items() if k not in('t','bpm_curve')})
for name,pat in (('normal',[0,1,0,1]),('half',[0,0,1,0]),('none',[.5]*4)):
    a=np.tile(pat,25)+r.normal(0,.35,100); print(name,feel.backbeat(a)[:,1:].mean(0).round(2))

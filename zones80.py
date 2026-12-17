"""Simulatore indipendente. Prezzi in decimi di pip, orari Unix UTC."""
import json, time, sqlite3, statistics
from collections import deque,defaultdict
from contextlib import closing
from feed69 import connect,SYMS

def install(db):
    db.executescript("""
    create table if not exists zones80(s text,slot integer,payload text,tf integer,primary key(s,slot,tf));
    create table if not exists pulse80(id integer primary key,t real,n integer,ready integer,err text);
    """)

class Zones:
    def __init__(self,db,tf=1):
        self.tf=tf
        self.db=db
        install(db)
        self.recent=defaultdict(lambda:deque(maxlen=22))
        self.live={}
        self.seen={}
        for s,k,v in db.execute('select s,max(slot),payload from zones80 where tf=? group by s',(tf,)):
            self.seen[s]=k
            r=json.loads(v)
            if r['state'] in ('attesa','aperta'):self.live[s]=r

    def save(self,r):
        self.db.execute('insert or replace into zones80 values(?,?,?,?)',(r['s'],r['slot'],json.dumps(r),self.tf))
        if r['state'] in ('attesa','aperta'):self.live[r['s']]=r
        else:self.live.pop(r['s'],None)

    def expire(self,t):
        for r in list(self.live.values()):
            if t-r['last']>(10 if r['state']=='attesa' else 60):
                r.update(state='incompleta',end=t)
                self.save(r)

    def manage(self,r,t,b,a,stamp):
        side=r['side']
        if r['state']=='attesa':
            if stamp<=r['issued']:return
            entry=a if side==1 else b
            risk=side*(entry-r['sl'])
            if risk<=0 or risk<3*(a-b) or risk>3*r['atr'] or not r['lo']<=((a+b)/2)<=r['hi']:
                r.update(state='scartata',end=t)
            else:
                r.update(state='aperta',entry=entry,risk=risk,start=t,last=t,spread=a-b,
                         targets=[entry+side*risk*i for i in range(1,5)])
            self.save(r)
            return
        r['last']=t
        price=b if side==1 else a
        if side*(price-r['stop'])<=0:
            fraction=(4-r['hits'])/4
            r['fills'].append([t,price,fraction,'SL'])
            r['pips']+=fraction*side*(price-r['entry'])/10
            r.update(state='chiusa',end=t)
        else:
            while r['hits']<4 and side*(price-r['targets'][r['hits']])>=0:
                level=r['targets'][r['hits']]
                r['hits']+=1
                r['fills'].append([t,level,.25,'TP'+str(r['hits'])])
                r['pips']+=.25*side*(level-r['entry'])/10
                r['stop']=r['entry']+side*(r['hits']-1)*r['risk']
            if r['hits']==4:r.update(state='chiusa',end=t)
        self.save(r)

    def tick(self,t,s,b,a,stamp,decision=None):
        if not (0<b<=a and 0<=t-stamp<=5):return
        slot=int(t//(60*self.tf))*60*self.tf
        m=(a+b)/2
        q=self.recent[s]
        new=not q or q[-1][0]!=slot
        if new:
            if q and slot-q[-1][0]!=60*self.tf:q.clear()
            q.append([slot,m,m,m,m])
        else:
            q[-1][2]=max(q[-1][2],m)
            q[-1][3]=min(q[-1][3],m)
            q[-1][4]=m
        if decision is None:return
        if s in self.live:
            self.manage(self.live[s],t,b,a,stamp)
            return
        if not new or len(q)<22 or t-slot>15 or self.seen.get(s,0)>=slot:return
        history=list(q)[:-2]
        support=min(v[3] for v in history)
        resistance=max(v[2] for v in history)
        atr=max(1,statistics.mean(max(v[2]-v[3],abs(v[2]-u[4]),abs(v[3]-u[4])) for u,v in zip(history,history[1:])))
        _,o,h,l,c=q[-2]
        if resistance-support<3*atr:return
        if l<=support+.4*atr and c>support and c>o:side,anchor=1,support
        elif h>=resistance-.4*atr and c<resistance and c<o:side,anchor=-1,resistance
        else:return
        lo,hi=sorted([anchor-.4*atr*side,anchor+1.5*atr*side])
        if not lo<=m<=hi:return
        sl=round((min(l,support)-.7*atr) if side==1 else (max(h,resistance)+.7*atr))
        self.seen[s]=slot
        self.save(dict(s=s,tf=self.tf,slot=slot,side=side,state='attesa',issued=decision,last=decision,
            support=support,resistance=resistance,lo=lo,hi=hi,sl=sl,stop=sl,atr=atr,hits=0,pips=0.,fills=[]))

def run80():
    with closing(connect()) as db:
        engines=[Zones(db,k) for k in (1,5)]
        prev=time.time()
        last=0
        for row in db.execute('select * from ticks where t between ? and ? order by t',(prev-6900,prev)):
            for e in engines:e.tick(*row)
        while True:
            try:
                ticks=db.execute('select * from ticks where t>? order by t',(prev,)).fetchall()
                for row in ticks:
                    t=row[0]
                    for e in engines:
                        e.expire(t)
                        e.tick(*row,decision=time.time() if 0<=time.time()-t<=2 else None)
                    prev=t
                    if 0<=t-row[4]<=5:last=t
                now=time.time()
                for e in engines:e.expire(now)
                ready=[sum(len(q)==22 and now-q[-1][0]<60*e.tf+15 for q in e.recent.values()) for e in engines]
                db.execute("insert or replace into pulse80 values(1,?,?,?,'')",(last,*ready))
            except Exception as e:
                db.execute('insert or replace into pulse80 values(1,0,0,0,?)',(type(e).__name__,))
                return
            time.sleep(.65)

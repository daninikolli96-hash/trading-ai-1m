"""Frozen prospective protocol. No broker connection, no orders."""
from contextlib import closing
from datetime import datetime,timezone
from math import sqrt
import time,sqlite3
import numpy as np
from demo69 import connect,setup,total,SYMS
from feed69 import collect

RULES=('Slancio','Rientro','Ripresa','Rottura')
ARMS=[(r,f,h) for r in RULES for f in ('Base','Filtro') for h in (1,3,5)]
WINDOW=1200
GOAL=1000

def init(d):
    d.executescript("""
    create table if not exists scan70(slot integer primary key,observed real,pairs integer,phase integer);
    create table if not exists lock70(id integer primary key check(id=1),arm integer,locked real);
    create table if not exists trials70(
      slot integer,arm integer,phase integer,rule text,profile text,h integer,s text,side integer,
      issued real,strength real,vol real,spread real,status text default 'attesa',
      entry real,bid integer,ask integer,stamp1 integer,exit real,bid2 integer,ask2 integer,stamp2 integer,
      mid real,net real,primary key(slot,arm));
    create index if not exists open70 on trials70(status);
    create table if not exists health70(id integer primary key,t real,error text);
    """)

def candidates(d,slot,t):
    # 21 consecutive prior minute closes, with no interpolation
    book={}
    for rx,s,b,a,stamp in d.execute('select * from ticks where t>=? and t<=? order by t',(slot-1260,t)):
        if 0<=rx-stamp<=10:
            book.setdefault(s,{})[int(rx//60)*60]=(rx,b,a,stamp)
    best={}
    count=0
    hour=datetime.fromtimestamp(slot,timezone.utc).hour
    for s in SYMS:
        u=book.get(s,{})
        if len(u)!=22:continue
        rx,b,a,stamp=u[slot]
        if rx!=t or stamp<slot or t-stamp>5:continue
        x=np.array([(u[k][1]+u[k][2])/20 for k in range(slot-1260,slot,60)])
        vol=float(np.mean(abs(np.diff(x))))
        if vol<.05:continue
        count+=1
        mid=(a+b)/20
        spread=(a-b)/10
        filt=6<=hour<20 and .25<=vol<=4 and spread<=min(2,2*vol)
        short=(mid-x[-4])/vol
        trend=(x[-4]-x[-14])/vol
        z=(mid-x.mean())/max(x.std(),.1)
        edge=(mid-x.max())/vol if mid>x.max() else min(0,(mid-x.min())/vol)
        scores=[short/1.5,-z/1.2,trend/3 if trend*short<0 and abs(short)>=.5 else 0,edge/.25]
        for arm,(rule,profile,h) in enumerate(ARMS):
            if profile=='Filtro' and not filt:continue
            val=float(scores[RULES.index(rule)])
            if abs(val)>=1 and (arm not in best or abs(val)>best[arm][0]):
                best[arm]=(abs(val),s,1 if val>0 else -1,vol,spread)
    return count,best

def settle(d,now):
    rows=d.execute("select rowid,s,side,h,issued,entry,bid,ask from trials70 where status in ('aperta','attesa')").fetchall()
    for i,s,side,h,issued,entry,b,a in rows:
        due=issued if entry is None else entry+60*h
        if now<due:continue
        tick=d.execute("""select t,b,a,stamp from ticks where t between ? and ? and s=?
            and stamp>=? and t-stamp between 0 and 5 order by t limit 1""",(due,min(now,due+8),s,due)).fetchone()
        if not tick:
            if now>due+8:d.execute("update trials70 set status='mancante' where rowid=?",(i,))
        elif entry is None:
            d.execute("update trials70 set status='aperta',entry=?,bid=?,ask=?,stamp1=? where rowid=?",(*tick,i))
        else:
            _,b2,a2,_=tick
            mid=side*(b2+a2-b-a)/20
            net=(b2-a if side>0 else b-a2)/10
            d.execute("update trials70 set status='chiusa',exit=?,bid2=?,ask2=?,stamp2=?,mid=?,net=? where rowid=?",(*tick,mid,net,i))

def stats(d,phase):
    return d.execute("""select arm,count(*),sum(mid>0),sum(mid<0),sum(mid=0),
      sum(status='mancante'),avg(net),sum(status in ('attesa','aperta'))
      from trials70 where phase=? group by arm order by arm""",(phase,)).fetchall()

def choose(summary):
    ranked=[]
    for arm,k,w,l,tie,miss,net,pending in summary:
        n=(w or 0)+(l or 0)
        if pending or n<100 or miss>.1*k:continue
        p=w/n
        z=1.96
        low=(p+z*z/(2*n)-z*sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)
        ranked.append((low,net,-arm))
    return -max(ranked)[2] if len(ranked)>=3 else None

def advance(d,t,clock=time.time):
    settle(d,t)
    slot=int(t//60)*60
    if t-slot>15 or d.execute('select 1 from scan70 where slot=?',(slot,)).fetchone():return
    lock=d.execute('select arm,locked from lock70').fetchone()
    busy={r[0] for r in d.execute("select arm from trials70 where status in ('attesa','aperta')")}
    n=d.execute('select count(*) from scan70 where phase=1').fetchone()[0]
    if not lock and n>=WINDOW and (n-WINDOW)%300==0 and not d.execute('select 1 from scan70 where phase=0 and pairs=?',(n,)).fetchone():
        if busy:return
        winner=choose(stats(d,1))
        if winner is not None:
            d.execute('insert into lock70 values(1,?,?)',(winner,clock()))
            return
        # Continue in fixed blocks if too few eligible arms.
        d.execute('insert into scan70 values(?,?,?,0)',(slot,t,n))
        return
    if lock and (slot<=lock[1] or d.execute('select count(*) from trials70 where phase=2 and mid<>0').fetchone()[0]>=GOAL):return
    count,best=candidates(d,slot,t)
    issued=clock()
    if not count or not 0<=issued-t<=2:return
    phase=2 if lock else 1
    d.execute('insert into scan70 values(?,?,?,?)',(slot,t,count,phase))
    for arm,(strength,s,side,vol,spread) in best.items():
        if arm in busy or (lock and arm!=lock[0]):continue
        d.execute("""insert into trials70(slot,arm,phase,rule,profile,h,s,side,issued,strength,vol,spread)
        values(?,?,?,?,?,?,?,?,?,?,?,?)""",(slot,arm,phase,*ARMS[arm],s,side,issued,strength,vol,spread))

def run():
    with closing(connect()) as d:
        setup(d)
        init(d)
        prev=0
        while True:
            try:
                now=time.time()
                latest=d.execute('select max(t) from ticks').fetchone()[0] or 0
                if latest>prev and 0<=now-latest<2:
                    d.execute('begin immediate')
                    advance(d,latest)
                    d.execute("insert or replace into health70 values(1,?,'')",(now,))
                    d.execute('commit')
                    prev=latest
                if total(d)>=1000 and now-latest>20:
                    if d.execute('select count(*) from trials70 where phase=2 and mid<>0').fetchone()[0]>=GOAL:return
                    def extra(db,t,rows):
                        advance(db,t)
                        db.execute('delete from ticks where t<?',(t-7200,))
                        db.execute("insert or replace into health70 values(1,?,'')",(t,))
                        return db.execute('select count(*) from trials70 where phase=2 and mid<>0').fetchone()[0]>=GOAL
                    collect(callback=extra)
                    return
            except Exception as e:
                if d.in_transaction:d.rollback()
                d.execute('insert or replace into health70 values(1,?,?)',(time.time(),type(e).__name__))
                time.sleep(2)
            time.sleep(.5)

"""Forward-only 5 minute mean reversion. Prices in 0.1 pip. No execution API."""
from contextlib import closing
from datetime import datetime,timezone
import time,threading,statistics as stats
from feed69 import SYMS,connect,collect
GOAL=1000

def install(d):
    d.execute("""create table if not exists test90(
        slot integer primary key,s text,side integer,issued real,z real,vol real,
        support real,resistance real,spread real,status text default 'attesa',
        entry real,bid integer,ask integer,exit real,bid2 integer,ask2 integer,mid real,net real)""")

def session(t):
    dt=datetime.fromtimestamp(t,timezone.utc)
    return dt.weekday()<5 and 6<=dt.hour<19

def signal(x,b,a):
    # Previous 21 closes and the latest quote, all expressed in pips here.
    m=(a+b)/20
    spread=(a-b)/10
    vol=stats.mean(abs(j-i) for i,j in zip(x,x[1:]))
    if not (.25<=vol<=4 and 0<=spread<=min(2,1.5*vol)):return
    lo,hi=min(x),max(x)
    mean=stats.mean(x)
    z=(m-mean)/max(.1,stats.pstdev(x))
    if not 1.2<=abs(z)<=3 or abs(m-mean)<=1.25*spread:return
    side=1 if z<0 else -1
    if side*(x[-1]-x[-11]) < -4*vol:return
    level=lo if side==1 else hi
    if not -.5*vol<=side*(m-level)<=1.5*vol:return
    if side*(m-x[-1])<0:return
    return (abs(z)/(1+spread/vol),side,z,vol,lo,hi,spread)

def settle(d,now):
    row=d.execute("select slot,s,side,issued,entry,bid,ask from test90 where status in ('aperta','attesa')").fetchone()
    if not row:return False
    slot,s,side,issued,entry,b,a=row
    due=entry+300 if entry else issued
    if now<due:return True
    tick=d.execute("""select t,b,a from ticks where s=? and t>? and t<=?
        and stamp>=? and t-stamp between 0 and 5 and a>=b and b>0 order by t limit 1""",
        (s,issued if not entry else entry,min(now,due+8),due)).fetchone()
    if not tick:
        if now<=due+8:return True
        d.execute("update test90 set status='mancante' where slot=?",(slot,))
    elif not entry:
        d.execute("update test90 set status='aperta',entry=?,bid=?,ask=? where slot=?",(*tick,slot))
        return True
    else:
        _,bb,aa=tick
        mid=side*(bb+aa-b-a)/20
        net=(bb-a if side==1 else b-aa)/10
        d.execute("update test90 set status='chiusa',exit=?,bid2=?,ask2=?,mid=?,net=? where slot=?",(*tick,mid,net,slot))
    return False

def step(d,now,clock=time.time):
    busy=settle(d,now)
    if d.execute('select count(*) from test90 where mid<>0').fetchone()[0]>=GOAL:return 'Fine'
    if busy:return 'In corso'
    slot=int(now//60)*60
    if not session(now):return 'Orario'
    if now-slot>15 or d.execute('select 1 from test90 where slot=?',(slot,)).fetchone():return 'WAIT'
    t=d.execute('select max(t) from ticks').fetchone()[0]
    if not t or t<slot or not 0<=now-t<=2:return 'WAIT'
    book={}
    for rx,s,b,a,stamp in d.execute("""select * from ticks where t between ? and ?
        and t-stamp between 0 and 5 and a>=b and b>0 order by t""",(slot-1260,t)):
        if s in SYMS:book.setdefault(s,{})[int(rx//60)*60]=(rx,b,a,stamp)
    picks=[]
    for s,u in book.items():
        if len(u)!=22 or u[slot][0]!=t or u[slot][3]<slot:continue
        x=[sum(u[k][1:3])/20 for k in range(slot-1260,slot,60)]
        pick=signal(x,*u[slot][1:3])
        if pick:picks.append((pick[0],s,*pick[1:]))
    if not picks:return 'WAIT'
    _,s,side,*features=max(picks)
    issued=clock()
    if not 0<=issued-t<=2:return 'WAIT'
    d.execute('insert into test90(slot,s,side,issued,z,vol,support,resistance,spread) values(?,?,?,?,?,?,?,?,?)',
              (slot,s,side,issued,*features))
    return 'In corso'

class Monitor:
    def __init__(self):
        self.pulse=0
        self.error=''
        self.state='Avvio'
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()
    def run(self):
        with closing(connect()) as d:
            install(d)
            while True:
                try:
                    with d:
                        d.execute('begin immediate')
                        state=step(d,time.time())
                    self.pulse=time.time()
                    self.error=''
                    self.state=state
                    if state=='Fine':return
                    # Continue collecting after both legacy feed consumers stop.
                    if d.execute('select count(*) from decisions where mid<>0').fetchone()[0]>=1000 and d.execute('select count(*) from trials70 where phase=2 and mid<>0').fetchone()[0]>=1000:
                        def extra(db,t,rows):
                            db.execute('delete from ticks where t<?',(t-7200,))
                            return True
                        collect(callback=extra)
                        time.sleep(2)
                except Exception as e:
                    self.error=type(e).__name__
                time.sleep(.65)

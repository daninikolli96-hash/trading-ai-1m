"""Prospective simulation only. Times in Unix seconds, prices in tenths of a pip."""
import time,threading,sqlite3
from contextlib import closing
import numpy as np
import pandas as pd
from feed69 import SYMS,collect,connect
from frozen_model import predict

def features(frames,sym):
 read=frames.__getitem__
 d=read(sym)
 dt=d.index
 tm=(dt.asi8//60000000000)
 o=(d.ao+d.bo)/2;c=(d.ac+d.bc)/2; b=d.bo;a=d.ao
 hi=(d.bh+d.ah)/2;lo=(d.bl+d.al)/2
 sp=a-b; sc=d.ac-d.bc
 vol=c.diff().abs().rolling(30).mean().shift().clip(lower=1)
 spread=sc.rolling(30).median().shift().clip(lower=1)
 f=pd.DataFrame(index=dt)
 f['sym']=SYMS.index(sym)
 f['min']=tm%60;f['hour']=dt.hour;f['weekday']=dt.weekday
 f['ny']=dt.tz_convert('America/New_York').hour
 f['sp']=sp;f['spv']=sp/vol;f['sps']=sp/spread;f['spc']=sc.shift()/vol;f['vol']=vol
 f['change']=(sp-sc.shift())/vol
 f['jump']=(o-c.shift())/vol
 f['bidjump']=(b-d.bc.shift())/vol;f['askjump']=(a-d.ac.shift())/vol
 f['r1']=(c.shift()-c.shift(2))/vol
 f['r2']=(c.shift(2)-c.shift(3))/vol
 f['body']=(c-o).shift()/vol
 f['wick']=(hi+lo-c-o).shift()/vol
 f['range']=(hi-lo).shift()/vol
 f['pos']=(c-lo).shift()/((hi-lo).shift().clip(lower=.5))
 f['pspdiff']=(d.ah-d.bh-d.al+d.bl).shift()/vol
 for k in (3,10,30,60):
  f[f'ret{k}']=(c.shift()-c.shift(k+1))/vol
  f[f'z{k}']=(o-c.rolling(k).mean().shift())/c.rolling(k).std().shift().clip(lower=1)
  f[f'v{k}']=c.diff().abs().rolling(k).mean().shift()/vol
  f[f'rs{k}']=c.diff().rolling(k).sum().shift()/c.diff().abs().rolling(k).sum().shift().clip(lower=1)
 f['mom']=(o-o.shift())/vol
 f['tri']=np.nan
 paths={'GBPJPY':('EURJPY','EURGBP','/'),'EURJPY':('EURGBP','GBPJPY','*'),'EURGBP':('EURJPY','GBPJPY','/'),'GBPUSD':('GBPJPY','USDJPY','/'),'AUDUSD':('AUDJPY','USDJPY','/'),'AUDJPY':('AUDUSD','USDJPY','*'),'USDJPY':('GBPJPY','GBPUSD','/')}
 if sym in paths:
  l,r,op=paths[sym]
  if l in frames and r in frames:
   def ref(s):
    v=read(s)
    return ((v.ac+v.bc)/(2000 if s.endswith('JPY') else 200000)).reindex(dt).shift()
   target=(ref(l)*ref(r) if op=='*' else ref(l)/ref(r))*(1000 if sym.endswith('JPY') else 100000)
   f['tri']=(o-target)/vol
 f=f.astype('float32')
 idx=pd.Series(tm,index=dt)
 # Eligibility is based entirely on past continuity. No future spread/volatility filters.
 start=(idx-idx.shift(61)==61)
 f=f[start]
 return f.tail(1)

def bars(db,slot,now):
 df=pd.read_sql_query('select * from ticks where t>=? and t<=? order by t',db,params=(slot-3660,now))
 if df.empty:return {}
 df['minute']=pd.to_datetime(df.t,unit='s',utc=True).dt.floor('min')
 grouped=df.groupby(['s','minute']).agg(bo=('b','first'),bh=('b','max'),bl=('b','min'),bc=('b','last'),
     ao=('a','first'),ah=('a','max'),al=('a','min'),ac=('a','last'))
 return {s:g.droplevel(0) for s,g in grouped.groupby(level=0)}

def pick(frames,fresh):
 names=[s for s in SYMS if s in fresh and s in frames and len(frames[s])==62]
 if not names:return None
 scores=predict(pd.concat([features(frames,s) for s in names]))
 i=np.argmax(abs(scores-.5))
 return names[i],float(scores[i]),len(names)

def setup(db):
 db.executescript('''
 create table if not exists decisions(slot integer primary key,issued real,s text,score real,pairs integer,status text,
 entry real,bid integer,ask integer,exit real,bid2 integer,ask2 integer,mid real,net real);
 create index if not exists status69 on decisions(status);
 ''')
def total(db):
 return db.execute('select count(*) from decisions where mid<>0').fetchone()[0]

def settle(db,now,rows):
 prices={s:(b,a,stamp) for t,s,b,a,stamp in rows if 0<=now-stamp<=5}
 for slot,issued,s,score,status,entry,bid,ask in db.execute("select slot,issued,s,score,status,entry,bid,ask from decisions where status in ('attesa','aperta')").fetchall():
  due=entry+60 if entry else issued
  if now>due+8:
   db.execute("update decisions set status='mancante' where slot=?",(slot,))
  elif now>=due and s in prices:
   b,a,stamp=prices[s]
   if stamp<due:continue
   if entry is None:
    db.execute("update decisions set status='aperta',entry=?,bid=?,ask=? where slot=?",(now,b,a,slot))
   else:
    mid=(b+a-bid-ask)*(1 if score>=.6 else -1)/20
    net=(b-ask if score>=.6 else bid-a)/10
    db.execute("update decisions set status='chiusa',exit=?,bid2=?,ask2=?,mid=?,net=? where slot=?",(now,b,a,mid,net,slot))

def cycle(db,now,rows):
 settle(db,now,rows)
 slot=int(now//60)*60
 if now-slot>9 or db.execute('select 1 from decisions where slot=?',(slot,)).fetchone():return False
 if total(db)>=1000:return True
 db.execute('delete from ticks where t<?',(slot-7200,))
 db.execute('delete from log where t<?',(slot-86400,))
 if db.execute("select 1 from decisions where status in ('attesa','aperta')").fetchone():return False
 fresh={s for t,s,b,a,stamp in rows if 0<=now-stamp<=5 and stamp>=slot}
 if not fresh:return False
 frames=bars(db,slot,now)
 for t,s,b,a,stamp in rows:
  if s in fresh:frames[s].iloc[-1]=[b,b,b,b,a,a,a,a]
 result=pick(frames,fresh)
 if not result:return False
 s,p,n=result
 issued=time.time()
 if issued-now>3 or issued<now:return False
 status='attesa' if p>=.60 or p<=.40 else 'passa'
 db.execute('insert or ignore into decisions(slot,issued,s,score,pairs,status) values(?,?,?,?,?,?)',(slot,issued,s,p,n,status))
 return False

def run69():
 with closing(connect()) as db:
  setup(db)
  if total(db)>=1000:return
 collect(callback=cycle)

if __name__=='__main__':run69()

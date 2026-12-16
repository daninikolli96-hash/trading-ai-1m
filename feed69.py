import sqlite3,time,requests,xml.etree.ElementTree as ET
from pathlib import Path
from email.utils import parsedate_to_datetime
SYMS='GBPUSD AUDUSD USDJPY USDCAD USDCHF NZDUSD EURGBP EURJPY GBPJPY AUDJPY'.split()
DB='data/prova69.sqlite'
def connect():
 Path(DB).parent.mkdir(exist_ok=True,parents=True)
 db=sqlite3.connect(DB,timeout=10,isolation_level=None)
 db.execute('pragma journal_mode=WAL')
 db.execute('create table if not exists ticks(t real,s text,b integer,a integer,stamp integer,primary key(t,s))')
 db.execute('create table if not exists log(t real,info text)')
 return db
def parse(r,t):
 r.raise_for_status()
 if abs(parsedate_to_datetime(r.headers['Date']).timestamp()-t)>10:raise ValueError('Date')
 for v in ET.fromstring(r.content).findall('Rate'):
  s=v.get('Symbol')
  if s not in SYMS:continue
  h,m,z=map(int,v.findtext('Last').split(':'))
  stamp=int(t//86400)*86400+h*3600+m*60+z
  if stamp-t>43200:stamp-=86400
  k=1000 if s.endswith('JPY') else 100000
  b,a=[round(float(v.findtext(n))*k) for n in ('Bid','Ask')]
  if 0<b<=a and -1<=t-stamp<=20:yield t,s,b,a,stamp
def collect(stop=None,callback=None):
 db=connect()
 with requests.Session() as session:
  while not stop or not stop.is_set():
   start=time.time()
   try:
    r=session.get('https://rates.fxcm.com/RatesXML',timeout=6)
    now=time.time()
    rows=list(parse(r,now))
    db.execute('begin')
    db.executemany('insert or ignore into ticks values(?,?,?,?,?)',rows)
    db.execute('commit')
    if callback and callback(db,now,rows):break
   except Exception as e:
    if db.in_transaction:db.rollback()
    db.execute('insert into log values(?,?)',(time.time(),type(e).__name__))
    if getattr(getattr(e,'response',None),'status_code',0) in (403,429):time.sleep(60)
   time.sleep(max(.3,3-time.time()+start))
 db.close()
if __name__=='__main__':collect()

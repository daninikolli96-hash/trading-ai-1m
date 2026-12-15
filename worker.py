"""One process per experiment. No broker or order interface."""
import os
os.environ.setdefault("OMP_NUM_THREADS","1")
import sqlite3
import time
from pathlib import Path
import pandas as pd
import requests
from core import Feed, frozen_gradient, ml_features, make_signal, indicators
from research import validate

DB=os.getenv('FX_DB','data/eurusd.sqlite')+'.rx63'
AGE=3
minute=pd.Timedelta('1min')


def utc():
    return pd.Timestamp.now(tz='UTC')


def database(path):
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=10)
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS ticks(id INTEGER PRIMARY KEY, ts REAL, price REAL, received REAL);
    CREATE INDEX IF NOT EXISTS arrival ON ticks(received);
    CREATE TABLE IF NOT EXISTS decisions(
      slot INTEGER PRIMARY KEY, model TEXT, issued REAL, signal TEXT, reason TEXT,
      score REAL, traditional TEXT, entry REAL, entry_ts REAL, entry_rx REAL,
      due REAL, outcome TEXT, exit REAL, exit_ts REAL, exit_rx REAL);
    CREATE TABLE IF NOT EXISTS health(id INTEGER PRIMARY KEY, updated REAL,status TEXT,connections INTEGER);
    """)
    return db


def valid_stamp(ts,rx):
    # A minute label only identifies the bucket. Never infer network latency.
    return 0 <= rx-ts <= AGE or (ts % 60 == 0 and ts <= rx < ts+60)


def recent(ts,rx,at):
    return valid_stamp(ts,rx) and 0 <= at-rx <= AGE


def settle(db,now):
    for slot,signal,entry,due in db.execute(
            "SELECT slot,signal,entry,due FROM decisions WHERE outcome='Attesa' AND due<=?",(now,)).fetchall():
        q=db.execute("""SELECT price,ts,received FROM ticks WHERE received BETWEEN ? AND ?
          ORDER BY received DESC,id DESC LIMIT 1""",
          (due-AGE,due)).fetchone()
        outcome='Non verificabile'
        if q and recent(q[1],q[2],due):
            outcome='Pari' if q[0]==entry else ('Corretta' if (q[0]>entry)==(signal=='BUY') else 'Errata')
        db.execute('UPDATE decisions SET outcome=?,exit=?,exit_ts=?,exit_rx=? WHERE slot=?',
                   (outcome,*(q or (None,None,None)),slot))


def forecast(events,slot,exp):
    # Only observations available by the boundary. Never revise closed bars.
    rows={}
    for t,p,r in events:
        if not valid_stamp(t.timestamp(),r.timestamp()):
            continue
        t=r
        k=r.floor('min')
        if k>=slot or k<slot-120*minute:
            continue
        a=rows.setdefault(k,[p,p,p,p,t,t,0])
        a[1]=max(a[1],p)
        a[2]=min(a[2],p)
        a[3]=p
        a[6]=max(a[6],(t-a[5]).total_seconds())
        a[5]=t
    bars=[]
    for i in range(1,121):
        k=slot-i*minute
        a=rows.get(k)
        if not a or (a[4]-k).total_seconds()>15 or (k+minute-a[5]).total_seconds()>15 or a[6]>15:
            break
        bars.append([k,*a[:4]])
    if len(bars)<61:
        return None,None,f'Minuti continui {len(bars)}/61'
    raw=pd.DataFrame(bars[::-1],columns=['datetime','open','high','low','close'])
    z,cols=ml_features(raw,False)
    if z.empty or z.datetime.iloc[-1]!=slot-minute:
        return None,None,'Indicatori incompleti'
    p=float(exp['model'].predict_proba(z[exp['cols']].tail(1))[0,1])
    return p,make_signal(indicators(raw).iloc[-1])[0],''


def record(db,slot,exp,score,trad,note,last,now):
    signal='WAIT'
    if not last or not recent(last[0].timestamp(),last[2].timestamp(),now):
        note=' · '.join(filter(None,[note,'Ricezione assente, oltre 3 s o orario incoerente']))
    elif not 0<=now-slot.timestamp()<=5:
        note='Fuori finestra'
    elif score is not None and not note:
        signal='BUY' if score>=.6 else ('SELL' if score<=.4 else 'WAIT')
        if signal=='WAIT':
            note='Soglia non raggiunta'
    quote=(last[1],last[0].timestamp(),last[2].timestamp()) if signal!='WAIT' else (None,)*3
    db.execute("""INSERT OR IGNORE INTO decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,NULL)""",
        (int(slot.timestamp()),'RX63-'+exp['id'],now,signal,note,score,trad,*quote,now+60,
         'Attesa' if signal!='WAIT' else 'WAIT'))


def training(path,key):
    file=Path(str(path)+'.csv')
    if not file.exists():
        response=requests.get('https://api.twelvedata.com/time_series',params=dict(
            symbol='EUR/USD',interval='1min',outputsize=5000,timezone='UTC',apikey=key),timeout=25)
        if not response.ok or 'values' not in response.json():
            raise ValueError('Storico non disponibile')
        d=validate(pd.DataFrame(response.json()['values']))
        d=d[d.datetime+3*minute<=utc()]
        exp=frozen_gradient(d,utc())
        tmp=file.with_suffix('.tmp')
        d.to_csv(tmp,index=False)
        tmp.replace(file)
    return frozen_gradient(validate(pd.read_csv(file,float_precision='round_trip')),utc())


def run(path,key,stop=None):
    db=database(path)
    feed=None
    try:
        exp=training(path,key)
        feed=Feed(key,'EUR/USD')
        previous=None
        last_health=0
        while stop is None or not stop.is_set():
            with feed.lock:
                batch=list(feed.events)
                feed.events.clear()
                status,connections=feed.status,feed.connections
                now=utc()
            slot=now.floor('min')
            with db:
                db.executemany('INSERT INTO ticks(ts,price,received) VALUES(?,?,?)',
                    [(t.timestamp(),p,r.timestamp()) for t,p,r in batch])
                settle(db,now.timestamp())
                if now.timestamp()-last_health>=5:
                    db.execute('REPLACE INTO health VALUES(1,?,?,?)',(now.timestamp(),status,connections))
                    last_health=now.timestamp()
                if previous!=slot:
                    db.execute('DELETE FROM ticks WHERE received<?',(now.timestamp()-7*86400,))
                    # New process starts a fresh warm-up after model construction.
                    records=db.execute('SELECT ts,price,received FROM ticks WHERE received>=? ORDER BY id',
                        (max(exp['created'].ceil('min').timestamp(),slot.timestamp()-7200),)).fetchall()
                    events=[(pd.Timestamp(t,unit='s',tz='UTC'),p,pd.Timestamp(r,unit='s',tz='UTC')) for t,p,r in records]
                    score,trad,note=forecast(events,slot,exp)
                    with feed.lock:
                        last=feed.events[-1] if feed.events else (events[-1] if events else None)
                        issued=utc().timestamp()
                        if not feed.online:
                            note='Disconnesso'
                    record(db,slot,exp,score,trad,note,last,issued)
                    previous=slot
            time.sleep(.25)
    finally:
        if feed:
            feed.close()
        db.close()


if __name__=='__main__':
    try:
        run(DB,os.environ['TWELVE_DATA_API_KEY'])
    except Exception:
        raise SystemExit('Servizio interrotto. Verificare chiave, storico e disco.')

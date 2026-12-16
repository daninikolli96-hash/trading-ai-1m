"""One process per experiment. No broker or order interface."""
import os
os.environ.setdefault("OMP_NUM_THREADS","1")
import sqlite3
from concurrent.futures import ThreadPoolExecutor
import time
from pathlib import Path
import pandas as pd
from shadow67 import install_shadow, advance
from core import Feed, frozen_gradient, ml_features
from research import validate
from ledger66 import AGE, valid_stamp, recent, install, issue, settle_all
from models66 import NAMES, strategies, attach_forest

DB=os.getenv('FX_DB','data/eurusd.sqlite')+'.rx68'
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
    CREATE TABLE IF NOT EXISTS diagnostics(at REAL, cause TEXT);
    CREATE INDEX IF NOT EXISTS log_at ON diagnostics(at);
    CREATE TABLE IF NOT EXISTS progress(slot INTEGER PRIMARY KEY, live INTEGER, history INTEGER, missing INTEGER);
    CREATE TABLE IF NOT EXISTS health(id INTEGER PRIMARY KEY, updated REAL,status TEXT,connections INTEGER);
    """)
    install(db)
    install_shadow(db)
    return db


def settle(db,now):
    settle_all(db, now)
    advance(db,now)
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


def fetch_history(key):
    import requests
    response=requests.get('https://api.twelvedata.com/time_series',params=dict(
        symbol='EUR/USD',interval='1min',outputsize=125,timezone='UTC',apikey=key),timeout=12)
    if not response.ok:
        raise ValueError('HTTP')
    data=validate(pd.DataFrame(response.json()['values']))
    return data,utc()


def merge_history(cache,data,received):
    # Every candidate has a known first availability. Never use provisional bars.
    for row in data.tail(125).itertuples():
        if row.datetime+3*minute<=received:
            cache.setdefault(row.datetime,(received,[row.open,row.high,row.low,row.close]))
    for k in list(cache):
        if k<received-130*minute:
            del cache[k]


def forecast(events,slot,exp,history=None,stats=None,packet=None):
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
    history=history or {}
    bars=[]
    live=rest=missing=0
    for i in range(1,121):
        k=slot-i*minute
        a=rows.get(k)
        if a and (a[4]-k).total_seconds()<=15 and (k+minute-a[5]).total_seconds()<=15 and a[6]<=15:
            prices=a[:4]
            if i<=61:
                live+=1
        elif i>=3 and k in history and k+3*minute<=history[k][0]<=slot:
            prices=history[k][1]
            if i<=61:
                rest+=1
        elif i<=61:
            missing+=1
            continue
        else:
            break
        bars.append([k,*prices])
    if stats is not None:
        stats.update(live=live,history=rest,missing=missing)
    if missing:
        return None,None,f'Indicatori {61-missing}/61 · mancano {missing} minuti validi'
    raw=pd.DataFrame(bars[::-1],columns=['datetime','open','high','low','close'])
    z,cols=ml_features(raw,False)
    if z.empty or z.datetime.iloc[-1]!=slot-minute:
        return None,None,'Indicatori incompleti'
    decisions=strategies(raw,z,exp,slot)
    if packet is not None:
        packet.update(proposals=decisions,vol30=float(z.vol30.iloc[-1]))
    return decisions['gb'][1],decisions['ema'][0],''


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
        (int(slot.timestamp()),'RX68-'+exp['id'],now,signal,note,score,trad,*quote,now+60,
         'Attesa' if signal!='WAIT' else 'WAIT'))


def training(path,key):
    file=Path(str(path)+'.csv')
    if not file.exists():
        # Reuse the original candles when upgrading on the same volume and key.
        old=file.with_name(file.name.replace('rx68-','rx67-',1).replace('.rx68.csv','.rx67.csv'))
        if old!=file and old.is_file():
            seed=validate(pd.read_csv(old,float_precision='round_trip'))
            frozen_gradient(seed,utc())
            temp=file.with_suffix('.tmp')
            temp.write_bytes(old.read_bytes())
            temp.replace(file)
    if not file.exists():
        import requests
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
    raw=validate(pd.read_csv(file,float_precision='round_trip'))
    return attach_forest(frozen_gradient(raw, utc()),raw)


def run(path,key,stop=None):
    # One local reader per key and data directory on Linux, macOS or Windows.
    import hashlib
    folder=Path(path).parent
    folder.mkdir(parents=True,exist_ok=True)
    name=hashlib.sha256(key.strip().encode()).hexdigest()
    with (folder/(name+'.lock')).open('a+b') as lease:
        try:
            if os.name=='nt':
                import msvcrt
                if not lease.tell():
                    lease.write(b'0')
                    lease.flush()
                lease.seek(0)
                msvcrt.locking(lease.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(lease,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as err:
            import errno
            if err.errno in (errno.EACCES,errno.EAGAIN):
                return False
            raise
        collect(path,key.strip(),stop)
        return True


def entry_note(online,prices,note):
    if not online:
        return "Disconnesso"
    if not prices:
        return "Attesa del primo prezzo della connessione"
    return note


def collect(path,key,stop=None):
    db=database(path)
    feed=None
    pool=ThreadPoolExecutor(max_workers=1)
    try:
        exp=training(path,key)
        model='RX68-'+exp['id']
        with db:
            db.execute("INSERT OR IGNORE INTO seeds66 VALUES(?,?,?,?)",
                       (model,exp.get('cutoff',exp['created']).timestamp(),exp.get('n'),'6.8'))
        with db:
            db.execute("INSERT INTO diagnostics VALUES(?,?)",(time.time(),"Avvio simulazione 6.8"))
        history={}
        seed=validate(pd.read_csv(str(path)+'.csv',float_precision='round_trip'))
        merge_history(history,seed,exp['created'])
        pending=None
        last_request=-1000
        feed=Feed(key,'EUR/USD')
        previous=None
        last_health=0
        while stop is None or not stop.is_set():
            with feed.lock:
                logs=list(feed.log)
                feed.log.clear()
                batch=list(feed.events)
                feed.events.clear()
                status,connections=feed.status,feed.connections
                now=utc()
            slot=now.floor('min')
            with db:
                if pending is not None and pending.done():
                    try:
                        merge_history(history,*pending.result())
                        logs.append((now.timestamp(),"Storico ricevuto"))
                    except Exception:
                        logs.append((now.timestamp(),"Recupero storico fallito"))
                    pending=None
                if logs:
                    db.execute("DELETE FROM diagnostics WHERE at<?",(now.timestamp()-31*86400,))
                db.executemany("INSERT INTO diagnostics VALUES(?,?)",logs)
                db.executemany('INSERT INTO ticks(ts,price,received) VALUES(?,?,?)',
                    [(t.timestamp(),p,r.timestamp()) for t,p,r in batch])
                settle(db,now.timestamp())
                if now.timestamp()-last_health>=5:
                    db.execute('REPLACE INTO health VALUES(1,?,?,?)',(now.timestamp(),status,connections))
                    last_health=now.timestamp()
                if previous!=slot:
                    # Keep every accepted tick on disk for later verification.
                    # New process starts a fresh warm-up after model construction.
                    records=db.execute('SELECT ts,price,received FROM ticks WHERE received>=? ORDER BY id',
                        (max(exp['created'].ceil('min').timestamp(),slot.timestamp()-7200),)).fetchall()
                    events=[(pd.Timestamp(t,unit='s',tz='UTC'),p,pd.Timestamp(r,unit='s',tz='UTC')) for t,p,r in records]
                    stats={}
                    packet={}
                    score,trad,note=forecast(events,slot,exp,history,stats,packet)
                    db.execute('INSERT OR IGNORE INTO progress VALUES(?,?,?,?)',
                        (slot.timestamp(),stats['live'],stats['history'],stats['missing']))
                    if stats['missing'] and pending is None and time.monotonic()-last_request>=185:
                        pending=pool.submit(fetch_history,key)
                        last_request=time.monotonic()
                    with feed.lock:
                        last=feed.events[-1] if feed.events else (events[-1] if events else None)
                        issued=utc().timestamp()
                        note=entry_note(feed.online,feed.prices,note)
                        # Save every quote available at issue in the same commit, even if stopped next.
                        arrivals=list(feed.events)
                        feed.events.clear()
                    db.executemany('INSERT INTO ticks(ts,price,received) VALUES(?,?,?)',
                        [(t.timestamp(),p,r.timestamp()) for t,p,r in arrivals])
                    observation=(last[1],last[0].timestamp(),last[2].timestamp()) if last else None
                    proposals=packet.get('proposals',dict.fromkeys(NAMES,('WAIT',None)))
                    issue(db,int(slot.timestamp()),model,issued,observation,proposals,note,stats,packet.get('vol30'))
                    # Keep the 6.5 one-minute CSV format as a control.
                    record(db,slot,exp,score,trad,note,last,issued)
                    previous=slot
            time.sleep(.25)
    finally:
        pool.shutdown(wait=False)
        if feed:
            feed.close()
            with feed.lock:
                tail=list(feed.events)
                logs=list(feed.log)
                now=utc().timestamp()
            with db:
                db.executemany("INSERT INTO diagnostics VALUES(?,?)",logs)
                db.executemany("INSERT INTO ticks(ts,price,received) VALUES(?,?,?)",
                               [(t.timestamp(),p,r.timestamp()) for t,p,r in tail])
                settle(db,now)
                db.execute("INSERT INTO diagnostics VALUES(?,?)",(now,"Fine simulazione 6.8"))
                db.execute("DELETE FROM health")
        db.close()


if __name__=='__main__':
    try:
        run(DB,os.environ['TWELVE_DATA_API_KEY'])
    except Exception:
        raise SystemExit('Servizio interrotto. Verificare chiave, storico e disco.')

"""Verifica riproducibile, in sola lettura. Nessuna connessione, chiave o previsione nuova."""
import csv
import io
import math
import sqlite3
import zipfile
from collections import Counter, defaultdict
from ledger66 import AGE, reject, result

WINDOW = 8
RULES = ('Originale', 'Recupero', 'Dopo 30 s', 'Primo prezzo')
VALID = ('Corretta', 'Errata', 'Pari')
HEAD = ('model','slot','issued','signal','minutes','mode','entry','entry_ts','entry_rx',
        'due','exit','exit_ts','exit_rx','outcome','note','seconds_actual','extra_seconds')
EMPTY = (None, None, None)


def quote(db, at, forward=False):
    """Strictly bounded. Never inspect direction or entry price when choosing a tick."""
    low, high, order = (at, at+WINDOW, 'ASC') if forward else (at-AGE, at, 'DESC')
    cursor = db.execute(f"""SELECT price,ts,received FROM ticks WHERE received BETWEEN ? AND ?
                         ORDER BY received {order},id {order}""", (low, high))
    for tick in cursor:
        if not reject(tick, tick[2] if forward else at):
            return tick
    return None


def rows(db, model=None, limit=None):
    """One deterministic view from the same transactional snapshot as the official log."""
    end = db.execute('SELECT MAX(received) FROM ticks').fetchone()[0]
    if end is None:
        return
    sql = """SELECT a.model,a.slot,a.issued,a.signal,a.minutes,a.entry,a.entry_ts,a.entry_rx,
        a.due,a.exit,a.exit_ts,a.exit_rx,a.outcome,a.exclusion,
        b.entry,b.entry_ts,b.entry_rx,b.due,b.exit,b.exit_ts,b.exit_rx,b.outcome,b.exclusion
        FROM trials66 a JOIN shadow67 b USING(slot,strategy,minutes)
        WHERE a.strategy='gb' AND a.signal IN ('BUY','SELL')"""
    params = []
    if model is not None:
        sql += ' AND a.model=?'
        params.append(model)
    sql += ' ORDER BY a.slot,a.minutes'
    if limit is not None:
        sql += ' LIMIT ?'
        params.append(limit*3)
    last = None
    for v in db.execute(sql, params):
        m,slot,start,side,h = v[:5]
        entry,due,out,verdict,why = v[5:8],v[8],v[9:12],v[12],v[13]
        def make(mode,a,d,b,status,reason):
            ok = status in VALID
            return dict(zip(HEAD, (*v[:5],mode,*a,d,*b,status,reason or '',
                        round(b[2]-a[2],6) if ok else None,
                        round(b[2]-d,6) if ok else None)))
        yield make(RULES[0],entry,due,out,verdict,why)
        # Keep the frozen entry and every original verdict. Only recheck excluded exits.
        if verdict == 'Non verificabile':
            q = quote(db,due)
            if q:
                out, verdict, why = q, result(side,entry[0],q[0]), 'Recuperato'
        yield make(RULES[1],entry,due,out,verdict,why)
        yield make(RULES[2],v[14:17],v[17],v[18:21],v[21],v[22])
        # Distinct forward experiment: no retroactive fill of the fixed deadline.
        if last != slot:
            first = quote(db,start,True)
            last = slot
        if not first:
            waiting = end < start+WINDOW
            yield make(RULES[3],EMPTY,None,EMPTY,'Ingresso' if waiting else 'Ingresso assente',
                       '' if waiting else 'Nessun ingresso entro 8 s')
            continue
        target = first[2]+h*60
        q = quote(db,target,True)
        if q:
            yield make(RULES[3],first,target,q,result(side,first[0],q[0]),'')
        else:
            waiting = end < target+WINDOW
            yield make(RULES[3],first,target,EMPTY,'Attesa' if waiting else 'Non verificabile',
                       '' if waiting else 'Nessuna uscita entro 8 s')


def summarize(data, end):
    grouped = defaultdict(lambda: defaultdict(dict))
    totals = defaultdict(Counter)
    for r in data:
        mode,h,slot = r['mode'],r['minutes'],r['slot']
        grouped[mode][slot][h] = r
        count = totals[mode,h]
        count[r['outcome']] += 1
        if r['note']=='Recuperato':
            count['recuperati'] += 1
    pilot, details = [], []
    for mode in RULES:
        groups = list(grouped[mode].values())
        # One cohort for all four methods, in chronological order. No replacements.
        mature = [g for g in groups[:200] if len(g)==3 and g[1]['issued']+330<=end]
        n = len(mature)
        complete = sum(all(v['outcome'] in VALID for v in g.values()) for g in mature)
        common = [g for g in mature if all(v['outcome'] in VALID[:2] for v in g.values())]
        state = ('Irraggiungibile' if complete+200-n<160 else
                 'In corso' if n<200 else 'Raggiunta')
        pilot.append(dict(Metodo=mode,Scaduti=n,Completi=complete,Obiettivo=state,
                          Comuni=len(common),**{str(h)+' min':sum(g[h]['outcome']=='Corretta' for g in common) for h in (1,3,5)}))
        for h in (1,3,5):
            c=totals[mode,h]
            wins=c['Corretta']
            k=wins+c['Errata']
            details.append(dict(Metodo=mode,Minuti=h,Corrette=wins,Errate=c['Errata'],
                    Precisione=f'{100*wins/k:.1f}%'.replace('.',',') if k else '—',
                    Pari=c['Pari'],Escluse=c['Non verificabile']+c['Ingresso assente'],
                    Attesa=c['Attesa']+c['Ingresso'],Recuperate=c['recuperati']))
    return pilot,details


def snapshot(db,model=None,limit=None):
    db.execute('SAVEPOINT read68')
    try:
        end=db.execute('SELECT MAX(received) FROM ticks').fetchone()[0] or 0
        data=list(rows(db,model,limit))
        return summarize(data,end)
    finally:
        db.execute('RELEASE read68')


def load_zip(source):
    """Read the three tables as data only. Fixed column lists and bounded input."""
    db=sqlite3.connect(':memory:')
    try:
        db.executescript("""
        CREATE TABLE ticks(id INTEGER PRIMARY KEY, ts REAL,price REAL,received REAL);
        CREATE INDEX ix ON ticks(received);
        CREATE TABLE trials66(model TEXT,slot INT,strategy TEXT,issued REAL,signal TEXT,
        minutes INT,entry REAL,entry_ts REAL,entry_rx REAL,due REAL,exit REAL,exit_ts REAL,
        exit_rx REAL,outcome TEXT,exclusion TEXT,PRIMARY KEY(slot,strategy,minutes));
        CREATE TABLE shadow67(slot INT,strategy TEXT,minutes INT,signal TEXT,start REAL,
        entry REAL,entry_ts REAL,entry_rx REAL,due REAL,exit REAL,exit_ts REAL,exit_rx REAL,
        outcome TEXT,exclusion TEXT,PRIMARY KEY(slot,strategy,minutes));
        """)
        with zipfile.ZipFile(source) as z:
            if len(z.namelist())!=len(set(z.namelist())) or sum(x.file_size for x in z.infolist())>180_000_000:
                raise ValueError('Archivio troppo grande o duplicato')
            for table,file in [('ticks','quotazioni'),('trials66','registro_135'),('shadow67','ritardo30')]:
                cols=[r[1] for r in db.execute('PRAGMA table_info('+table+')')]
                with z.open(file+'.csv') as stream:
                    inp=csv.DictReader(io.TextIOWrapper(stream,encoding='utf-8-sig'))
                    if not set(cols)<=set(inp.fieldnames or []):
                        raise ValueError('Colonne mancanti')
                    db.executemany('INSERT INTO '+table+' VALUES('+','.join('?'*len(cols))+')',
                        ([r[k] or None for k in cols] for r in inp if table=='ticks' or r['strategy']=='gb'))
        db.commit()
        validate(db)
        return db
    except Exception:
        db.close()
        raise


def validate(db):
    def require(ok):
        if not ok:
            raise ValueError('Registro e quotazioni incoerenti')
    require(db.execute("SELECT COUNT(DISTINCT model) FROM trials66").fetchone()[0]==1)
    require(db.execute("SELECT COUNT(*) FROM ticks").fetchone()[0]>0)
    require(not db.execute("""SELECT slot FROM trials66 GROUP BY slot HAVING COUNT(*)<>3
        OR COUNT(DISTINCT issued)<>1 OR COUNT(DISTINCT signal)<>1 LIMIT 1""").fetchone())
    require(db.execute('SELECT COUNT(*) FROM trials66').fetchone()==db.execute('SELECT COUNT(*) FROM shadow67').fetchone())
    def latest(at):
        v=db.execute("""SELECT price,ts,received FROM ticks WHERE received BETWEEN ? AND ?
                ORDER BY received DESC,id DESC LIMIT 1""",(at-AGE,at)).fetchone()
        return None if reject(v,at) else v
    for table,field,offset in [('trials66','issued',0),('shadow67','start',30)]:
        for v in db.execute(f"""SELECT t.slot,t.minutes,t.signal,t.{field},t.due,t.entry,t.entry_ts,t.entry_rx,
           t.exit,t.exit_ts,t.exit_rx,t.outcome,g.issued,g.signal FROM {table} t
           LEFT JOIN trials66 g USING(slot,strategy,minutes)"""):
            slot,h,side,start,due=v[:5]
            status,issued,orig=v[11:]
            require(h in (1,3,5) and side==orig and side in ('BUY','SELL','WAIT'))
            require(abs(start-issued-offset)<1e-5 and abs(due-start-h*60)<1e-5)
            if side=='WAIT':
                require(status=='WAIT')
                continue
            require(0<=issued-slot<=5)
            if offset and status=='Ingresso':
                require(v[5] is None)
                continue
            q=latest(start)
            if offset and not q:
                require(status=='Ingresso assente')
                continue
            require(q and q==v[5:8])
            if status=='Attesa':
                require(v[8] is None)
                continue
            p=latest(due)
            require((not p and status=='Non verificabile') or
                    (p and p==v[8:11] and status==result(side,q[0],p[0])))


if __name__=='__main__':
    import sys
    from contextlib import closing
    with closing(load_zip(sys.argv[1])) as db:
        pilot,details=snapshot(db)
        for group in (pilot,details):
            w=csv.DictWriter(sys.stdout,fieldnames=group[0].keys(),delimiter=';')
            w.writeheader()
            w.writerows(group)

"""Confronto in parallelo su una singola connessione e segnali congelati."""
from ledger66 import reject, result, AGE

def install_shadow(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS shadow67(
      slot INTEGER, strategy TEXT, minutes INTEGER, signal TEXT, start REAL, due REAL,
      entry REAL, entry_ts REAL, entry_rx REAL, exit REAL, exit_ts REAL, exit_rx REAL,
      outcome TEXT, exclusion TEXT DEFAULT '', PRIMARY KEY(slot,strategy,minutes)
    ) WITHOUT ROWID;
    CREATE INDEX IF NOT EXISTS pending67 ON shadow67(outcome,start,due)
      WHERE outcome IN ('Ingresso','Attesa');
    CREATE TRIGGER IF NOT EXISTS freeze67 AFTER INSERT ON trials66 BEGIN
      INSERT INTO shadow67(slot,strategy,minutes,signal,start,due,outcome)
      VALUES(NEW.slot,NEW.strategy,NEW.minutes,NEW.signal,NEW.issued+30,NEW.due+30,
             CASE WHEN NEW.signal='WAIT' THEN 'WAIT' ELSE 'Ingresso' END);
    END;
    """)

def advance(db, now):
    def tick(t):
        return db.execute("""SELECT price,ts,received FROM ticks WHERE received BETWEEN ? AND ?
          ORDER BY received DESC,id DESC LIMIT 1""",(t-AGE,t)).fetchone()
    for state,field in [('Ingresso','start'),('Attesa','due')]:
        rows=db.execute(f"""SELECT slot,strategy,minutes,signal,entry,{field}
            FROM shadow67 WHERE outcome IN ('Ingresso','Attesa') AND outcome=?
            AND {field}<=?""",(state,now)).fetchall()
        for slot,key,h,side,entry,t in rows:
            q=tick(t)
            reason=reject(q,t)
            if state=='Ingresso':
                cols='entry=?,entry_ts=?,entry_rx=?'
                outcome='Ingresso assente' if reason else 'Attesa'
            else:
                cols='exit=?,exit_ts=?,exit_rx=?'
                outcome='Non verificabile' if reason else result(side,entry,q[0])
            db.execute(f"""UPDATE shadow67 SET {cols},outcome=?,exclusion=?
                WHERE slot=? AND strategy=? AND minutes=?""",
                (*(q or (None,None,None)),outcome,reason,slot,key,h))

def comparison(db,model,key):
    # A missing entry cannot advance the maturity of a signal.
    rows=db.execute("""SELECT t.slot,t.minutes,t.outcome,s.outcome,t.signal
      FROM trials66 t JOIN shadow67 s USING(slot,strategy,minutes)
      WHERE t.model=? AND t.strategy=? AND t.signal!='WAIT'
      AND s.start+300 <= (SELECT MAX(received) FROM ticks)
      ORDER BY t.slot,t.minutes LIMIT 600""",(model,key)).fetchall()
    groups={}
    for slot,h,a,b,side in rows:
        groups.setdefault(slot,{})[h]=(a,b,side)
    samples=[g for g in groups.values() if len(g)==3 and
             all(x not in ('Attesa','Ingresso') for pair in g.values() for x in pair[:2])]
    good=('Corretta','Errata')
    covers=[sum(all(p[i] in (*good,'Pari') for p in g.values()) for g in samples) for i in (0,1)]
    details=[]
    for h in (1,3,5):
        common=[g[h] for g in samples if all(x in good for x in g[h][:2])]
        details.append((h,len(common),*[sum(p[i]=='Corretta' for p in common) for i in (0,1)],
            *[sum((p[i]=='Corretta')==(p[2]=='SELL') for p in common) for i in (0,1)]))
    return len(samples),covers,details

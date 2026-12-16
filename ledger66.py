"""One issuance, one entry price, three predeclared deadlines. SQLite transaction owned by caller."""
import math
from contextlib import contextmanager

DURATIONS = (1, 3, 5)
AGE = 3
STRATEGIES = ('gb', 'rf', 'ema', 'rientro', 'inversione', 'momentum')
NAMES = dict(gb='Gradient Boosting', rf='Random Forest', ema='EMA, MACD e RSI',
             rientro='Rientro', inversione='Inversione', momentum='Ultimo movimento')


def install(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS trials66 (
        slot INTEGER NOT NULL, model TEXT NOT NULL, strategy TEXT NOT NULL,
        issued REAL NOT NULL, signal TEXT NOT NULL, reason TEXT NOT NULL,
        score REAL, vol30 REAL, entry REAL, entry_ts REAL, entry_rx REAL,
        minutes INTEGER NOT NULL CHECK(minutes IN (1,3,5)), due REAL NOT NULL,
        outcome TEXT NOT NULL, exit REAL, exit_ts REAL, exit_rx REAL,
        exclusion TEXT NOT NULL DEFAULT '',
        PRIMARY KEY(slot, strategy, minutes)
    ) WITHOUT ROWID;
    CREATE INDEX IF NOT EXISTS to_check ON trials66(due) WHERE outcome='Attesa';
    CREATE INDEX IF NOT EXISTS lookup66 ON trials66(model, strategy, slot);
    CREATE TABLE IF NOT EXISTS observations66(
        slot INTEGER PRIMARY KEY, model TEXT NOT NULL, issued REAL NOT NULL, 
        observed REAL, observed_ts REAL, observed_rx REAL, gate TEXT NOT NULL,
        live INTEGER, history INTEGER, missing INTEGER);
    CREATE TABLE IF NOT EXISTS seeds66(
        model TEXT PRIMARY KEY, cutoff REAL, training_n INTEGER, version TEXT);
    """)


def valid_stamp(ts, rx):
    """6.5 unchanged. A minute label does not measure source latency."""
    if not (math.isfinite(ts) and math.isfinite(rx)):
        return False
    return 0 <= rx-ts <= AGE or (ts % 60 == 0 and ts <= rx < ts + 60)


def recent(ts, rx, at):
    return valid_stamp(ts, rx) and 0 <= at-rx <= AGE


def reject(quote, at):
    if quote is None:
        return 'Nessun prezzo entro 3 s'
    price, ts, rx = quote
    if not 0 < price < math.inf or not 0 <= at-rx <= AGE:
        return 'Prezzo non valido o ricezione fuori finestra'
    if not valid_stamp(ts, rx):
        return ('Etichetta del minuto precedente' if ts % 60 == 0 and 60 <= rx-ts < 120
                else 'Orario del fornitore incoerente')
    return ''


def issue(db, slot, model, now, quote, proposals, note='', stats=None, vol30=None):
    """Idempotent. Persist all strategies atomically, including WAIT and rejected candidates."""
    if slot % 60 or not math.isfinite(now) or not model:
        raise ValueError('Minuto o modello non valido')
    if set(proposals) != set(STRATEGIES):
        raise ValueError('Strategie incomplete')
    stats = stats or {}
    blank = (None, None, None)
    gate = note or ('Fuori finestra' if not 0 <= now-slot <= 5 else reject(quote, now))
    with _atomic(db):
        stored = db.execute('INSERT OR IGNORE INTO observations66 VALUES (?,?,?,?,?,?,?,?,?,?)',
            (slot,model,now,*(quote or blank),gate,stats.get('live'),stats.get('history'),stats.get('missing')))
        if not stored.rowcount:
            return False
        for key in STRATEGIES:
            signal, score = proposals[key]
            if signal not in ('BUY','SELL','WAIT') or (score is not None and not 0 <= score <= 1):
                raise ValueError('Segnale o punteggio non valido')
            reason = gate
            if reason:
                signal = 'WAIT'
            elif signal == 'WAIT':
                reason = 'Soglia non raggiunta' if score is not None else 'Condizioni insufficienti'
            elif key == 'rientro' and db.execute("""SELECT 1 FROM trials66 WHERE
                 strategy='rientro' AND model=? AND slot>? AND slot<? AND minutes=1
                 AND signal!='WAIT' LIMIT 1""",(model,slot-300,slot)).fetchone():
                signal, reason = 'WAIT', 'Pausa di cinque minuti'
            entry = quote if signal!='WAIT' else blank
            outcome = 'WAIT' if signal=='WAIT' else 'Attesa'
            db.executemany("""INSERT INTO trials66 (slot,model,strategy,issued,signal,reason,
                score,vol30,entry,entry_ts,entry_rx,minutes,due,outcome)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [(slot,model,key,now,signal,reason,score,vol30,*entry,h,now+60*h,outcome)
                 for h in DURATIONS])
    return True


def result(signal, entry, price):
    if price == entry:
        return 'Pari'
    return 'Corretta' if (price > entry)==(signal=='BUY') else 'Errata'


def settle_all(db, now):
    """One as-of lookup per deadline. Never fill gaps with post-deadline quotes."""
    due_rows = db.execute("""SELECT DISTINCT due FROM trials66
        WHERE outcome='Attesa' AND due<=? ORDER BY due""",(now,)).fetchall()
    for (due,) in due_rows:
        q = db.execute("""SELECT price,ts,received FROM ticks WHERE received BETWEEN ? AND ?
            ORDER BY received DESC,id DESC LIMIT 1""",(due-AGE,due)).fetchone()
        reason = reject(q,due)
        p, ts, rx = q or (None,None,None)
        db.execute("""UPDATE trials66 SET exit=?,exit_ts=?,exit_rx=?,exclusion=?,
            outcome=CASE WHEN ?!='' THEN 'Non verificabile' WHEN entry=? THEN 'Pari'
            WHEN (signal='BUY')=(?>entry) THEN 'Corretta' ELSE 'Errata' END
            WHERE due=? AND outcome='Attesa'""",(p,ts,rx,reason,reason,p,p,due))




@contextmanager
def _atomic(db):
    db.execute('SAVEPOINT batch66')
    try:
        yield
    except BaseException:
        db.execute('ROLLBACK TO batch66')
        raise
    finally:
        db.execute('RELEASE batch66')

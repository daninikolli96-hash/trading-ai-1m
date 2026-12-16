"""Read-only local cross-checks. This module has no network client."""
import argparse
import csv
from io import BytesIO, TextIOWrapper
from pathlib import Path
import zipfile

import numpy as np
import pandas as pd

from stats66 import summary
from ledger66 import reject, result


def archive(db):
    """Build a consistent point-in-time archive. Stream the rows directly into ZIP."""
    out=BytesIO()
    queries={
        'quotazioni.csv':'SELECT id,ts,price,received FROM ticks ORDER BY id',
        'registro_135.csv':'SELECT * FROM trials66 ORDER BY slot,strategy,minutes',
        'osservazioni.csv':'SELECT * FROM observations66 ORDER BY slot',
        'simulazione.csv':'SELECT * FROM decisions ORDER BY slot',
        'modelli.csv':'SELECT * FROM seeds66',
        'eventi.csv':'SELECT * FROM diagnostics ORDER BY at',
    }
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='shadow67'").fetchone():
        queries['ritardo30.csv']='SELECT * FROM shadow67 ORDER BY slot,strategy,minutes'
    db.execute('SAVEPOINT snapshot66')
    try:
        with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
            for name,query in queries.items():
                cursor=db.execute(query)
                with z.open(name,'w') as stream, TextIOWrapper(stream,encoding='utf-8',newline='') as f:
                    writer=csv.writer(f)
                    writer.writerow([col[0] for col in cursor.description])
                    writer.writerows(cursor)
            if 'ritardo30.csv' in queries:
                from audit68 import HEAD, rows
                with z.open('verifica68.csv','w') as stream, TextIOWrapper(stream,encoding='utf-8',newline='') as f:
                    writer=csv.DictWriter(f,fieldnames=HEAD)
                    writer.writeheader()
                    writer.writerows(rows(db))
            z.writestr('LEGGIMI.txt',
                'EUR/USD 6.8. verifica68.csv confronta quattro metodi GB. Originale conserva il registro. '
                'Recupero usa solo uscite valide già ricevute negli ultimi 3 s. Primo prezzo è una prova separata '
                'che attende fino a 8 s per il primo prezzo coerente in ingresso e dopo la durata prevista. '
                'seconds_actual misura i secondi tra le ricezioni, extra_seconds lo scarto dalla scadenza.  ritardo30.csv sposta ingresso e uscita di 30 secondi. Sola simulazione. Tutti gli orari sono secondi Unix UTC. '
                'Gli esiti seguono la ricezione sul server. Controllare outcome ed exclusion anche '
                'quando esiste un prezzo di uscita. I CSV non misurano il rendimento. '
                'Il registro 135 contiene una riga per minuto, strategia e scadenza. '
                'Il file simulazione conserva il controllo a un minuto. '
                'Esportazione del disco locale. I prezzi originali di addestramento sono separati.')
    finally:
        db.execute('RELEASE snapshot66')
    return out.getvalue()


def _seconds(col):
    if pd.api.types.is_numeric_dtype(col):
        return col.astype(float)
    t=pd.to_datetime(col,utc=True,format='mixed',errors='raise')
    return (t-pd.Timestamp('1970-01-01',tz='UTC')).dt.total_seconds()


def audit_old(data):
    """Check a full 6.5 log using recorded quotes. Never invent missing horizons."""
    x=data.copy()
    for k in ['slot','issued','due','entry_rx','exit_rx','entry_ts','exit_ts']:
        x[k]=_seconds(x[k])
    if (x.empty or x.model.nunique()!=1 or x.slot.duplicated().any()
            or not np.isfinite(x[['issued','slot','due']]).all().all()
            or not np.isclose(x.due-x.issued,60,atol=.002,rtol=0).all()):
        raise ValueError('Serve un singolo registro a 60 s con decisioni univoche')
    score=pd.to_numeric(x.score,errors='raise')
    if (x.model.isna().any() or (score.notna()&~score.between(0,1)).any()
            or (x.signal.eq('BUY') & ~score.ge(.6)).any()
            or (x.signal.eq('SELL') & ~score.le(.4)).any()):
        raise ValueError('Punteggio incompatibile con la direzione registrata')
    x['score']=score
    errors=[]
    for r in x.itertuples():
        if r.signal=='WAIT':
            state='WAIT'
        else:
            if r.signal not in ('BUY','SELL') or reject((r.entry,r.entry_ts,r.entry_rx),r.issued):
                errors.append(r.slot)
                continue
            if pd.isna(r.exit):
                state='Attesa' if r.outcome=='Attesa' else 'Non verificabile'
            elif reject((r.exit,r.exit_ts,r.exit_rx),r.due):
                state='Non verificabile'
            else:
                state=result(r.signal,r.entry,r.exit)
        if state!=r.outcome:
            errors.append(r.slot)
    if errors:
        raise ValueError(f'Esiti da verificare su {len(errors)} righe')
    return x.assign(strategy='gb',minutes=1)


def replay(x,ticks,previous=False):
    """Compare strict and previous-valid rules, limited to fully covered M1 windows.

    A derived experiment on original stored scores, never mixed with official decisions.
    """
    t=ticks.sort_values('received',kind='stable')
    if t.empty or not np.isfinite(t[['received','ts','price']]).all().all():
        raise ValueError('Quotazioni insufficienti')
    rx=t.received.to_numpy()
    def choose(when):
        a,b=np.searchsorted(rx,when-3),np.searchsorted(rx,when,side='right')
        for q in t.iloc[a:b].iloc[::-1].itertuples():
            if not reject((q.price,q.ts,q.received),when):
                return q.price
            if not previous:
                return None
        return None
    data=[]
    for r in x.sort_values('issued').itertuples():
        if r.issued-3<rx[0] or r.due>rx[-1] or pd.isna(r.score):
            continue
        if not 0<=r.issued-r.slot<=5 or 'Disconnesso' in str(r.reason):
            continue
        if r.signal=='WAIT' and not str(r.reason).startswith('Ricezione assente'):
            continue
        e=choose(r.issued)
        a=choose(r.due)
        s='BUY' if r.score>=.6 else 'SELL' if r.score<=.4 else 'WAIT'
        if e is None:
            s='WAIT'
        o='WAIT' if s=='WAIT' else 'Non verificabile' if a is None else result(s,e,a)
        data.append(dict(slot=r.slot,signal=s,outcome=o,entry=e,exit=a))
    return pd.DataFrame(data,columns=['slot','signal','outcome','entry','exit'])


def breakdown(d):
    """Descriptive only. Fixed UTC clock and trailing 30-minute log-return volatility."""
    x=d[d.outcome.isin(['Corretta','Errata'])].copy()
    x['ora_UTC']=pd.to_datetime(x.issued,unit='s',utc=True).dt.hour
    x['volatilita']=pd.cut(x.vol30*10000,[-np.inf,.5,1,2,np.inf],
                            labels=['fino a 0,5','0,5–1','1–2','oltre 2'])
    x['corretta']=x.outcome.eq('Corretta')
    x['BUY_fisso']=x.exit.gt(x.entry)
    x['SELL_fisso']=x.exit.lt(x.entry)
    return [x.groupby(['strategy','minutes',k],observed=True).agg(
        n=('corretta','size'),vinte=('corretta','sum'),BUY=('BUY_fisso','sum'),
        SELL=('SELL_fisso','sum')).reset_index() for k in ['ora_UTC','volatilita']]


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Verifica locale di un registro 6.5 o 6.6')
    parser.add_argument('file',type=Path)
    parser.add_argument('--tick',type=Path)
    args=parser.parse_args()
    raw=pd.read_csv(args.file,float_precision='round_trip')
    if 'minutes' in raw:
        for model,x in raw.groupby('model'):
            print(model,summary(x).to_string(index=False),sep='\n')
    else:
        for model,g in raw.groupby('model'):
            x=audit_old(g)
            print(model,summary(x).to_string(index=False),sep='\n')
            if args.tick:
                ticks=pd.read_csv(args.tick,float_precision='round_trip')
                for vary in (False,True):
                    print('Precedente valida' if vary else 'Filtro originale')
                    print(replay(x,ticks,vary).to_string(index=False))

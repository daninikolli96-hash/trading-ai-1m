"""Offline diagnostic only. Both clocks are reconstructed from the same quote log.

The replay never issues signals, changes the quote filter or writes to the database.
"""
import argparse
from pathlib import Path
import math
import numpy as np
import pandas as pd
from ledger66 import AGE, DURATIONS, reject, result
from review66 import audit_old

DELAY=4
PILOT=200
MIN_GOOD=160
CLOCKS=('base','quarto')
WINDOWS=(0,*DURATIONS)
ABSENT='Fuori archivio'
MISSING='Prezzo assente'
VALID='Valido'
NOTES=('Ricezione assente, oltre 3 s o orario incoerente',
       'Prezzo non valido o ricezione fuori finestra','Orario del fornitore incoerente',
       'Etichetta del minuto precedente','Nessun prezzo entro 3 s')


def opportunities(log):
    """Select by information available at issue, before checking quotes or outcomes."""
    d=log.copy()
    if d.empty:
        return d.assign(side=pd.Series(dtype=str))
    if (d.model.isna().any() or d.model.nunique()!=1 or d.slot.duplicated().any()
            or not np.isfinite(d[['issued','slot']]).all().all() or (d.slot % 60 != 0).any()):
        raise ValueError('Servono minuti univoci dello stesso modello')
    score=pd.to_numeric(d.score,errors='raise')
    reasons=d.reason.fillna('')
    side=np.where(score.ge(.6),'BUY',np.where(score.le(.4),'SELL','WAIT'))
    ok=(d.issued-d.slot).between(0,DELAY) & score.between(0,1) & (side!='WAIT')
    ok &= ((d.signal==side)&reasons.eq('')) | (d.signal.eq('WAIT')&reasons.isin(NOTES))
    return d.assign(side=side).loc[ok].sort_values('slot').reset_index(drop=True)


class Tape:
    def __init__(self,ticks):
        cols=['received','ts','price']
        if ticks.empty:
            self.data=np.empty((0,3))
        else:
            t=ticks.copy()
            if 'id' in t:
                if not pd.api.types.is_integer_dtype(t.id) or t.id.duplicated().any():
                    raise ValueError('Identificativi dei tick non validi')
                t=t.sort_values('id',kind='stable')
                if not t.id.diff().dropna().eq(1).all():
                    raise ValueError('Archivio incompleto, mancano identificativi dei tick')
            self.data=t[cols].to_numpy(dtype=float)
            if (not np.isfinite(self.data).all() or (self.data<=0).any()
                    or np.any(np.diff(self.data[:,0])<0)):
                raise ValueError('Ordine di ricezione o dati non validi')
        self.rx=self.data[:,0]

    def _index(self,when):
        return self.rx.searchsorted(when,side='right')-1

    def matches(self,when,price,rx,stamp):
        idx=self._index(when)
        if idx<0 or self.rx[idx]<when-AGE:
            return all(pd.isna(v) for v in (price,rx,stamp))
        if any(pd.isna(v) for v in (price,rx,stamp)):
            return False
        received,ts,p=self.data[idx]
        return (math.isclose(p,price,abs_tol=1e-10,rel_tol=0)
                and abs(received-rx)<=.0011 and abs(ts-stamp)<=.0011)

    def at(self,when):
        # Both endpoints of the three-second window must be inside the archive.
        # Missing interior data count as missing; never search past the deadline.
        if not len(self.rx) or when-AGE<self.rx[0] or when>self.rx[-1]:
            return ABSENT,None,None
        idx=self._index(when)
        rx,stamp,p=self.data[idx]
        if rx < when-AGE:
            return MISSING,None,None
        reason=reject((p,stamp,rx),when)
        return reason or VALID,float(p),float(rx)


def compare_clock(log,ticks):
    """log in epoch seconds, e.g. audit_old(6.5 CSV). Ticks are in receipt order."""
    picks=opportunities(log)
    tape=Tape(ticks)
    rows=[]
    for r in picks.itertuples():
        row=dict(model=r.model,slot=int(r.slot),issued=r.issued,side=r.side,storico=r.signal)
        for label,origin in zip(CLOCKS,(r.issued,r.slot+DELAY)):
            for h in WINDOWS:
                status,price,rx=tape.at(origin+60*h)
                k=f'{label}_{h}'
                row[k]=status
                row[k+'_price']=price
                row[k+'_rx']=rx
                if h:
                    start=row[label+'_0']
                    if start==ABSENT or status==ABSENT:
                        outcome=ABSENT
                    elif start!=VALID:
                        outcome='WAIT'
                    elif status!=VALID:
                        outcome='Non verificabile'
                    else:
                        outcome=result(r.side,row[label+'_0_price'],price)
                    row[k+'_outcome']=outcome
        # A partial tape may not agree with the recorded baseline. Fail closed.
        entry_ok=(row['base_0']==VALID)
        agreement=(entry_ok == (r.signal!='WAIT'))
        if entry_ok and agreement:
            agreement=tape.matches(r.issued,r.entry,r.entry_rx,r.entry_ts)
        if row['base_0']==ABSENT:
            agreement=None
        elif r.outcome=='Attesa' and agreement:
            agreement=None
        elif row['base_1_outcome']!=ABSENT:
            agreement &= row['base_1_outcome']==r.outcome
            if agreement and r.signal!='WAIT':
                agreement=tape.matches(r.issued+60,r.exit,r.exit_rx,r.exit_ts)
        row['allineato']=agreement
        rows.append(row)
    return pd.DataFrame(rows)


def counts(rows):
    items=[]
    for h in WINDOWS:
        shared=rows
        if len(shared):
            shared=shared[shared.allineato.eq(True)]
            for label in CLOCKS:
                shared=shared[(shared[f'{label}_0']!=ABSENT)&(shared[f'{label}_{h}']!=ABSENT)]
        a=dict(minuti=h,finestre=len(shared))
        valid=[]
        for label in CLOCKS:
            if len(shared):
                ok=shared[f'{label}_0'].eq(VALID)&shared[f'{label}_{h}'].eq(VALID)
                valid.append(ok)
                a[label]=int(ok.sum())
            else:
                a[label]=0
            for field,value in [('corrette','Corretta'),('errate','Errata'),('pari','Pari')]:
                a[label+'_'+field]=int(shared[f'{label}_{h}_outcome'].eq(value).sum()) if len(shared) and h else 0
        a['entrambi']=int((valid[0]&valid[1]).sum()) if valid else 0
        a['guadagnati']=a['quarto']-a['entrambi']
        a['persi']=a['base']-a['entrambi']
        items.append(a)
    return pd.DataFrame(items)


def pilot(rows):
    """First 200 score opportunities, with no substitution for missing or bad windows."""
    sample=rows.sort_values('slot').head(PILOT) if len(rows) else rows
    out=dict(complete=0,base=0,quarto=0,conflicts=0,status='WAIT · archivio incompleto')
    if sample.empty:
        return out
    out['conflicts']=int(rows.allineato.eq(False).sum())
    valid=sample.allineato.eq(True)
    for clock in CLOCKS:
        for h in WINDOWS:
            valid &= sample[f'{clock}_{h}'].ne(ABSENT)
    out['complete']=int(valid.sum())
    for clock in CLOCKS:
        out[clock]=int((valid & sample[[f'{clock}_{h}' for h in WINDOWS]].eq(VALID).all(axis=1)).sum())
    if out['conflicts']:
        out['status']='STOP · registro e quotazioni discordanti'
    elif out['complete']==PILOT:
        if out['quarto']>=MIN_GOOD and out['quarto']>out['base']:
            out['status']='Qualità sufficiente solo per una nuova prova separata'
        elif out['base']>=MIN_GOOD:
            out['status']='Conserva il riferimento per la simulazione'
        else:
            out['status']='STOP tecnico · copertura insufficiente'
    return out


def from_db(db,model):
    """Consistent read-only snapshot, bounded by the first 200 candidate slots."""
    db.execute('SAVEPOINT read661')
    try:
        # Legacy decisions contains raw scores even for a rejected entry quote.
        log=pd.read_sql_query("""SELECT * FROM decisions WHERE model=? ORDER BY slot""",db,params=(model,))
        if log.empty:
            return pd.DataFrame()
        picks=opportunities(audit_old(log)).head(PILOT)
        if picks.empty:
            return pd.DataFrame()
        left=float(picks.issued.min()-AGE)
        right=float(picks.slot.max()+DELAY+300)
        query="""SELECT id,ts,price,received FROM ticks WHERE received BETWEEN
                 COALESCE((SELECT max(received) FROM ticks WHERE received<=?), ?) AND
                 COALESCE((SELECT min(received) FROM ticks WHERE received>=?), ?) ORDER BY id"""
        ticks=pd.read_sql_query(query,db,params=(left,left,right,right))
        return compare_clock(picks,ticks)
    finally:
        db.execute('RELEASE read661')


def main():
    parser=argparse.ArgumentParser(description='Verifica offline degli orari di ricezione EUR/USD')
    parser.add_argument('registro',type=Path)
    parser.add_argument('quotazioni',type=Path)
    parser.add_argument('--out',type=Path,required=True)
    opt=parser.parse_args()
    log=pd.read_csv(opt.registro,float_precision='round_trip')
    ticks=pd.read_csv(opt.quotazioni,float_precision='round_trip')
    opt.out.mkdir(exist_ok=True,parents=True)
    if log.empty or log.model.isna().any():
        raise ValueError('Registro privo di identificativo del modello')
    for num,(_,data) in enumerate(log.groupby('model'),1):
        rows=compare_clock(audit_old(data),ticks)
        table=counts(rows)
        print(f'Modello {num}, proposte {len(rows)}')
        if len(rows) and rows.allineato.eq(False).any():
            raise ValueError('Confronto sospeso per quotazioni discordanti')
        print(table.to_string(index=False))
        print(pilot(rows))
        if len(rows):
            rows['model']=num
        rows.to_csv(opt.out/f'dettagli_{num}.csv',index=False)
        table.to_csv(opt.out/f'conteggi_{num}.csv',index=False)


if __name__=='__main__':
    main()

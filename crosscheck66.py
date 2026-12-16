"""Descriptive cross-checks on archived EUR/USD decisions. No training or data retrieval."""
from pathlib import Path
import zipfile
import argparse
import numpy as np
import pandas as pd


def paired_history(frame):
    # No selection by accuracy. The three filters are fixed before calculating outcomes.
    d=frame.copy()
    d['time']=pd.to_datetime(d.time,utc=True)
    if d.time.duplicated().any() or d.time.isna().any() or not d['6.5'].dropna().between(0,1).all():
        raise ValueError('Registro storico non valido')
    d=d.sort_values('time')
    d['model']=np.select([d['6.5']>=.60,d['6.5']<=.40],[1,-1],default=0)
    if 'signal_6.5' in d and not (d.model==d['signal_6.5']).all():
        raise ValueError('La soglia differisce dal registro originale')
    a=d[d.closes.isin([-1,1]) & d.model.ne(0) & d.previous.isin([-1,1])].copy()
    a['ai']=(a.model==a.closes).astype(int)
    a['inv']=(-a.previous==a.closes).astype(int)
    counts=a.groupby(a.time.dt.date).agg(ai=('ai','sum'),inv=('inv','sum'),n=('ai','size'))
    days=len(counts)
    if not days:
        raise ValueError('Nessun confronto disponibile')
    lo=hi=np.nan
    if days>=20:
        rng=np.random.default_rng(66)
        idx=(rng.integers(0,days,(20000,(days+2)//3))[:,:,None]+np.arange(3))%days
        idx=idx.reshape(20000,-1)[:,:days]
        differences=(counts.ai-counts.inv).to_numpy()[idx].sum(axis=1)
        lo,hi=np.quantile(100*differences/counts.n.to_numpy()[idx].sum(axis=1),[.025,.975])
    return dict(inizio=str(a.time.min().date()),fine=str(a.time.max().date()),giorni=days,
        n=len(a),IA=a.ai.sum(),inversione=a.inv.sum(),IA_pct=100*a.ai.mean(),
        inversione_pct=100*a.inv.mean(),delta_pp=100*(a.ai.mean()-a.inv.mean()),
        minimo_pp=lo,massimo_pp=hi)


def archived(path):
    names=['2025/verifica_minuti','2026/verifica_minuti','replica/replica_minuti']
    with zipfile.ZipFile(path) as z:
        records={}
        for name in names:
            with z.open('v70/risultati/'+name+'.csv.gz') as data:
                records[name]=paired_history(pd.read_csv(data,compression='gzip',float_precision='round_trip'))
    return pd.DataFrame.from_dict(records,orient='index')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('laboratorio',type=Path)
    print(archived(p.parse_args().laboratorio).round(3).to_string())

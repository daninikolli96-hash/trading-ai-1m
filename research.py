"""Chronological research only. Never modifies the deployed model."""
import numpy as np
import pandas as pd
from core import ml_features, frozen_gradient, research_frame


def validate(df):
    cols = ['open','high','low','close']
    d = df[['datetime', *cols]].copy()
    d.datetime = pd.to_datetime(d.datetime, utc=True)
    d[cols] = d[cols].astype(float)
    if (d.datetime.isna().any() or d.datetime.duplicated().any()
        or d.datetime.ne(d.datetime.dt.floor('min')).any()
        or not np.isfinite(d[cols]).all().all() or (d[cols]<=0).any().any()
        or (d.high < d[cols].max(axis=1)).any() or (d.low > d[cols].min(axis=1)).any()):
        raise ValueError('OHLC o orari non validi')
    return d.sort_values('datetime').reset_index(drop=True)


def walk(raw):
    d = validate(raw)
    z, cols = ml_features(d)
    if len(z)<2400:
        raise ValueError('Servono 2400 esempi validi')
    rules = research_frame(d).set_index('datetime')
    rows = []
    for i, block in enumerate(np.array_split(np.arange(len(z)//2,len(z)), 4),1):
        test = z.iloc[block]
        start = test.datetime.iloc[0]
        fit = frozen_gradient(d, start)
        p = fit['model'].predict_proba(test[cols])[:,1]
        s = np.where(p>=.6,1,np.where(p<=.4,-1,0))
        result = pd.DataFrame(dict(fold=i,utc=test.datetime,model=fit['id'],
            score=p,IA=s,rialzo=1,ribasso=-1,momentum=np.sign(test.ret1),
            esito=np.sign(test.next_delta)))
        for k in ['originale','multi_tf']:
            result[k]=rules.loc[test.datetime,k].map({'BUY':1,'SELL':-1,'WAIT':0}).to_numpy()
        opens=d.set_index('datetime').open
        result['apertura_apertura']=np.sign(opens.reindex(test.target_time+pd.Timedelta('1min')).values
                                            -opens.reindex(test.target_time).values)
        rows.append(result)
    return pd.concat(rows,ignore_index=True)


def compare(data):
    rows=[]
    for fold,g in data.groupby('fold'):
        for target in ['esito','apertura_apertura']:
            for name in ['rialzo','ribasso','momentum','originale','multi_tf']:
                a=g[(g.IA!=0)&(g[name]!=0)&g[target].isin([-1,1])]
                rows.append(dict(blocco=fold,misura=target,riferimento=name,n=len(a),
                    IA=(a.IA==a[target]).mean(),base=(a[name]==a[target]).mean(),
                    WAIT=int((g.IA==0).sum()),pari=int(((g.IA!=0)&(g[target]==0)).sum())))
    return pd.DataFrame(rows)


def audit(details, bars):
    d=pd.read_csv(details)
    t=pd.to_datetime(d['Candela UTC'],utc=True)
    end=pd.to_datetime(d['Esito UTC'],utc=True)
    assert t.is_monotonic_increasing and t.is_unique and (end-t==pd.Timedelta('1min')).all()
    s=d['Direzione modello'].map({'Rialzo':1,'Ribasso':-1,'WAIT':0})
    y=np.sign(d['Variazione successiva'])
    assert s.notna().all() and y.notna().all()
    def report(label,a,b):
        v=(a*b).isin([-1,1])
        print(label,'corrette',sum(a*b==1),'errate',sum(a*b==-1),
              'pari',sum((a!=0)&(b==0)),'WAIT',sum(a==0),'rialzi valutabili',sum(v&(b>0)))
    report('Totale',s,y)
    frame=validate(pd.read_csv(bars)).set_index('datetime')
    delta=frame.close.diff().where(frame.index.to_series().diff()==pd.Timedelta('1min')).reindex(end).reset_index(drop=True)
    v=delta.notna()
    print('Variazioni comuni',v.sum(),'coincidenti',np.isclose(delta[v],d['Variazione successiva'][v],atol=1e-10,rtol=0).sum())
    alt=np.sign(frame.open.diff().shift(-1).reindex(end).reset_index(drop=True))
    v &= alt.notna() & (end+pd.Timedelta('1min')).isin(frame.index)
    report('Chiusure',s[v],y[v])
    report('Aperture',s[v],alt[v])
    for h,g in d.groupby(t.dt.floor('h')):
        report(str(h),s[g.index],y[g.index])


if __name__=='__main__':
    import sys
    audit(*sys.argv[1:])


def daily_interval(log,reference):
    """Paired differences, resampling whole UTC days. Exploratory, not iid trades."""
    d=log[log.outcome.isin(['Corretta','Errata'])].copy()
    if reference=='indicatori':
        d=d[d.traditional.isin(['BUY','SELL'])]
        base=d.traditional=='BUY'
    else:
        base=reference=='BUY'
    d['diff']=(d.outcome=='Corretta').astype(int)-((d.exit>d.entry)==base).astype(int)
    totals=d.groupby(pd.to_datetime(d.issued,unit='s',utc=True).dt.date)['diff'].agg(['sum','size'])
    if len(totals)<20:
        return None
    samples=np.random.default_rng(42).multinomial(len(totals),np.full(len(totals),1/len(totals)),size=5000)
    return np.quantile((samples@totals['sum'].values)/(samples@totals['size'].values),[.025,.975])


def reference_check(ticks, reference):
    """Past-only matching against independent EUR/USD mid prices, epoch seconds UTC."""
    def clean(data,field,name):
        a=data[[field,'price']].astype(float).rename(columns={field:name,'price':name+'_price'})
        if not np.isfinite(a).all().all() or (a<=0).any().any():
            raise ValueError('Dati non validi')
        return a.sort_values(name,kind='stable').drop_duplicates(name,keep='last')
    a=clean(ticks,'received','rx')
    b=clean(reference,'ts','ref')
    matched=pd.merge_asof(a,b,left_on='rx',right_on='ref',direction='backward',tolerance=3.)
    matched['pip_abs']=(matched.rx_price-matched.ref_price).abs()*10000
    return matched

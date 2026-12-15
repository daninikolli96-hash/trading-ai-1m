import os
import hashlib
import threading
import time
from pathlib import Path
import pandas as pd
import streamlit as st
from core import ml_report, research_report
from research import walk,compare,validate
from worker import DB, database, run

st.set_page_config(page_title='EUR/USD · 60 s',layout='centered')
st.title('EUR/USD · 60 s')
st.caption('6.2 · Solo simulazione · Nessun ordine')
external=os.getenv('FX_EXTERNAL')=='1'


class Service:
    def __init__(self):
        self.thread=None
        self.stop=threading.Event()
        self.lock=threading.Lock()

    def start(self,path,key):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.stop.clear()
            self.error=False
            def task():
                try:
                    run(path,key,self.stop)
                except Exception:
                    self.error=True
            self.thread=threading.Thread(target=task,daemon=True)
            self.thread.start()


@st.cache_resource
def service(path):
    return Service()


path=DB
if not external:
    key=os.getenv('TWELVE_DATA_API_KEY') or st.text_input('Chiave Twelve Data',type='password')
    if not key:
        st.info('Inserisci la chiave esistente per accedere al registro.')
        st.stop()
    path='data/'+hashlib.sha256(key.encode()).hexdigest()+'.sqlite'
    svc=service(path)
    if svc.thread and svc.thread.is_alive():
        if st.button('Ferma simulazione'):
            svc.stop.set()
    else:
        if getattr(svc,'error',False):
            st.error('Verifica chiave, disponibilità dello storico e spazio su disco.')
        if st.button('Avvia simulazione',type='primary'):
            svc.start(path,key)
            st.rerun()
    st.caption('Registro locale. Sopravvive alla chiusura di Safari finché il server conserva il disco. Su Community Cloud il processo può sospendersi e i dati possono andare persi.')


@st.fragment(run_every='3s')
def dashboard():
    db=database(path)
    try:
        h=db.execute('SELECT updated,status,connections FROM health').fetchone()
        d=pd.read_sql_query('SELECT * FROM decisions ORDER BY slot DESC',db)
        q=pd.read_sql_query('SELECT ts,price,received FROM ticks WHERE received>=? ORDER BY id',db,
                            params=(time.time()-300,))
    finally:
        db.close()
    now=time.time()
    active=h and 0<=now-h[0]<12
    if not active:
        st.warning('WAIT · Servizio fermo o in avvio')
    elif len(d):
        r=d.iloc[0]
        if r.issued<=now<r.due and r.slot==int(now//60)*60:
            st.metric('Decisione registrata nel minuto',r.signal)
            st.caption(r.reason or 'Verifica a 60 s dal calcolo. Segnale già registrato.')
        else:
            st.write('WAIT · In attesa del prossimo calcolo')
    if h:
        st.caption(f'{h[1]} · Connessioni {h[2]} · Prima previsione dopo almeno 61 minuti completi di dati validi.')
    if len(q):
        lag=q.received-q.ts
        st.write(f'Età {now-q.ts.iloc[-1]:.1f} s · Ritardo alla ricezione {lag.iloc[-1]:.1f} s')
        with st.expander('Qualità negli ultimi 5 minuti'):
            st.write(f'Ritardo mediano {lag.median():.1f} s · 95° percentile {lag.quantile(.95):.1f} s')
            st.write(f'Pausa attuale {now-q.received.iloc[-1]:.1f} s · Intervallo mediano {q.received.diff().median():.1f} s')
            st.write(f'Prezzi entro 3 s {lag.between(0,3).mean():.1%}')
            st.download_button('Diagnostica CSV',q.to_csv(index=False),'tick.csv')
    if d.empty:
        return
    g=d[d.model==d.model.iloc[0]]
    v=g[g.outcome.isin(['Corretta','Errata'])]
    wins=int((v.outcome=='Corretta').sum())
    st.metric('Accuratezza osservata',f'{wins/len(v):.1%}' if len(v) else 'Da misurare')
    st.write(f'Corrette {wins} · Errate {len(v)-wins} · Pari {sum(g.outcome=="Pari")}')
    st.write(f'Non verificabili {sum(g.outcome=="Non verificabile")} · In attesa {sum(g.outcome=="Attesa")} · WAIT {sum(g.signal=="WAIT")}')
    if len(v):
        up=v.exit>v.entry
        st.write(f'Sempre rialzo {up.mean():.1%} · Sempre ribasso {(~up).mean():.1%}')
        a=v[v.traditional.isin(['BUY','SELL'])]
        if len(a):
            hit=(a.traditional=='BUY')==(a.exit>a.entry)
            st.write(f'Sui {len(a)} segnali comuni · Indicatori {hit.mean():.1%} · IA {(a.outcome=="Corretta").mean():.1%}')
    st.caption('Modello '+g.model.iloc[0]+' · Esclusi pari, attese e casi non verificabili. Ultimo prezzo noto ai due istanti, età massima 3 s.')
    with st.expander("Confronti per giornata"):
        from research import daily_interval
        st.caption("Differenza di accuratezza, intervallo esplorativo al 95% ricampionando giorni UTC. Minimo 20 giorni valutabili per confronto.")
        for ref in ["BUY","SELL","indicatori"]:
            ci=daily_interval(g,ref)
            st.write(ref, "Dati insufficienti" if ci is None else f"{100*ci[0]:+.1f} a {100*ci[1]:+.1f} punti")
    with st.expander('Registro e download'):
        for col in ['slot','issued','due','entry_ts','entry_rx','exit_ts','exit_rx']:
            d[col]=pd.to_datetime(d[col],unit='s',utc=True)
        st.dataframe(d.head(50),hide_index=True)
        st.download_button('Registro CSV',d.to_csv(index=False),'simulazione.csv')


dashboard()
with st.expander('Laboratorio storico'):
    st.caption('Lo storico di addestramento serve per diagnosi. Solo i dati successivi al congelamento del modello costituiscono la prova futura.')
    file=Path(path+'.csv')
    if file.exists():
        st.download_button('Conserva candele originali',file.read_bytes(),'eurusd.csv')
        if st.button('Analizza 4 periodi successivi'):
            raw=validate(pd.read_csv(file,float_precision='round_trip'))
            try:
                result=walk(raw)
                st.dataframe(compare(result),hide_index=True)
                st.download_button('Dettagli dei blocchi',result.to_csv(index=False),'blocchi.csv')
                st.write('Confronto 6.1 con selezione su validazione')
                st.dataframe(ml_report(raw)[0])
                st.dataframe(research_report(raw)[0])
            except ValueError:
                st.warning('Dati insufficienti per completare tutti i confronti.')
    else:
        st.write('Disponibile dopo il primo addestramento.')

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
st.caption('6.5 · Solo simulazione · Nessun ordine')
st.info("60 s misurati sul server dalla ricezione. La latenza di mercato resta da verificare.")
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
            self.busy=False
            def task():
                try:
                    self.busy=run(path,key,self.stop) is False
                except Exception:
                    self.error=True
            self.thread=threading.Thread(target=task,daemon=True)
            self.thread.start()


@st.cache_resource
def service(path):
    return Service()


@st.cache_resource
def service63(path):
    return Service()


@st.cache_resource
def service64(path):
    return Service()


@st.cache_resource
def service65(path):
    return Service()


path=DB
if not external:
    key=os.getenv('TWELVE_DATA_API_KEY') or st.text_input('Chiave Twelve Data',type='password')
    key=key.strip()
    if not key:
        st.info('Inserisci la chiave esistente per accedere al registro.')
        st.stop()
    path='data/rx63-'+hashlib.sha256(key.encode()).hexdigest()+'.sqlite'
    legacy=service(path.replace('rx63-',''))
    old=service63(path)
    path=path.replace('rx63-','rx64-')
    prior=service64(path)
    svc=service65(path)
    running=bool(svc.thread and svc.thread.is_alive())
    if running:
        if st.button('Ferma simulazione'):
            svc.stop.set()
            st.info('Arresto in corso…')
    else:
        if getattr(svc,'busy',False):
            st.info('Un altro processo gestisce già questa chiave sul server.')
        if getattr(svc,'error',False):
            st.error('Verifica chiave, disponibilità dello storico e spazio su disco.')
        if st.button('Avvia simulazione',type='primary'):
            for previous in (legacy,old,prior):
                previous.stop.set()
                if previous.thread and previous.thread.is_alive():
                    previous.thread.join(timeout=5)
                    if previous.thread.is_alive():
                        st.warning("Arresto della versione precedente in corso. Riprova tra poco.")
                        st.stop()
            svc.start(path,key)
            st.rerun()
    st.caption('Registro locale. Sopravvive alla chiusura di Safari finché il server conserva il disco. Su Community Cloud il processo può sospendersi e i dati possono andare persi.')


@st.fragment(run_every='3s')
def dashboard():
    if not external and running!=bool(svc.thread and svc.thread.is_alive()):
        st.rerun()
    db=database(path)
    try:
        h=db.execute('SELECT updated,status,connections FROM health').fetchone()
        progress=db.execute('SELECT live,history,missing FROM progress ORDER BY slot DESC LIMIT 1').fetchone()
        logs=pd.read_sql_query("SELECT * FROM diagnostics ORDER BY at DESC LIMIT 100",db)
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
        st.caption(f'{h[1]} · Connessioni aperte dall’avvio {h[2]}')
    if active and progress:
        live,history,missing=progress
        st.progress((61-missing)/61,text=f'Indicatori · {61-missing}/61 minuti validi')
        st.caption(f'Diretta {live} · Storico {history} · Mancanti {missing}')
        if missing:
            st.caption('Recupero automatico. Servono almeno 2 minuti completi in diretta. Il tempo dipende dalle pause e dallo storico disponibile.')
        else:
            st.caption('Finestra completa. Un segnale richiede anche dati recenti e il superamento della soglia.')
        st.caption(f'Prossimo controllo tra circa {60-int(now)%60} s')
    if not logs.empty:
        recent_logs=logs[logs['at']>=now-300]
        count=int(recent_logs.cause.str.startswith('Chiusura ').sum())
        if count:
            st.warning(f'{count} chiusure registrate negli ultimi 5 minuti. Riconnessione automatica attiva durante la simulazione.')
        with st.expander('Connessioni e recuperi'):
            logs['at']=pd.to_datetime(logs['at'],unit='s',utc=True)
            st.dataframe(logs.rename(columns={'at':'Ora UTC','cause':'Evento'}),hide_index=True)
            st.download_button('Scarica eventi',logs.to_csv(index=False),'eventi.csv')
    if len(q):
        pause=now-q.received.iloc[-1]
        st.metric('Ultima ricezione',f'{pause:.1f} s fa')
        if pause>3:
            st.warning('Flusso in pausa. Nessun nuovo segnale con ricezione oltre 3 s.')
        with st.expander('Qualità negli ultimi 5 minuti'):
            gaps=q.received.diff()
            st.write(f'{len(q)} messaggi · {int(q.price.diff().iloc[1:].ne(0).sum())} variazioni di prezzo')
            if len(q)>1:
                st.write(f'Intervallo mediano {gaps.median():.1f} s · Pausa massima {gaps.max():.1f} s')
            st.write(f'Orari al minuto esatto {q.ts.mod(60).eq(0).mean():.1%}')
            st.caption("Gli orari al minuto non permettono di misurare il ritardo effettivo. Oltre 15 s di pausa nella candela, il bot attende il recupero dallo storico. Ingresso e verifica usano solo quotazioni in diretta.")
            st.download_button('Diagnostica CSV',q.to_csv(index=False),'tick.csv')
    if d.empty:
        return
    g=d[d.model==d.model.iloc[0]]
    v=g[g.outcome.isin(['Corretta','Errata'])]
    wins=int((v.outcome=='Corretta').sum())
    st.metric('Accuratezza simulata · ricezione',f'{wins/len(v):.1%}' if len(v) else 'Da misurare')
    st.write(f'Corrette {wins} · Errate {len(v)-wins} · Pari {sum(g.outcome=="Pari")}')
    st.write(f'Non verificabili {sum(g.outcome=="Non verificabile")} · In attesa {sum(g.outcome=="Attesa")} · WAIT {sum(g.signal=="WAIT")}')
    if len(v):
        up=v.exit>v.entry
        st.write(f'Sempre rialzo {up.mean():.1%} · Sempre ribasso {(~up).mean():.1%}')
        a=v[v.traditional.isin(['BUY','SELL'])]
        if len(a):
            hit=(a.traditional=='BUY')==(a.exit>a.entry)
            st.write(f'Sui {len(a)} segnali comuni · Indicatori {hit.mean():.1%} · IA {(a.outcome=="Corretta").mean():.1%}')
    st.caption('Registro condiviso 6.4 e 6.5 · Modello '+g.model.iloc[0]+' · Esclusi pari, attese e casi non verificabili. Ultimo prezzo noto ai due istanti, età massima 3 s.')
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

with st.expander('Verifica con una seconda fonte'):
    st.caption('Carica quotazioni EUR/USD indipendenti con orari precisi. CSV con ts (secondi Unix UTC) e price (prezzo medio). Confronta gli ultimi 5 minuti del registro. La differenza di prezzo da sola non misura la latenza.')
    ref=st.file_uploader('CSV di confronto',type=['csv'])
    if ref is not None:
        from research import reference_check
        try:
            db=database(path)
            try:
                local=pd.read_sql_query('SELECT received,price FROM ticks WHERE received>=? ORDER BY id',db,params=(time.time()-300,))
            finally:
                db.close()
            compare_ticks=reference_check(local,pd.read_csv(ref))
            matched=compare_ticks.dropna()
            if matched.empty:
                st.warning('Nessuna quotazione comune entro 3 s.')
            else:
                st.write(f'Abbinati {len(matched)} su {len(local)} · Scarto mediano {matched.pip_abs.median():.2f} pip')
                st.download_button('Confronto CSV',compare_ticks.to_csv(index=False),'confronto.csv')
        except (ValueError, KeyError, TypeError):
            st.error('Verifica le colonne ts e price del CSV.')

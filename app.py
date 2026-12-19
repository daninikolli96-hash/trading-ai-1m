import os
import sqlite3
from contextlib import closing
from io import BytesIO
import hashlib
import threading
import time
from pathlib import Path
import pandas as pd
import streamlit as st
from core import ml_report, research_report
from research import walk,compare,validate
from worker import DB, database, run
from ledger66 import NAMES
from review66 import archive, breakdown, audit_old
from stats66 import summary, gate66
import clock661 as clocks
from panel68 import live68, offline68

st.set_page_config(page_title='Nikolli FX 9.0 · Demo',layout='centered')
st.title('Nikolli FX 9.0')
st.caption('FXCM · Test in tempo reale · Solo simulazione · Nessun ordine')
if not os.getenv('FX_EXTERNAL')=='1':
    from fxsync import protect
    protect()
    from panel69 import dashboard69
    from panel70 import dashboard70
    from panel80 import dashboard80
    from panel69 import start
    from demo69 import connect as db69, setup as setup69, total as total69
    with closing(db69()) as shared69:
        setup69(shared69)
        if total69(shared69)<1000:start()
    from panel90 import dashboard90
    dashboard90()
    st.divider()
    st.subheader('Zone e obiettivi · 8.0')
    dashboard80()
    st.divider()
    st.subheader('Confronto separato · 7.0')
    dashboard70()
    st.divider()
    st.subheader('Confronto separato · 6.9')
    dashboard69()
    if not st.toggle('Apri anche il vecchio pannello EUR/USD 6.8'):
        st.stop()
st.subheader('Registro separato 6.8')
st.caption('EUR/USD · 1, 3 e 5 min · Solo simulazione · Nessun ordine')
st.caption("Stesso ingresso e tre scadenze. Il tempo si misura alla ricezione sul server. Latenza di mercato sconosciuta.")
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
def service68(path):
    return Service()


def show_clocks(pairs):
    st.caption('Stessa direzione già calcolata. Confronto tra l’orario effettivo e il secondo 04 del minuto. Ricezione entro 3 secondi in entrambi i casi.')
    if pairs.empty:
        st.info('WAIT · Nessuna proposta confrontabile.')
        return
    if pairs.allineato.eq(False).any():
        st.warning('STOP · Il registro originale e i prezzi non coincidono. Verifica gli archivi.')
        return
    table=clocks.counts(pairs)
    compact=[]
    for r in table.itertuples():
        compact.append({'Fase':f'{r.minuti} min' if r.minuti else 'Inizio',
                        'Casi':r.finestre,'Base':r.base,'A 04 s':r.quarto,'Entrambi':r.entrambi})
    st.dataframe(pd.DataFrame(compact),hide_index=True)
    st.caption('Casi con archivio disponibile per entrambi gli orari. Le altre colonne contano le verifiche possibili, inclusi i pari. Nessuna misura di guadagno o accuratezza.')
    gate=clocks.pilot(pairs)
    st.write(gate['status'])
    st.caption(f"Archivio verificabile per {gate['complete']}/200 proposte iniziali. Con tutti i prezzi validi alle tre scadenze, {gate['base']} all’orario base e {gate['quarto']} al secondo 04.")
    st.caption('Controllo tecnico separato sulle prime 200 proposte, inclusi i WAIT dovuti solo al prezzo. Serve un archivio completo e almeno 160 casi validi con un aumento rispetto alla base per valutare la variante.')


path=DB
if not external:
    offline68()
    with st.expander('Registri storici 6.5 e 6.6'):
        source=st.file_uploader('Registro a 60 s · simulazione.csv della 6.5 o 6.6',type=['csv'])
        extra=st.file_uploader('Facoltativo · quotazioni.csv o tick.csv della stessa prova',type=['csv'])
        if source is not None:
            try:
                past=pd.read_csv(BytesIO(source.getvalue()),float_precision='round_trip')
                if past.empty or past.model.isna().any():
                    raise ValueError('Modello assente')
                ticks=None if extra is None else pd.read_csv(BytesIO(extra.getvalue()),float_precision='round_trip')
                for num,(_,g) in enumerate(past.groupby('model'),1):
                    checked=audit_old(g)
                    a=summary(checked).iloc[0]
                    st.write(f'Modello {num} · 1 minuto · {a.wins} corrette su {a.n} · {a.missing} non verificabili')
                    if ticks is not None:
                        show_clocks(clocks.compare_clock(checked,ticks))
                st.caption('Verifica separata. Il registro originale resta invariato.')
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                st.warning('Controlla il formato, gli orari, i punteggi e gli esiti dei CSV.')
    key=os.getenv('TWELVE_DATA_API_KEY') or st.text_input('Chiave Twelve Data',type='password')
    key=key.strip()
    if not key:
        st.info('Per una nuova raccolta ferma eventuali altre simulazioni sulla stessa chiave. Per controllare uno ZIP apri la verifica qui sopra.')
        st.stop()
    path='data/rx68-'+hashlib.sha256(key.encode()).hexdigest()+'.sqlite'
    svc=service68(path)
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
        d=pd.read_sql_query('SELECT * FROM decisions ORDER BY slot DESC LIMIT 1',db)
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
            st.metric('Simulazione · Gradient Boosting',r.signal)
            st.caption(r.reason or 'Verifica a 60 s dal calcolo. Segnale già registrato.')
        else:
            st.write('WAIT · In attesa del prossimo calcolo')
    else:
        st.metric('Simulazione','WAIT')
    if h:
        st.caption(f'{h[1]} · Connessioni aperte dall’avvio {h[2]}')
    if active and progress:
        live,history,missing=progress
        st.progress((61-missing)/61,text=f'Modello GB · {61-missing}/61 minuti validi')
        st.caption(f'Diretta {live} · Storico {history} · Mancanti {missing}')
        if missing:
            st.caption('Recupero automatico. Servono almeno 2 minuti completi in diretta. Il tempo dipende dalle pause e dallo storico disponibile.')
        else:
            st.caption('Finestra del modello completa. Il rientro richiede 67 barre. Servono anche prezzi recenti e il superamento della soglia.')
        st.caption(f'Prossimo controllo tra circa {60-int(now)%60} s')
    if not logs.empty:
        with closing(sqlite3.connect(path)) as read:
            closures=read.execute("SELECT cause FROM diagnostics WHERE at>=? AND cause LIKE 'Chiusura %'",(now-300,)).fetchall()
        count=len(closures)
        durations=[x[0].split(' · ')[1].split(' ')[0] for x in closures if ' · ' in x[0]]
        repeats=sum(30<=float(v)<=32 for v in durations)
        if repeats>=3:
            st.warning(f'Si ripetono chiusure dopo circa 31 secondi ({repeats} negli ultimi 5 minuti). Verifica che ci sia una sola raccolta sulla chiave. Causa da confermare.')
        elif count:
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

    if len(d):
        st.caption('Il registro viene salvato sul server. Scarica lo ZIP prima di cambiare versione o server.')


def report():
    db=database(path)
    try:
        model=db.execute('SELECT model FROM observations66 ORDER BY slot DESC LIMIT 1').fetchone()
        if not model:
            st.info('In attesa della prima decisione.')
            return
        model=model[0]
        from shadow67 import comparison
        st.subheader("Stesso segnale, 30 secondi dopo")
        st.caption("Primi 200 segnali per strategia. Un solo flusso. Il ritardo sposta anche la scadenza.")
        for strategy in ('gb','ema'):
            n,covers,details=comparison(db,model,strategy)
            with st.expander(NAMES[strategy]+" · "+str(n)+"/200",expanded=strategy=='gb'):
                st.write(f"Tutte le scadenze verificabili, pari inclusi · subito {covers[0]}/{n} · dopo 30 s {covers[1]}/{n}")
                if strategy=='gb':
                    for label,c in zip(['Subito','Dopo 30 s'],covers):
                        if c+200-n<160:
                            st.warning(label+" · soglia tecnica di 160/200 irraggiungibile")
                        elif n==200:
                            st.write(label+" · soglia tecnica raggiunta")
                st.caption("Corrette sui soli casi valutabili a entrambi gli orari, esclusi i pari.")
                for h,total,a,b,s0,s1 in details:
                    if total:
                        st.write(f"**{h} min** · subito {a}/{total} · dopo 30 s {b}/{total}")
                        st.caption(f"Sempre SELL {s0} e {s1} · sempre BUY {total-s0} e {total-s1} su {total}")
                    else:
                        st.caption(f"{h} min · nessun confronto disponibile")
        st.subheader('Verifica delle previsioni originali')
        st.caption('Ogni riga confronta le tre durate sugli stessi segnali con tre esiti diversi dal pareggio. Le righe di strategie diverse possono usare minuti diversi.')
        st.button('Aggiorna statistiche')
        # This block runs only on full rerun, not on the three-second price update.
        rows=pd.read_sql_query("""SELECT slot, model, issued, strategy, signal, minutes,
              outcome, entry, exit, vol30, score FROM trials66 WHERE model=? ORDER BY slot, minutes""",
              db,params=(model,))
        if rows.empty:
            return
        counts=summary(rows)
        def fmt(hits,n):
            return f'{100*hits/n:.1f}%'.replace('.',',') if n else '—'
        compact=[]
        for key,label in NAMES.items():
            a=counts[counts.strategy==key].sort_values('minutes')
            if len(a)==3:
                compact.append({'Strategia':label,'Casi':int(a.common_n.iloc[0]),
                    **{f'{r.minutes} m':fmt(r.common_wins,r.common_n) for r in a.itertuples()}})
        st.dataframe(pd.DataFrame(compact),hide_index=True)
        st.caption('Modello '+model+' · I punteggi non sono percentuali affidabili. Nessun rendimento calcolato.')
        check=gate66(rows,time.time())
        st.write(check['status'])
        st.caption(f"Controllo iniziale · {check['pilot_ok']} verificabili su {check['pilot_n']} scaduti. Servono almeno 160 su 200 a tutte le durate, pareggi inclusi.")
        with st.expander('Controllo a 30 giorni'):
            st.write('Prova principale del Gradient Boosting contro sempre BUY, sempre SELL e inversione. Le altre strategie sono esplorative.')
            st.write(f"{check['n']} casi comuni · {check['days']} giorni UTC · {check['coverage']:.1%} di segnali verificabili alle tre scadenze")
            if check['end'] is not None:
                end=pd.Timestamp(check['end'],unit='s',tz='UTC').tz_convert('Europe/Rome')
                st.caption('Fine della finestra a Roma il '+end.strftime('%d/%m/%Y alle %H:%M'))
            if check['table'].low_pp.notna().any():
                st.dataframe(check['table'].round(2),hide_index=True)
                st.caption('Differenze in punti percentuali con intervalli simultanei esplorativi al 95%.')
        with st.expander('Esiti ed esclusioni per durata'):
            key=st.selectbox('Strategia',list(NAMES),format_func=NAMES.get)
            for r in counts[counts.strategy==key].itertuples():
                st.write(f'**{r.minutes} min · {fmt(r.wins,r.n)}** su {r.n} valutabili')
                st.caption(f'{r.wins} corrette · {r.losses} errate · {r.ties} pari · {r.missing} non verificabili · {r.pending} in attesa · {r.wait} WAIT')
                st.caption(f'Sempre BUY {fmt(r.buy_wins,r.n)} · Sempre SELL {fmt(r.sell_wins,r.n)} sugli stessi casi')
            st.caption('La tabella in alto usa solo i casi comuni alle tre scadenze.')
            if key in ['gb','rf']:
                x=rows[(rows.strategy==key)&(rows.minutes==1)&rows.outcome.isin(['Corretta','Errata'])]
                hi=x[(x.score>=.9)|(x.score<=.1)]
                if len(hi):
                    st.write(f"Punteggio direzionale almeno 0,90 · a un minuto {sum(hi.outcome=='Corretta')} corretti su {len(hi)}.")
        with st.expander('Qualità · confronto degli orari'):
            if st.button('Confronta le prime 200 proposte'):
                try:
                    show_clocks(clocks.from_db(db,model))
                except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                    st.warning('Dati da controllare. Confronto sospeso.')
        with st.expander('Registro e download'):
            st.write('Il pacchetto completo include tutte le quotazioni conservate su disco, anche quelle scartate dal filtro degli orari.')
            st.caption('Usa il pulsante Prepara archivio completo nella schermata principale.')
            if st.button('Prepara analisi per ora e volatilità'):
                hour,vol=breakdown(rows)
                st.caption('Controllo descrittivo. Volatilità degli ultimi 30 minuti in unità di 0,0001 sui rendimenti logaritmici.')
                st.download_button('Ore UTC',hour.to_csv(index=False),'ore.csv')
                st.download_button('Volatilità',vol.to_csv(index=False),'volatilita.csv')
            if st.button('Prepara registro a 1 minuto'):
                legacy=pd.read_sql_query('SELECT * FROM decisions ORDER BY slot DESC',db)
                for col in ['slot','issued','due','entry_ts','entry_rx','exit_ts','exit_rx']:
                    legacy[col]=pd.to_datetime(legacy[col],unit='s',utc=True)
                st.download_button('Registro CSV',legacy.to_csv(index=False),'simulazione.csv')
    finally:
        db.close()


dashboard()
live68(path)
saved=st.session_state.get('export68')
if st.button('Prepara archivio completo',type='primary'):
    db=database(path)
    try:
        saved=(path,archive(db))
        st.session_state['export68']=saved
    finally:
        db.close()
if saved and saved[0]==path:
    st.download_button('Scarica archivio completo',saved[1],'EURUSD-68.zip',mime='application/zip')
    st.caption('Per includere dati successivi premi di nuovo Prepara archivio completo.')
if st.toggle('Statistiche avanzate e confronto delle altre strategie'):
    report()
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

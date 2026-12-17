from contextlib import closing
from threading import Lock,Thread
import time
import pandas as pd
import streamlit as st
import lab70 as lab
from panel69 import start
from demo69 import connect,setup,total

@st.cache_resource
def single70():
    return Lock(),[]

def launch():
    lock,threads=single70()
    with lock:
        if not threads or not threads[0].is_alive():
            threads[:]=[Thread(target=lab.run,daemon=True)]
            threads[0].start()

def label(i):
    r,f,h=lab.ARMS[i]
    return f'{r} · {h} min · {f}'

@st.fragment(run_every=5)
def dashboard70():
    with closing(connect()) as d:
        setup(d)
        lab.init(d)
        if total(d)<1000:start()
        now=time.time()
        state=d.execute('select t,error from health70').fetchone()
        last,pairs=d.execute('select max(t),count(distinct s) from ticks where t>?',(now-25,)).fetchone()
        scans=d.execute('select count(*) from scan70 where phase=1').fetchone()[0]
        lock=d.execute('select arm,locked from lock70').fetchone()
        rows=lab.stats(d,1)
        test=lab.stats(d,2)
        minutes=d.execute('select count(distinct slot) from trials70').fetchone()[0]
        warm=d.execute('select count(distinct cast(t/60 as integer)) from ticks where t>=? and t<? group by s order by 1 desc limit 1',(int(now//60)*60-1260,int(now//60)*60)).fetchone()
    w,l=(test[0][2] or 0,test[0][3] or 0) if test else (0,0)
    done=w+l
    if done<lab.GOAL:
        launch()
        if state and state[1]:st.error('Errore di calcolo · '+state[1])
        elif last and state and now-min(last,state[0])<15:
            st.success(f'7.0 in ascolto · {pairs}/10 coppie negli ultimi 25 s · ultimo dato {int(now-last)} s fa')
        else:st.warning('Attendo quotazioni recenti · riconnessione automatica')
    if not lock:
        st.subheader('1 · Confronto delle 24 varianti')
        target=lab.WINDOW+max(0,(scans-lab.WINDOW+299)//300)*300
        st.progress(min(1.,scans/target),text=f'{scans} / {target} minuti valutati · {minutes} minuti con segnali')
        if not scans:st.caption(f'Storico disponibile · {warm[0] if warm else 0}/21 minuti. Serve almeno una coppia con prezzi recenti e serie completa.')
        st.caption('La verifica su 1.000 nuovi esiti inizierà dopo la selezione. Più varianti possono osservare lo stesso movimento.')
    else:
        st.subheader('2 · Verifica su dati nuovi')
        st.write(label(lock[0]))
        st.progress(min(1.,done/lab.GOAL),text=f'{done} / 1.000 esiti · obiettivo 60%')
        st.write(f'{w} corrette · {l} errate'+(f' · {w/done:.1%}' if done else ''))
        if test:
            a,k,_,_,tie,miss,net,pending=test[0]
            st.caption(f'{tie or 0} pari · {miss} mancanti · {pending} in corso'+(f' · {net:+.2f} pip medi dopo spread' if net is not None else ''))
        if done>=lab.GOAL:st.info('Test terminato · '+('almeno 60% osservato' if w>=600 else 'sotto il 60%'))
    if rows:
        data=[]
        for i,k,ok,ko,tie,miss,net,pending in rows:
            n=(ok or 0)+(ko or 0)
            data.append([label(i),n,round(100*ok/n,2) if n else None,round(net,3) if net is not None else None,ok or 0,ko or 0,tie or 0,miss,pending])
        st.dataframe(pd.DataFrame(data,columns=['Selezione','Esiti','% giuste','Pip medi netti','Giuste','Errate','Pari','Mancanti','In corso']),hide_index=True)
    with st.expander('Regole e archivio 7.0'):
        st.write('Slancio, ritorno alla media, ripresa dopo una correzione e rottura dei massimi o minimi. Ogni regola viene provata a 1, 3 e 5 minuti in versione base e filtrata.')
        st.write('Filtro dalle 06 alle 20 UTC, movimento medio tra 0,25 e 4 pip al minuto, spread massimo 2 pip e al massimo doppio del movimento medio. Conta lo spread osservato alla decisione.')
        st.write('Una posizione simulata alla volta per variante. Quotazioni indicative FXCM successive alla decisione e alla scadenza, con 8 s di tolleranza. Precisione sul prezzo medio, pari e mancanti esclusi. Pip dopo spread, prima di commissioni e slittamento.')
        st.write('Dopo 1.200 minuti valutati servono almeno tre varianti con 100 esiti ciascuna e massimo 10% di dati mancanti. Se necessario si aggiungono blocchi di 300 minuti. Vince il limite inferiore di Wilson al 95% più alto, usato solo per ordinare. A parità prevalgono i pip medi. La prova finale è separata.')
        st.caption('La sospensione del server interrompe la raccolta. Se il disco viene cancellato il registro va perso. Il CSV contiene solo simulazioni concluse o mancanti, tempi Unix e prezzi in decimi di pip.')
        if st.button('Prepara CSV 7.0'):
            with closing(connect()) as d:
                st.session_state.csv70=pd.read_sql_query("select * from trials70 where status in ('chiusa','mancante') order by slot,arm",d).to_csv(index=False)
        if 'csv70' in st.session_state:st.download_button('Scarica copia 7.0',st.session_state.csv70,'Nikolli-FX-70.csv','text/csv')

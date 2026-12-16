"""Compact status view for desktop and phone."""
from contextlib import closing
from io import BytesIO
import pandas as pd
import streamlit as st
from audit68 import load_zip, snapshot, RULES


def summary68(pilot, details, key):
    n=pilot[0]['Scaduti']
    if not any(row['Corrette']+row['Errate']+row['Escluse']+row['Pari']+row['Attesa'] for row in details):
        st.info("In attesa del primo segnale del modello principale.")
        return
    st.progress(n/200, text=f"{n} di 200 segnali arrivati all’ultima scadenza")
    st.caption('Controllo tecnico sui primi 200 segnali. Obiettivo di 160 con tutte e tre le scadenze verificabili, pari inclusi.')
    if pilot[0]['Obiettivo']=='Irraggiungibile':
        st.warning('Copertura insufficiente. Anche con tutti i prossimi esiti validi, il metodo originale non può raggiungere 160 su 200.')
    elif n==200:
        st.info('Controllo tecnico completato. La copertura da sola non dimostra efficacia.')
    st.dataframe(pd.DataFrame([{'Metodo':p['Metodo'],'Completi':f"{p['Completi']}/{n}",'Soglia':p['Obiettivo']} for p in pilot]),hide_index=True)
    st.caption('Il metodo Primo prezzo cambia gli orari. I suoi risultati restano separati.')
    label=st.radio('Esiti del modello principale',RULES,index=0,horizontal=True,key='method68_'+key)
    st.caption({
        RULES[0]:'Ultima quotazione ricevuta entro la scadenza, con età massima di 3 secondi.',
        RULES[1]:'Stesso ingresso. Se il prezzo finale è escluso, cerca l’ultimo valido nei 3 secondi prima della scadenza.',
        RULES[2]:'Lo stesso segnale viene misurato spostando ingresso e uscita di 30 secondi.',
        RULES[3]:'Prova esplorativa. Attende il primo prezzo valido fino a 8 secondi dopo il segnale. La durata parte da lì. L’uscita può tardare fino ad altri 8 secondi.'
    }[label])
    subset=[d for d in details if d['Metodo']==label]
    for v in subset:
        st.markdown(f"**{v['Minuti']} min　{v['Precisione']}**　 ·　{v['Corrette']} corrette su {v['Corrette']+v['Errate']}")
        st.caption(f"{v['Errate']} errate · {v['Pari']} pari · {v['Escluse']} escluse · {v['Attesa']} in attesa"+
            (f" · {v['Recuperate']} recuperate" if label==RULES[1] else ''))
    st.caption('Percentuali su tutte le previsioni con direzione verificata. Pari, esclusioni e attese sono indicati a parte.')
    chosen=next(p for p in pilot if p['Metodo']==label)
    num=chosen['Comuni']
    if num:
        st.write(f"Confronto sugli stessi {num} segnali senza pareggi alle tre durate")
        st.caption(' · '.join(f"{h} min  {chosen[str(h)+' min']}/{num}" for h in (1,3,5)))
    st.caption('Solo simulazione. La precisione non misura il guadagno.')


def offline68():
    with st.expander('Verifica un archivio ZIP senza avviare il bot'):
        file=st.file_uploader('Archivio completo EUR/USD 6.7 o 6.8',type=['zip'],key='zip68')
        if file is not None:
            try:
                with closing(load_zip(BytesIO(file.getvalue()))) as db:
                    pilot,details=snapshot(db)
                st.success('Esiti controllati sulle quotazioni dell’archivio.')
                summary68(pilot,details,'offline')
                st.download_button('Scarica riepilogo CSV',pd.DataFrame(details).to_csv(index=False,sep=';').encode('utf-8-sig'),'Riepilogo68.csv','text/csv')
            except Exception:
                st.error('Verifica non riuscita. Usa lo ZIP completo di una sola simulazione 6.7 o 6.8, con dati coerenti e meno di 180 MB decompressi.')


@st.fragment(run_every='30s')
def live68(path):
    import sqlite3
    with closing(sqlite3.connect(path,timeout=10)) as db:
        m=db.execute('SELECT model FROM observations66 ORDER BY slot DESC LIMIT 1').fetchone()
        if not m:
            return
        st.subheader('Verifica automatica')
        st.caption('Gradient Boosting · aggiornamento ogni 30 secondi')
        summary68(*snapshot(db,m[0]),'live')

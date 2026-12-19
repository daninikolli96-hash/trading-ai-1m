from contextlib import closing
import time
import pandas as pd
import streamlit as st
from rientro90 import Monitor,connect,install,GOAL,session

@st.cache_resource
def monitor90():
    return Monitor()

@st.fragment(run_every=5)
def dashboard90():
    with closing(connect()) as d:
        install(d)
        svc=monitor90()
        now=time.time()
        n=d.execute('select count(distinct s) from ticks where t between ? and ? and t-stamp between 0 and 5',(now-12,now)).fetchone()[0]
        df=pd.read_sql_query('select * from test90 order by slot desc',d)
    win=int((df.mid>0).sum())
    loss=int((df.mid<0).sum())
    done=win+loss
    st.subheader('Rientro a 5 minuti')
    if done>=GOAL:st.success('Test concluso · 1.000 esiti direzionali')
    elif svc.error or not svc.thread.is_alive() or (svc.pulse and now-svc.pulse>15):
        st.error('Monitor interrotto o in ritardo · '+svc.error)
    elif not svc.pulse:st.info('Avvio monitor…')
    else:
        stamp=time.strftime('%H:%M:%S',time.gmtime(svc.pulse))
        st.caption(f'Monitor 9.0 attivo · {stamp} UTC · {n}/10 coppie aggiornate negli ultimi 12 s')
        if svc.state=='In corso' and len(df):
            row=df.iloc[0]
            st.info(f"Simulazione · {row.s} · {'BUY' if row.side==1 else 'SELL'} · {row.status}")
        elif not session(now):st.info('WAIT · Finestra di test da lunedì a venerdì, 06–19 UTC')
        elif not n:st.warning('WAIT · In attesa di quotazioni FXCM recenti')
        else:st.info('WAIT · Servono 21 minuti consecutivi e tutti i filtri soddisfatti')
    st.progress(min(1.,done/GOAL),text=f'{done} / 1.000 nuove previsioni valutate · obiettivo 60%')
    a,b,c=st.columns(3)
    a.metric('Precisione',f'{win/done:.1%}' if done else '—')
    b.metric('Corrette',win)
    c.metric('Errate',loss)
    closed=df[df.status=='chiusa']
    st.caption(f"Pari {int((df.mid==0).sum())} · Mancanti {int((df.status=='mancante').sum())} · In corso {int(df.status.isin(['attesa','aperta']).sum())}")
    if len(closed):
        st.write(f"Dopo lo spread · {closed.net.sum():+.2f} pip totali · {closed.net.mean():+.2f} medi · {(closed.net>0).sum()} in utile")
    with st.expander('Regole e registro 9.0'):
        st.write('Confronto fra 10 coppie nei primi 15 secondi del minuto. Rientro verso la media di 21 chiusure, vicino al minimo o massimo, con filtri su trend, volatilità e spread. Una simulazione alla volta.')
        st.write('Ingresso sul primo prezzo fresco successivo, uscita dopo 300 secondi. Tolleranza di 8 secondi. Precisione sul prezzo medio, esclusi pari e dati mancanti. Pip calcolati sui prezzi di acquisto e vendita, senza commissioni o slittamento. I pip di coppie diverse non equivalgono a euro.')
        if len(df):
            df['Ora italiana']=pd.to_datetime(df.issued,unit='s',utc=True).dt.tz_convert('Europe/Rome').dt.strftime('%d/%m %H:%M:%S')
            df['Verso']=df.side.map({1:'BUY',-1:'SELL'})
            st.dataframe(df[['Ora italiana','s','Verso','status','mid','net']].head(25),hide_index=True)
            st.download_button('Scarica registro 9.0',df.to_csv(index=False).encode(),'rientro90.csv','text/csv')

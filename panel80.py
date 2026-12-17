import streamlit as st
import pandas as pd
import time,threading,json
from contextlib import closing
from zones80 import run80,install,connect,SYMS

@st.cache_resource
def service80():
    return threading.Lock(),[]

def launch():
    lock,threads=service80()
    with lock:
        if not threads or not threads[0].is_alive():
            threads[:]=[threading.Thread(target=run80,daemon=True)]
            threads[0].start()

def levels(r):
    s=r['s']
    precision=3 if s.endswith('JPY') else 5
    def fmt(x):return f'{x/10**precision:.{precision}f}'
    items=[('TP '+str(i+1)+(' ✓' if i<r['hits'] else ''),v,'#008477') for i,v in enumerate(r['targets'])]
    items.extend([('Ingresso',r['entry'],'#2369b5'),('Stop iniziale',r['sl'],'#ad3f29')])
    items.sort(key=lambda i:-i[1])
    html='<div style="background:#102538;padding:14px;border-radius:12px;color:white">'
    for name,v,color in items:
        if r['stop']==v and v!=r['sl']:name+=' · Stop aggiornato'
        html+=f'<div style="padding:5px 10px;margin:3px 0;border-left:5px solid {color};background:#19364c">{name}<b style="float:right">{fmt(v)}</b></div>'
    st.markdown(html+'</div>',unsafe_allow_html=True)
    st.caption(f"Zona {fmt(r['lo'])} – {fmt(r['hi'])} · Supporto {fmt(r['support'])} · Resistenza {fmt(r['resistance'])}")

@st.fragment(run_every=5)
def dashboard80():
    with closing(connect()) as db:
        install(db)
        pulse=db.execute('select t,n,ready,err from pulse80').fetchone()
        records=[json.loads(r[0]) for r in db.execute('select payload from zones80 order by slot desc')]
    launch()
    if pulse and pulse[3]:st.error('Errore 8.0 · '+pulse[3])
    elif pulse and time.time()-pulse[0]<15:
        st.success(f'8.0 attiva · ultimo prezzo {int(time.time()-pulse[0])} s fa')
        st.caption(f'Coppie con storico pronto · {pulse[1]}/10 a 1 min · {pulse[2]}/10 a 5 min')
    else:st.info('8.0 · Attendo dati aggiornati dal flusso FXCM')
    st.caption('Zone di supporto e resistenza · 4 uscite parziali · Nessuna scadenza fissa')
    shown=[]
    for tf in (1,5):
        group=[r for r in records if r['tf']==tf]
        closed=[r for r in group if r['state']=='chiusa']
        win=sum(r['pips']>0 for r in closed)
        pct=f'{win/len(closed):.1%}' if closed else '—'
        net=sum(r['pips'] for r in closed)
        active=sum(r['state']=='aperta' for r in group)
        shown.append([f'{tf} min',active,len(closed),pct,round(net,2)])
    st.dataframe(pd.DataFrame(shown,columns=['Candele','Aperte','Chiuse','In utile','Pip dopo spread']),hide_index=True)
    st.caption(f"{sum(r['state']=='scartata' for r in records)} ingressi scartati · {sum(r['state']=='incompleta' for r in records)} incompleti · {sum(r['state']=='attesa' for r in records)} in attesa")
    active=[r for r in records if r['state']=='aperta']
    last=[r for r in records if r['state']=='chiusa']
    if not active and not last:st.info('Nessuna simulazione ancora eseguita. Il bot attende un rimbalzo vicino a una zona e controlla lo spread al prezzo successivo.')
    for r in active+last[:1]:
        name=f"{r['s']} · {r['tf']} min · {'Rialzo' if r['side']==1 else 'Ribasso'} · {r['state']}"
        with st.expander(name,expanded=bool(active and r==active[0])):
            levels(r)
            st.write(f"Obiettivi raggiunti {r['hits']}/4 · Pip realizzati {r['pips']:+.2f}")
    with st.expander('Regole e archivio 8.0'):
        st.write('Il bot identifica gli estremi di 20 candele completate e cerca un rimbalzo nella candela successiva. Dopo la conferma attende un nuovo prezzo con spread non superiore a un terzo della distanza dallo stop. Una simulazione per coppia e per durata delle candele.')
        st.write('Lo stop iniziale dipende dagli estremi e dalla volatilità. Ogni obiettivo chiude il 25% a una, due, tre e quattro volte il rischio iniziale. Dopo il primo lo stop passa al prezzo di entrata, poi avanza di un livello alla volta.')
        st.write('Prezzi indicativi campionati. Possibili movimenti non osservati tra i campioni. Lo stop usa il prezzo rilevato, gli obiettivi il livello stabilito. Oltre 60 secondi senza prezzo valido la prova aperta è incompleta. Commissioni escluse. La percentuale conta le simulazioni chiuse in utile. Il registro può andare perso se il server viene ripristinato.')
        if records:
            st.caption('Archivio in secondi Unix e decimi di pip. La colonna pips è espressa in pip.')
            st.download_button('Scarica registro 8.0',pd.DataFrame(records).to_csv(index=False),'Nikolli-FX-80.csv','text/csv')

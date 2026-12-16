import time,threading,streamlit as st,pandas as pd
from contextlib import closing
from demo69 import connect,setup,run69

@st.cache_resource
def lock69():
 return threading.Lock(),[]

def start():
 lock,threads=lock69()
 with lock:
  if not threads or not threads[0].is_alive():
   threads[:]=[threading.Thread(target=run69,daemon=True)]
   threads[0].start()

@st.fragment(run_every=5)
def dashboard69():
 with closing(connect()) as db:
  setup(db)
  now=time.time()
  slot=int(now//60)*60
  t,n=db.execute('select max(t),count(distinct s) from ticks where t>?',(now-25,)).fetchone()
  raw=db.execute('select distinct s,cast(t/60 as integer) from ticks where t>=? and t<?',(slot-3660,slot)).fetchall()
  last=db.execute('select info from log where t>? order by t desc limit 1',(now-90,)).fetchone()
  d=pd.read_sql_query("select * from decisions where status!='passa' order by slot desc",db)
  count=db.execute('select count(*) from decisions').fetchone()[0]
 if len(d.mid.dropna().loc[lambda x:x!=0])<1000:start()
 ok=int((d.mid>0).sum())
 ko=int((d.mid<0).sum())
 done=ok+ko
 minutes={}
 for sym,m in raw:minutes.setdefault(sym,set()).add(m)
 lengths=[]
 for seen in minutes.values():
  x=slot//60-1
  while x in seen:x-=1
  lengths.append(slot//60-1-x)
 warm=max(lengths,default=0)
 if done>=1000:st.success('Prova conclusa · 1.000 esiti direzionali')
 elif t and now-t<12:
  st.success(f'Ricezione attiva · {n}/10 coppie negli ultimi 25 s · ultimo dato {int(now-t)} s fa')
 else:
  st.warning('In attesa di prezzi recenti. Riconnessione automatica.'+(' Ultimo errore · '+last[0] if last else ''))
 st.progress(min(done/1000,1.0),text=f'{done} / 1.000 esiti direzionali · obiettivo 60%')
 if warm<61 and done<1000:
  st.info(f'Preparazione · {warm}/61 minuti consecutivi sulla coppia più completa. I minuti mancanti interrompono la serie.')
 elif done<1000:st.write(f'Modello pronto · {lengths.count(61)} coppie con storico completo')
 a,b,c=st.columns(3)
 a.metric('Precisione',f'{ok/done:.1%}' if done else '—')
 b.metric('Corrette',ok)
 c.metric('Errate',ko)
 st.caption(f"{count} valutazioni · {len(d)} segnali · {sum(d.mid==0)} pari · {sum(d.status=='mancante')} mancanti · {sum(d.status.isin(['attesa','aperta']))} in corso")
 if d.net.notna().any():st.write(f'Media dopo lo spread · {d.net.mean():+.2f} pip per simulazione')
 with st.expander('Come funziona la prova e registro CSV'):
  st.write('FXCM · prezzi indicativi campionati ogni 3 secondi. Una sola coppia alla volta, scelta tra quelle disponibili nei primi 9 secondi del minuto. Soglie 0,40 e 0,60. Ingresso sulla prima quotazione aggiornata dopo il calcolo e uscita dopo 60 secondi, con 8 secondi di tolleranza per ciascuna rilevazione.')
  st.write('La precisione usa il prezzo medio ed esclude pari e dati mancanti. I pip includono lo spread, prima di commissioni e slittamento. Il campionamento e l’ingresso differiscono dalla prova storica.')
  st.caption('Registro condiviso su questo server. La sospensione del server interrompe la prova e la cancellazione del disco azzera i dati. Orari CSV in secondi Unix, prezzi in decimi di pip.')
  closed=d[d.status.isin(['chiusa','mancante'])]
  st.download_button('Scarica esiti demo',closed.to_csv(index=False).encode(),'prova69.csv','text/csv')
  if not closed.empty:st.dataframe(closed.head(10),hide_index=True)

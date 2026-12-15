import os
import json
import time
import threading
from collections import deque
import hashlib
import websocket
from datetime import datetime, timezone
import pandas as pd
import altair as alt
import requests
import streamlit as st
from streamlit_autorefresh import st_autorefresh

st.set_page_config(page_title="Trading AI 1M", page_icon="📈", layout="wide")
st.title("📈 Trading AI 1M · 6.1")
st.caption("Dashboard mobile EUR/USD · timeframe 1 minuto · solo segnali informativi e simulazione.")

with st.sidebar:
    st.header("Impostazioni")
    api_key = st.text_input(
        "Chiave API Twelve Data",
        value=os.getenv("TWELVE_DATA_API_KEY", ""),
        type="password",
        help="La chiave viene usata per richiedere i dati di mercato. Non condividerla."
    )
    symbol = st.selectbox("Mercato", ["EUR/USD", "GBP/USD", "USD/JPY"])
    capital = st.number_input("Capitale virtuale (€)", min_value=10.0, max_value=100000.0, value=100.0, step=10.0)
    risk_pct = st.slider("Rischio teorico per operazione (%)", 0.25, 2.0, 1.0, 0.25)
    st.caption("Nessun ordine viene inviato. Il saldo è soltanto virtuale.")

# Refresh the dashboard every 60 seconds while the page is open.
st_autorefresh(interval=5_000, key="market_refresh")

@st.cache_data(ttl=60, show_spinner=False)
def get_data(key, pair):
    if not key:
        return None, "Inserisci una chiave API Twelve Data nel pannello Impostazioni."
    try:
        r = requests.get(
            "https://api.twelvedata.com/time_series",
            params={"symbol": pair, "interval": "1min", "outputsize": 200,
                    "timezone": "UTC", "apikey": key},
            timeout=20,
        )
        r.raise_for_status()
        payload = r.json()
        if "values" not in payload:
            return None, payload.get("message", str(payload))
        df = pd.DataFrame(payload["values"])
        for c in ["open", "high", "low", "close"]:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df["datetime"] = pd.to_datetime(df["datetime"], utc=True)
        return df.sort_values("datetime").reset_index(drop=True), None
    except Exception as e:
        return None, "Errore richiesta dati"

def indicators(df):
    d = df.copy()
    d["ema9"] = d.close.ewm(span=9, adjust=False).mean()
    d["ema21"] = d.close.ewm(span=21, adjust=False).mean()
    change = d.close.diff()
    gain = change.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-change.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, float("nan"))
    d["rsi"] = (100 - 100 / (1 + rs)).mask((loss == 0) & (gain > 0), 100).mask((loss == 0) & (gain == 0), 50)
    macd = d.close.ewm(span=12, adjust=False).mean() - d.close.ewm(span=26, adjust=False).mean()
    d["macd"] = macd
    d["macd_signal"] = macd.ewm(span=9, adjust=False).mean()
    tr = pd.concat([d.high-d.low, (d.high-d.close.shift()).abs(),
                    (d.low-d.close.shift()).abs()], axis=1).max(axis=1)
    d["atr"] = tr.rolling(14).mean()
    return d

def make_signal(row):
    score, reasons = 0, []
    if row.ema9 > row.ema21:
        score += 1; reasons.append("EMA 9 sopra EMA 21")
    else:
        score -= 1; reasons.append("EMA 9 sotto EMA 21")
    if row.macd > row.macd_signal:
        score += 1; reasons.append("MACD sopra il segnale")
    else:
        score -= 1; reasons.append("MACD sotto il segnale")
    if 50 < row.rsi < 68:
        score += 1; reasons.append("RSI in fascia rialzista")
    elif 32 < row.rsi < 50:
        score -= 1; reasons.append("RSI in fascia ribassista")
    else:
        reasons.append("RSI in zona estrema/neutra")
    if score >= 2:
        return "BUY", min(90, 50 + abs(score)*13), " · ".join(reasons)
    if score <= -2:
        return "SELL", min(90, 50 + abs(score)*13), " · ".join(reasons)
    return "WAIT", 0, " · ".join(reasons)

# One connection per active session; closes after inactivity.
class Feed:
    def __init__(self, key, pair):
        self.lock = threading.Lock()
        self.ticks = {}
        self.events = deque(maxlen=20000)
        self.status = "Connessione in corso"
        self.last = None
        self.active = time.monotonic()
        self.stop = False
        self.ws = None
        self.key, self.pair = key, pair
        self.connections = 0
        self.last_heartbeat = 0.0
        self.online = False
        self.total_events = 0
        self.last_receipt = None
        threading.Thread(target=self.run, daemon=True).start()
        threading.Thread(target=self.watch, daemon=True).start()
    def set_status(self,s):
        with self.lock: self.status=s
    def on_open(self, ws):
        with self.lock:
            self.connections += 1
            self.online = True
            self.status = "Connesso; attesa sottoscrizione"
            self.last_heartbeat = time.monotonic()
        ws.send(json.dumps({"action":"subscribe","params":{"symbols":self.pair}}))
    def on_close(self, *args):
        with self.lock:
            self.online=False
            self.status="Connessione chiusa"
    def run(self):
        backoff=2
        while not self.stop and time.monotonic()-self.active<90:
            ws=websocket.WebSocketApp("wss://ws.twelvedata.com/v1/quotes/price?apikey=" + self.key,
                on_open=self.on_open, on_message=self.message,
                on_error=lambda ws,e:self.set_status("Errore di connessione"), on_close=self.on_close)
            self.ws=ws
            try:
                ws.run_forever(ping_interval=20,ping_timeout=10)
            except Exception:
                self.set_status("Errore di connessione")
            with self.lock: self.online=False
            if self.stop: break
            time.sleep(backoff)
            backoff=min(backoff*2,30)
    def close(self):
        self.stop=True
        if self.ws is not None: self.ws.close()
    def watch(self):
        while not self.stop and time.monotonic()-self.active<90:
            time.sleep(1)
            ws=self.ws
            if self.online and ws is not None and time.monotonic()-self.last_heartbeat>=10:
                try:
                    ws.send(json.dumps({"action":"heartbeat"}))
                    self.last_heartbeat=time.monotonic()
                except Exception:
                    ws.close()
        self.close()
    def message(self,ws,msg):
        try:
            x=json.loads(msg)
            if x.get("event")=="price":
                if x.get('symbol') != self.pair: return
                t=pd.Timestamp(float(x["timestamp"]),unit="s",tz="UTC")
                price=float(x["price"]); minute=t.floor("min")
                received=pd.Timestamp.now(tz="UTC")
                if not 0<price<float('inf') or t>received+pd.Timedelta(seconds=2): return
                with self.lock:
                    if self.last is not None and t < self.last[0]: return
                    self.last=(t,price); self.status="Prezzi ricevuti"
                    self.last_receipt=received
                    self.total_events+=1
                    self.events.append((t,price,received))
                    a=self.ticks.setdefault(minute,[price,price,price,price])
                    a[1]=max(a[1],price); a[2]=min(a[2],price); a[3]=price
                    if len(self.ticks)>200: self.ticks.pop(min(self.ticks))
            elif x.get("event")=="subscribe-status":
                self.set_status("Sottoscrizione: "+str(x.get("status","ricevuta")))
        except Exception: self.set_status("Messaggio non interpretabile")

if not api_key: st.info("Inserisci la chiave API nelle impostazioni."); st.stop()
if st.session_state.get("feed_id") != (api_key,symbol) or "feed" not in st.session_state or not hasattr(st.session_state.feed, "total_events") or st.session_state.feed.stop:
    if "feed" in st.session_state:
        old=st.session_state.feed; old.stop=True
        if old.ws is not None: old.ws.close()
    st.session_state.feed=Feed(api_key,symbol); st.session_state.feed_id=(api_key,symbol)
feed=st.session_state.feed
feed.active=time.monotonic()
with feed.lock:
    last=feed.last; status=feed.status; ticks={k:v.copy() for k,v in feed.ticks.items()}
    receipt=feed.last_receipt; total=feed.total_events; connections=feed.connections
    diagnostic_events=list(feed.events); online=feed.online
st.write("WebSocket: "+status)
now=pd.Timestamp.now(tz="UTC")
if last:
    age=(now-last[0]).total_seconds()
    st.metric("Ultimo prezzo WebSocket",f"{last[1]:.5f}")
    st.metric("Età ultimo prezzo",f"{age:.1f} s")
else: st.info("In attesa del primo prezzo WebSocket. Se non arriva, verifica accesso trial e mercato.")
if st.button("Riconnetti WebSocket"):
    feed.close(); del st.session_state.feed; st.rerun()
st.subheader("Diagnostica quotazioni")
st.write(f"Connessione: {'aperta' if online else 'in riconnessione'} · connessioni avviate: {connections}")
st.write(f"Prezzi ricevuti nella sessione: {total}")
recent=[(t,p,r) for t,p,r in diagnostic_events if 0<=(now-r).total_seconds()<=60]
st.metric("Aggiornamenti negli ultimi 60 s",len(recent))
if receipt is not None and last is not None:
    st.metric("Ritardo alla ricezione",f"{(receipt-last[0]).total_seconds():.1f} s")
    st.metric("Tempo senza nuovi prezzi",f"{(now-receipt).total_seconds():.1f} s")
    st.caption("Età del prezzo = ritardo alla ricezione + tempo trascorso senza nuove quotazioni. Non sono la stessa cosa.")
if len(diagnostic_events)>=2:
    gaps=[(b[2]-a[2]).total_seconds() for a,b in zip(diagnostic_events[:-1],diagnostic_events[1:]) if (now-b[2]).total_seconds()<=300]
    if gaps:
        import statistics
        st.write(f"Intervallo mediano tra aggiornamenti (ultimi 5 min): {statistics.median(gaps):.1f} s")
if diagnostic_events:
    diag=pd.DataFrame(diagnostic_events[-300:],columns=["Ora prezzo UTC","Prezzo","Ricezione UTC"])
    diag["Ritardo ricezione s"]=(diag["Ricezione UTC"]-diag["Ora prezzo UTC"]).dt.total_seconds()
    st.download_button("Esporta diagnostica quotazioni CSV",diag.to_csv(index=False).encode(),"diagnostica_quotazioni.csv","text/csv")
st.caption("Heartbeat applicativo ogni 10 secondi e riconnessione automatica in caso di disconnessione. Nessun segnale su dati scaduti.")
df,err=get_data(api_key,symbol)
if err: st.error("Dati storici non disponibili"); st.stop()
with feed.lock:
    last=feed.last; ticks={k:v.copy() for k,v in feed.ticks.items()}
now=pd.Timestamp.now(tz="UTC")
if ticks:
    live=pd.DataFrame([[k,*v] for k,v in ticks.items()],columns=["datetime","open","high","low","close"])
    # Exclude first partial minute and current unfinished minute.
    live=live[(live.datetime>min(ticks)) & (live.datetime<now.floor("min"))]
    df=pd.concat([df,live]).drop_duplicates("datetime",keep="last").sort_values("datetime")
df=df[df.datetime<now.floor("min")]
st.caption("Aggiornamento: "+now.strftime("%H:%M:%S UTC"))
d = indicators(df).dropna()
if len(d) < 40:
    st.error("Dati insufficienti per calcolare gli indicatori.")
    st.stop()

# Analizza la penultima candela, per evitare quella ancora in formazione.
row = d.iloc[-1]
signal, score, why = make_signal(row)
# Distinguish stale quotes, missing minutes and incomplete initial minute.
expected = now.floor("min") - pd.Timedelta(minutes=1)
reason = None
if not last:
    reason = "Nessun prezzo WebSocket ricevuto."
elif not 0 <= (now-last[0]).total_seconds() <= 15:
    reason = "Ultimo prezzo WebSocket troppo vecchio (oltre 15 secondi)."
elif row.datetime != expected:
    reason = "Ultima candela chiusa non disponibile: attesa " + str(expected)
elif expected not in ticks:
    reason = "Nessun tick WebSocket nel minuto precedente."
elif expected == min(ticks):
    reason = "Primo minuto parziale: attesa del prossimo minuto completo."
st.caption(f"Minuti WebSocket ricevuti: {len(ticks)} · ultimo minuto: {max(ticks) if ticks else 'nessuno'}")
if reason:
    signal, score, why = "WAIT", 0, reason
price, atr = float(row.close), float(row.atr)
risk_amount = capital * risk_pct / 100

a, b, c = st.columns(3)
a.metric(symbol, f"{price:.5f}")
b.metric("Segnale", signal)
c.metric("Concordanza indicatori", f"{(score-50)//13}/3" if signal != "WAIT" else ("Dati non validati" if reason else "Non concordi"))
colors = {"BUY":"green", "SELL":"red", "WAIT":"orange"}
st.markdown(f":{colors[signal]}[**{signal} — segnale sperimentale**]")
st.caption("Il punteggio è una regola euristica, NON una probabilità di successo.")
st.subheader("Motivazione")
st.write(why)
st.write("Candela analizzata (UTC): " + str(row.datetime))
st.metric("Rischio teorico impostato", f"€{risk_amount:.2f}", help="Solo simulazione; non è una raccomandazione d'investimento.")

# Track only signals actually observed during this browser session.
if "observations" not in st.session_state:
    st.session_state.observations = {}
obs = st.session_state.observations
stamp = row.datetime
now = pd.Timestamp.now(tz="UTC")
# Candle timestamps denote opening times; next candle must be closed.
closed = d[d.datetime + pd.Timedelta(minutes=1) <= now]
for (pair, t), item in obs.items():
    if pair != symbol or item["Esito"] != "In attesa":
        continue
    match = closed[closed.datetime == t + pd.Timedelta(minutes=1)]
    if not match.empty:
        end = float(match.iloc[0].close)
        delta = end - item["Prezzo"]
        item["Esito"] = "Pari" if delta == 0 else ("Corretto" if (delta > 0) == (item["Segnale"] == "BUY") else "Errato")
    elif now > t + pd.Timedelta(minutes=5):
        item["Esito"] = "Non verificabile"
if signal != "WAIT" and pd.Timedelta(minutes=1) <= now-stamp < pd.Timedelta(minutes=2):
    obs.setdefault((symbol, stamp), {"Mercato":symbol,"Candela UTC":str(stamp),"Segnale":signal,"Prezzo":price,"Esito":"In attesa"})
else:
    st.caption("Nessun nuovo segnale registrato se la candela non è recente o il segnale è WAIT.")
st.subheader("Verifica segnali — sessione corrente")
seconds = 60 - now.second
st.caption(f"Prossima candela tra circa {seconds} secondi al momento dell'aggiornamento. Non è un timer live.")
history = pd.DataFrame(list(obs.values()), columns=["Mercato","Candela UTC","Segnale","Prezzo","Esito"])
wins = int((history.Esito == "Corretto").sum())
losses = int((history.Esito == "Errato").sum())
st.metric("Previsioni registrate", len(history))
st.metric("Corrette", wins)
st.metric("Errate", losses)
st.metric("In attesa", int((history.Esito == "In attesa").sum()))
st.metric("Accuratezza osservata", f"{100*wins/(wins+losses):.1f}%" if wins+losses else "Non disponibile")
st.metric("Punti virtuali (+1/-1)", wins-losses)
st.caption("Confronto tra chiusure consecutive, non prezzi eseguibili. WAIT non viene conteggiato. Nessun profitto reale.")
if not history.empty:
    st.dataframe(history, use_container_width=True)
    st.download_button("Esporta verifica CSV", history.to_csv(index=False).encode(), "verifica.csv", "text/csv")
else:
    st.info("In attesa del primo segnale BUY o SELL recente.")
st.caption("Lo storico resta nella sessione aperta; può perdersi alla chiusura o al riavvio. Esportalo prima di uscire.")

st.subheader("Test storico separato — ultime 100 candele")
st.caption("Simulazione retrospettiva, non segnali ricevuti in diretta. Non include costi o ritardi.")
results = []
for i in range(max(0,len(d)-101),len(d)-1):
    r, nxt = d.iloc[i], d.iloc[i+1]
    if nxt.datetime-r.datetime != pd.Timedelta(minutes=1): continue
    sig, _, _ = make_signal(r)
    if sig == "WAIT": continue
    delta = nxt.close-r.close
    if delta == 0: continue
    results.append((delta>0)==(sig=="BUY"))
st.metric("Segnali storici valutati",len(results))
st.metric("Accuratezza storica",f"{100*sum(results)/len(results):.1f}%" if results else "Non disponibile")

# Independent historical research: fixed candidates, chronological holdout.
def research_frame(raw):
    z = raw.sort_values("datetime").drop_duplicates("datetime").copy()
    z = z.dropna(subset=["open", "high", "low", "close"])
    z = indicators(z).reset_index(drop=True)
    z["decision"] = z.datetime + pd.Timedelta(minutes=1)
    # Higher timeframes include only full, completed groups of minute bars.
    for minutes in (5, 15):
        grouped = z.set_index("datetime").close.resample(f"{minutes}min", label="right", closed="left").agg(["last", "count"])
        grouped = grouped[grouped["count"] == minutes].copy()
        grouped["trend"] = grouped["last"].ewm(span=9, adjust=False, min_periods=21).mean() - grouped["last"].ewm(span=21, adjust=False, min_periods=21).mean()
        trend = grouped[["trend"]].rename(columns={"trend":f"trend{minutes}"})
        z = pd.merge_asof(z.sort_values("decision"), trend, left_on="decision", right_index=True, direction="backward", tolerance=pd.Timedelta(minutes=minutes-1))
    z["next_delta"] = z.close.shift(-1)-z.close
    z["consecutive"] = z.datetime.shift(-1)-z.datetime == pd.Timedelta(minutes=1)
    z["originale"] = [make_signal(r)[0] if pd.notna(r.rsi) else "WAIT" for r in z.itertuples()]
    z["tre_indicatori"] = "WAIT"
    z.loc[(z.ema9>z.ema21)&(z.macd>z.macd_signal)&z.rsi.between(50,68,inclusive="neither"), "tre_indicatori"] = "BUY"
    z.loc[(z.ema9<z.ema21)&(z.macd<z.macd_signal)&z.rsi.between(32,50,inclusive="neither"), "tre_indicatori"] = "SELL"
    z["multi_tf"] = z.originale.where(((z.originale=="BUY")&(z.trend5>0)&(z.trend15>0))|((z.originale=="SELL")&(z.trend5<0)&(z.trend15<0)), "WAIT")
    z["momentum"] = "WAIT"
    delta=z.close.diff()
    contiguous=z.datetime.diff()==pd.Timedelta(minutes=1)
    z.loc[contiguous&(delta>0),"momentum"]="BUY"
    z.loc[contiguous&(delta<0),"momentum"]="SELL"
    z["sempre_rialzo"]="BUY"
    return z

def research_metrics(frame, col):
    x=frame[frame.consecutive & frame.next_delta.notna() & frame[col].isin(["BUY","SELL"])]
    correct=int(((x.next_delta>0)&(x[col]=="BUY") | (x.next_delta<0)&(x[col]=="SELL")).sum())
    wrong=int(((x.next_delta<0)&(x[col]=="BUY") | (x.next_delta>0)&(x[col]=="SELL")).sum())
    ties=len(x)-correct-wrong
    return {"Segnali":len(x),"Corretti":correct,"Errati":wrong,"Pari":ties,"Accuratezza":correct/(correct+wrong) if correct+wrong else None,"Valutabili":correct+wrong}

def research_report(raw):
    z=research_frame(raw)
    if len(z)<800: raise ValueError("Servono almeno 800 candele per questo confronto.")
    # Fixed chronological split, discard any label crossing the boundary.
    cut=int(len(z)*.7)
    training=z.iloc[350:cut-1].copy()
    testing=z.iloc[cut:-1].copy()
    strategies={"originale":"EMA / MACD / RSI (attuale)","tre_indicatori":"Tre indicatori concordi", "multi_tf":"Filtro trend 5 e 15 min", "momentum":"Direzione minuto precedente", "sempre_rialzo":"Riferimento: sempre rialzo"}
    train={k:research_metrics(training,k) for k in strategies}
    eligible=[k for k in ("originale","tre_indicatori","multi_tf","momentum") if train[k]["Valutabili"]>=100]
    selected=max(eligible,key=lambda k:train[k]["Accuratezza"]) if eligible else None
    rows=[]
    for k,name in strategies.items():
        v=research_metrics(testing,k); a=train[k]["Accuratezza"]
        rows.append({"Strategia":name,"Scelta sul 70%":k==selected,"N. sviluppo":train[k]["Valutabili"],"Acc. sviluppo (%)":round(100*a,1) if a is not None else None,"N. verifica":v["Valutabili"],"Corretti":v["Corretti"],"Errati":v["Errati"],"Pari":v["Pari"],"Acc. verifica (%)":round(100*v["Accuratezza"],1) if v["Accuratezza"] is not None else None})
    return pd.DataFrame(rows),len(z),str(testing.datetime.iloc[0]),str(testing.datetime.iloc[-1]),strategies.get(selected,"Nessuna: campione insufficiente")

st.subheader("Laboratorio storico — fino a 5.000 candele")
st.caption("Ricerca didattica separata dal WebSocket. Nessuna modifica automatica alla strategia live. Selezione sul primo 70% dei dati; verifica cronologica sul restante 30%. I primi 350 minuti servono per inizializzare gli indicatori.")
if st.button("Avvia test storico 5.000 candele", key="run_research"):
    try:
        resp=requests.get("https://api.twelvedata.com/time_series",params={"symbol":symbol,"interval":"1min","outputsize":5000,"timezone":"UTC","apikey":api_key},timeout=30)
        resp.raise_for_status(); payload=resp.json()
        if "values" not in payload: raise ValueError("Il fornitore non ha restituito le candele richieste. Verifica piano e crediti.")
        raw=pd.DataFrame(payload["values"])
        raw["datetime"]=pd.to_datetime(raw.datetime,utc=True)
        for c in ("open","high","low","close"): raw[c]=pd.to_numeric(raw[c],errors="coerce")
        # Avoid potentially provisional recent bars in historical research.
        raw=raw[raw.datetime+pd.Timedelta(minutes=3)<=pd.Timestamp.now(tz="UTC")]
        st.session_state["research_result"]=(symbol,research_report(raw))
        st.session_state["ml_raw"]=raw; st.session_state["ml_symbol"]=symbol
    except ValueError as e:
        st.error("Test non completato: " + (str(e) if str(e).startswith(("Servono almeno","Il fornitore")) else "formato dati non valido"))
    except Exception:
        st.error("Test non completato: richiesta dati o calcolo non riusciti. Nessun risultato inventato.")
if "research_result" in st.session_state and st.session_state.research_result[0]==symbol:
    table,n,start,end,chosen=st.session_state.research_result[1]
    st.metric("Candele effettive",n)
    st.write("Strategia selezionata sul periodo di sviluppo: "+chosen)
    st.caption("Verifica UTC: "+start+" — "+end)
    st.dataframe(table,use_container_width=True,hide_index=True)
    st.download_button("Esporta confronto CSV",table.to_csv(index=False).encode(),"confronto_storico.csv","text/csv")
    st.caption("Accuratezza = corretti / (corretti + errati). Pari e WAIT esclusi dal denominatore; i pari sono mostrati separatamente. Nessun costo, spread, ritardo o prezzo eseguibile simulato. Il riferimento sempre rialzo aiuta a distinguere una tendenza del mercato da una possibile capacità predittiva. Il periodo di verifica non è un test in diretta e non va usato ripetutamente per scegliere i parametri.")
else:
    st.info("Premi Avvia test storico per ottenere il confronto; non si aggiorna automaticamente e non consuma crediti aggiuntivi finché non lo richiedi.")

# Independent ML research only. No live model or orders.
def ml_features(raw, require_target=True):
    import numpy as np
    z = raw.sort_values('datetime').drop_duplicates('datetime').dropna(subset=['open','high','low','close']).copy().reset_index(drop=True)
    z = z[(z[['open','high','low','close']] > 0).all(axis=1)].reset_index(drop=True)
    # Reset rolling features at every gap; do not pretend weekend/missing data is contiguous.
    seg = z.datetime.diff().ne(pd.Timedelta(minutes=1)).cumsum()
    blocks=[]
    for _, g in z.groupby(seg, sort=False):
        g=g.copy(); c=g.close; r=np.log(c).diff()
        for k in (1,2,3,5,10,15,30): g[f'ret{k}']=np.log(c/c.shift(k))
        for k in (5,15,30,60):
            g[f'vol{k}']=r.rolling(k).std()
            g[f'trend{k}']=c/c.ewm(span=k,adjust=False,min_periods=k).mean()-1
            lo=g.low.rolling(k).min(); hi=g.high.rolling(k).max()
            g[f'range_pos{k}']=(c-lo)/(hi-lo).replace(0,np.nan)
        g['body']=(c-g.open)/g.open
        g['range']=(g.high-g.low)/g.open
        g['upper_wick']=(g.high-g[['open','close']].max(axis=1))/g.open
        g['lower_wick']=(g[['open','close']].min(axis=1)-g.low)/g.open
        g['hour_sin']=np.sin(2*np.pi*(g.datetime.dt.hour*60+g.datetime.dt.minute)/1440)
        g['hour_cos']=np.cos(2*np.pi*(g.datetime.dt.hour*60+g.datetime.dt.minute)/1440)
        g['next_delta']=c.shift(-1)-c
        g['target_time']=g.datetime.shift(-1)
        blocks.append(g)
    if not blocks: raise ValueError('Nessuna candela valida.')
    z=pd.concat(blocks,ignore_index=True)
    features=[x for x in z.columns if x.startswith(('ret','vol','trend','range_pos'))]+['body','range','upper_wick','lower_wick','hour_sin','hour_cos']
    z=z.replace([np.inf,-np.inf],np.nan).dropna(subset=features+(['next_delta','target_time'] if require_target else [])).reset_index(drop=True)
    return z,features

def ml_report(raw):
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    z, cols=ml_features(raw)
    if len(z)<1000: raise ValueError('Servono almeno 1.000 esempi consecutivi validi dopo il riscaldamento degli indicatori.')
    a,b=int(len(z)*.6),int(len(z)*.8)
    # Purge labels crossing boundaries. Train and validation never see holdout labels.
    train=z.iloc[:a].copy(); val=z.iloc[a:b].copy(); test=z.iloc[b:].copy()
    train=train[train.target_time<val.datetime.iloc[0]]
    val=val[val.target_time<test.datetime.iloc[0]]
    fit=train[train.next_delta!=0]
    y=(fit.next_delta>0).astype(int)
    if y.nunique()!=2: raise ValueError('Il campione di addestramento non contiene entrambe le direzioni.')
    majority=1 if y.mean()>=.5 else -1
    models={
      'Regressione logistica':make_pipeline(StandardScaler(),LogisticRegression(C=.1,max_iter=500)),
      'Random forest':RandomForestClassifier(n_estimators=100,max_depth=5,min_samples_leaf=40,random_state=42,n_jobs=1),
      'Gradient boosting':HistGradientBoostingClassifier(max_iter=70,max_leaf_nodes=7,min_samples_leaf=40,l2_regularization=2,random_state=42)
    }
    def preds(p,threshold):
        return np.where(p>=threshold,1,np.where(p<=1-threshold,-1,0))
    def metric(frame,pred):
        actual=np.sign(frame.next_delta.to_numpy()); active=pred!=0; valid=active & (actual!=0)
        n=int(valid.sum()); wins=int(((actual==pred)&valid).sum()); losses=n-wins
        up=int(((actual==1)&valid).sum()); down=n-up
        ref=up if majority==1 else down
        return {'n':n,'wins':wins,'losses':losses,'ties':int((active&(actual==0)).sum()),'coverage':float(active.mean()),'acc':wins/n if n else None,'ref':ref/n if n else None,'up':up/n if n else None,'down':down/n if n else None}
    candidates=[]
    for name,m in models.items():
        m.fit(fit[cols],y)
        p=m.predict_proba(val[cols])[:,1]
        for threshold in (.5,.55,.60):
            v=metric(val,preds(p,threshold))
            if v['n']>=100 and v['coverage']>=.15:
                # Selection on validation only; compare with strongest simple direction on identical rows.
                candidates.append((v['acc']-max(v['up'],v['down']),v['n'],name,threshold,v))
    if not candidates: raise ValueError('Nessun modello ha almeno 100 esiti valutabili e copertura del 15% in validazione.')
    _,_,name,th,v=max(candidates,key=lambda x:(x[0],x[1]))
    selected=models[name]
    # Only the single preselected model is evaluated on the final holdout.
    p=selected.predict_proba(test[cols])[:,1]
    direction=preds(p,th); t=metric(test,direction)
    allref=metric(test,np.full(len(test),majority))
    def pc(x): return round(100*x,2) if x is not None else None
    summary=pd.DataFrame([{'Modello':name,'Soglia interna':th,'Campione':part,'Valutabili':m['n'],'Corretti':m['wins'],'Errati':m['losses'],'Pari':m['ties'],'Copertura (%)':pc(m['coverage']),'Accuratezza (%)':pc(m['acc']),'Rif. maggioranza train (%)':pc(m['ref']),'Sempre rialzo, stessi istanti (%)':pc(m['up']),'Sempre ribasso, stessi istanti (%)':pc(m['down'])} for part,m in [('Validazione',v),('Test finale',t)]])
    details=pd.DataFrame({'Candela UTC':test.datetime.astype(str).to_numpy(),'Esito UTC':test.target_time.astype(str).to_numpy(),'Variazione successiva':test.next_delta.to_numpy(),'Direzione modello':np.where(direction==1,'Rialzo',np.where(direction==-1,'Ribasso','WAIT'))})
    return summary, details, len(z), len(fit), len(val), len(test), str(test.datetime.iloc[0]),str(test.datetime.iloc[-1]), pc(allref['acc'])

st.subheader('Laboratorio machine learning — 5.0')
st.caption('Tre modelli reali, solo ricerca storica. Divisione cronologica 60% addestramento, 20% validazione, 20% verifica finale. La soglia è scelta in validazione, non sul test. Nessun segnale live viene modificato.')
if st.button('Avvia laboratorio IA',key='run_ml'):
    try:
        raw=st.session_state.get('ml_raw')
        if raw is None or st.session_state.get('ml_symbol')!=symbol:
            resp=requests.get('https://api.twelvedata.com/time_series',params={'symbol':symbol,'interval':'1min','outputsize':5000,'timezone':'UTC','apikey':api_key},timeout=30)
            resp.raise_for_status(); payload=resp.json()
            if 'values' not in payload: raise ValueError('Il fornitore non ha restituito le candele richieste.')
            raw=pd.DataFrame(payload['values']); raw['datetime']=pd.to_datetime(raw.datetime,utc=True)
            for col in ('open','high','low','close'): raw[col]=pd.to_numeric(raw[col],errors='coerce')
            raw=raw[raw.datetime+pd.Timedelta(minutes=3)<=pd.Timestamp.now(tz='UTC')]
            st.session_state['ml_raw']=raw; st.session_state['ml_symbol']=symbol
        with st.spinner('Addestramento e verifica cronologica…'):
            st.session_state['ml_result']=(symbol,ml_report(raw))
    except ValueError as exc:
        st.error('Test non completato: '+str(exc) if str(exc).startswith(('Servono','Il fornitore','Nessun','Nessuna','Il campione')) else 'Test non completato: dati non validi.')
    except Exception:
        st.error('Test non completato. Verifica le dipendenze e il collegamento dati.')
if 'ml_result' in st.session_state and st.session_state.ml_result[0]==symbol:
    summary,details,total,ntrain,nval,ntest,start,end,baseline=st.session_state.ml_result[1]
    st.write(f'Esempi validi: {total} · addestramento senza pari: {ntrain} · validazione: {nval} · test: {ntest}')
    st.caption('Periodo test UTC: '+start+' — '+end)
    st.dataframe(summary,use_container_width=True,hide_index=True)
    final=summary.iloc[-1]
    if final['Valutabili']:
        st.metric('Accuratezza test finale',f"{final['Accuratezza (%)']:.1f}%")
        st.write(f"Esiti valutabili: {final['Valutabili']} · Corretti: {final['Corretti']} · Errati: {final['Errati']}")
        st.caption(f'Riferimento maggioranza addestramento su tutto il test: {baseline}%')
        if final['Valutabili']<100 or final['Accuratezza (%)']<=max(final['Sempre rialzo, stessi istanti (%)'],final['Sempre ribasso, stessi istanti (%)']):
            st.warning('Nessun vantaggio dimostrato rispetto ai riferimenti semplici, oppure campione troppo piccolo.')
        else:
            st.info('Risultato preliminare superiore ai riferimenti sul campione. Non dimostra robustezza o redditività.')
    st.download_button('Esporta risultati IA CSV',summary.to_csv(index=False).encode(),'risultati_ia.csv','text/csv')
    st.download_button('Esporta dettagli test IA CSV',details.to_csv(index=False).encode(),'dettagli_test_ia.csv','text/csv')
    st.caption('I periodi possono sovrapporsi ai test precedenti: la verifica non è un campione completamente nuovo rispetto all’intero progetto. Servono dati futuri indipendenti. Pari esclusi dall’accuratezza; WAIT escluso. Le soglie non sono probabilità calibrate. Nessun costo o prezzo eseguibile; nessun ordine reale.')



# Forward-only experiment: a fresh, fixed model per session; no orders.
def frozen_gradient(raw, cutoff):
    from sklearn.ensemble import HistGradientBoostingClassifier
    raw=raw[raw.datetime+pd.Timedelta(minutes=1)<=cutoff].copy()
    z,cols=ml_features(raw)
    fit=z[z.next_delta!=0]
    y=(fit.next_delta>0).astype(int)
    if len(fit)<1000 or y.nunique()!=2:
        raise ValueError('Campione insufficiente per il modello fisso.')
    model=HistGradientBoostingClassifier(max_iter=70,max_leaf_nodes=7,min_samples_leaf=40,l2_regularization=2,random_state=42)
    model.fit(fit[cols],y)
    digest=hashlib.sha256(pd.util.hash_pandas_object(raw.sort_values('datetime')[['datetime','open','high','low','close']],index=False).values.tobytes()).hexdigest()[:16]
    return {'model':model,'cols':cols,'cutoff':cutoff,'created':pd.Timestamp.now(tz='UTC'),'id':digest,'n':len(fit),'threshold':.6,'rows':[],'last_minute':None}

def settle_forward(rows, events, now):
    for r in rows:
        if r['Esito']!='In attesa': continue
        deadline=r['Scadenza UTC']; limit=deadline+pd.Timedelta(seconds=15)
        candidates=[(t,p,received) for t,p,received in events if deadline<=t<=limit and t<=received+pd.Timedelta(seconds=2) and deadline<=received<=limit and 0<=(received-t).total_seconds()<=15]
        if candidates:
            t,p,received=min(candidates,key=lambda x:(x[0],x[2]))
            r['Prezzo finale']=p; r['Ora prezzo finale UTC']=t; r['Ricezione finale UTC']=received
            r['Esito']='Pari' if p==r['Prezzo ingresso'] else ('Corretto' if (p>r['Prezzo ingresso'])==(r['Segnale']=='BUY') else 'Errato')
        elif now>limit:
            r['Esito']='Non verificabile'

st.subheader('Esperimento IA in diretta — 6.1')
st.caption('Solo simulazione. Modello Gradient Boosting fisso, soglia 0,60 scelta in precedenza. Nuovo addestramento sullo storico disponibile, non la replica esatta del modello del test 5.0. Nessuna ottimizzazione sui risultati futuri.')
slot='forward_v61_'+symbol
if slot not in st.session_state and st.button('Avvia modello IA fisso',key='start_'+symbol):
    try:
        resp=requests.get('https://api.twelvedata.com/time_series',params={'symbol':symbol,'interval':'1min','outputsize':5000,'timezone':'UTC','apikey':api_key},timeout=30)
        resp.raise_for_status(); payload=resp.json()
        if 'values' not in payload: raise ValueError('Dati storici non disponibili.')
        raw=pd.DataFrame(payload['values']); raw['datetime']=pd.to_datetime(raw.datetime,utc=True)
        for col in ('open','high','low','close'): raw[col]=pd.to_numeric(raw[col],errors='coerce')
        cutoff=pd.Timestamp.now(tz='UTC').floor('min')-pd.Timedelta(minutes=2)
        with st.spinner('Addestramento una tantum…'):
            st.session_state[slot]=frozen_gradient(raw,cutoff)
    except Exception:
        st.error('Addestramento non riuscito: verifica disponibilità delle 5.000 candele e librerie. Non è stato avviato alcun esperimento.')
if slot in st.session_state:
    exp=st.session_state[slot]
    with feed.lock:
        events=list(feed.events); live_last=feed.last
    stamp_now=pd.Timestamp.now(tz='UTC')
    settle_forward(exp['rows'],events,stamp_now)
    st.caption(f"Modello {exp['id']} · {exp['n']} esempi di addestramento · avviato {exp['created']} · nessun riaddestramento automatico")
    st.caption('Verifica 60 secondi dal momento della registrazione, con primo prezzo ricevuto entro 15 secondi dalla scadenza. Non sono prezzi eseguibili; eventuali ritardi sono registrati.')
    minute=stamp_now.floor('min'); previous=minute-pd.Timedelta(minutes=1)
    note=''; direction='WAIT'
    if not live_last or not 0<=(stamp_now-live_last[0]).total_seconds()<=15:
        note='Prezzo WebSocket assente o troppo vecchio.'
    elif reason or row.datetime!=previous:
        note=reason or 'Candela precedente non disponibile.'
    elif previous<exp['created'].ceil('min'):
        note='In attesa della prima candela interamente successiva all’addestramento.'
    elif exp['last_minute']==minute:
        note='Minuto già valutato: nessuna seconda previsione.'
    elif stamp_now.second>15:
        note='Finestra iniziale del minuto superata.'
    else:
        features,cols=ml_features(df[df.datetime<minute],require_target=False)
        current=features[features.datetime==previous]
        if current.empty:
            note='Indicatori non disponibili: mancano candele consecutive.'
        else:
            probability=float(exp['model'].predict_proba(current[exp['cols']])[:,1][0])
            direction='BUY' if probability>=exp['threshold'] else ('SELL' if probability<=1-exp['threshold'] else 'WAIT')
            exp['last_minute']=minute
            note='Soglia interna del modello; non probabilità di vincita calibrata.'
            if direction!='WAIT':
                exp['rows'].append({'Modello':exp['id'],'Mercato':symbol,'Ora decisione UTC':stamp_now,'Candela UTC':previous,'Ora prezzo ingresso UTC':live_last[0],'Prezzo ingresso':live_last[1],'Segnale':direction,'Score rialzo':probability,'Scadenza UTC':stamp_now+pd.Timedelta(seconds=60),'Prezzo finale':None,'Ora prezzo finale UTC':None,'Ricezione finale UTC':None,'Esito':'In attesa','Segnale tradizionale':signal})
    st.write('Stato esperimento: '+direction+' — '+note)
    hist=pd.DataFrame(exp['rows'])
    wins=sum(r['Esito']=='Corretto' for r in exp['rows']); losses=sum(r['Esito']=='Errato' for r in exp['rows'])
    st.metric('Previsioni IA registrate',len(exp['rows']))
    st.metric('Corrette IA',wins); st.metric('Errate IA',losses)
    st.metric('Accuratezza IA in diretta',f'{wins/(wins+losses):.1%}' if wins+losses else 'Non disponibile')
    st.write('Pari:',sum(r['Esito']=='Pari' for r in exp['rows']),'· In attesa:',sum(r['Esito']=='In attesa' for r in exp['rows']),'· Non verificabili:',sum(r['Esito']=='Non verificabile' for r in exp['rows']))
    if not hist.empty:
        st.dataframe(hist,use_container_width=True,hide_index=True)
        st.download_button('Esporta verifica IA in diretta CSV',hist.to_csv(index=False).encode(),'verifica_ia_diretta.csv','text/csv')
    st.caption('Modello e registro restano nella sessione Streamlit; non sono persistenti. Esporta il CSV prima di chiudere. Non ricaricare manualmente la pagina. Nessun collegamento a broker.')
else:
    st.info('Avvia il modello fisso per raccogliere nuove osservazioni. Nessun segnale IA retroattivo viene registrato.')

st.subheader("Grafico — ultime 100 candele")
plot = d[["datetime", "close", "ema9", "ema21"]].tail(100).melt(id_vars="datetime", var_name="Serie", value_name="Prezzo")
chart = alt.Chart(plot).mark_line().encode(x=alt.X("datetime:T", title="Ora"), y=alt.Y("Prezzo:Q", scale=alt.Scale(zero=False), axis=alt.Axis(format=".5f")), color="Serie:N", tooltip=["datetime:T", "Serie:N", alt.Tooltip("Prezzo:Q", format=".5f")]).properties(height=300)
st.altair_chart(chart, use_container_width=True)
st.subheader("Livelli tecnici illustrativi (ATR)")
st.write(f"ATR(14): {atr:.5f}")
st.write(f"BUY: stop indicativo {price-atr:.5f} · target indicativo {price+1.5*atr:.5f}")
st.write(f"SELL: stop indicativo {price+atr:.5f} · target indicativo {price-1.5*atr:.5f}")

st.subheader("Ultime candele")
st.dataframe(d[["datetime","open","high","low","close","ema9","ema21","rsi","macd"]].tail(12), use_container_width=True)
st.download_button("Scarica storico CSV", d.to_csv(index=False).encode("utf-8"), "storico_eurusd_1m.csv", "text/csv")

st.warning("Questo è un indicatore didattico, non un sistema predittivo validato. Il timeframe 1 minuto è molto rumoroso; spread, commissioni, slippage e ritardi possono annullare i movimenti. Non effettua ordini reali, non invia notifiche push e non garantisce guadagni.")

import os
import json
import time
import threading
import websocket
from datetime import datetime, timezone
import pandas as pd
import altair as alt
import requests
import streamlit as st
from streamlit_autorefresh import st_autorefresh

st.set_page_config(page_title="Trading AI 1M", page_icon="📈", layout="wide")
st.title("📈 Trading AI 1M · 3.1")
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
    d["rsi"] = 100 - 100 / (1 + rs)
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
        self.status = "Connessione in corso"
        self.last = None
        self.active = time.monotonic()
        self.stop = False
        self.ws = websocket.WebSocketApp("wss://ws.twelvedata.com/v1/quotes/price?apikey=" + key,
            on_open=lambda ws: ws.send(json.dumps({"action":"subscribe","params":{"symbols":pair}})),
            on_message=self.message, on_error=lambda ws,e: self.set_status("Errore di connessione"),
            on_close=lambda *args: self.set_status("Connessione chiusa"))
        threading.Thread(target=lambda: self.ws.run_forever(ping_interval=20,ping_timeout=10),daemon=True).start()
        threading.Thread(target=self.watch,daemon=True).start()
    def set_status(self,s):
        with self.lock: self.status=s
    def watch(self):
        while not self.stop and time.monotonic()-self.active < 90:
            time.sleep(5)
        self.ws.close()
    def message(self,ws,msg):
        try:
            x=json.loads(msg)
            if x.get("event")=="price":
                t=pd.Timestamp(float(x["timestamp"]),unit="s",tz="UTC")
                price=float(x["price"]); minute=t.floor("min")
                with self.lock:
                    if self.last is not None and t < self.last[0]: return
                    self.last=(t,price); self.status="Prezzi ricevuti"
                    a=self.ticks.setdefault(minute,[price,price,price,price])
                    a[1]=max(a[1],price); a[2]=min(a[2],price); a[3]=price
                    if len(self.ticks)>200: self.ticks.pop(min(self.ticks))
            elif x.get("event")=="subscribe-status":
                self.set_status("Sottoscrizione: "+str(x.get("status","ricevuta")))
        except Exception: self.set_status("Messaggio non interpretabile")

if not api_key: st.info("Inserisci la chiave API nelle impostazioni."); st.stop()
if st.session_state.get("feed_id") != (api_key,symbol) or "feed" not in st.session_state:
    if "feed" in st.session_state: st.session_state.feed.stop=True; st.session_state.feed.ws.close()
    st.session_state.feed=Feed(api_key,symbol); st.session_state.feed_id=(api_key,symbol)
feed=st.session_state.feed
feed.active=time.monotonic()
with feed.lock:
    last=feed.last; status=feed.status; ticks={k:v.copy() for k,v in feed.ticks.items()}
st.write("WebSocket: "+status)
now=pd.Timestamp.now(tz="UTC")
if last:
    age=(now-last[0]).total_seconds()
    st.metric("Ultimo prezzo WebSocket",f"{last[1]:.5f}")
    st.metric("Età ultimo prezzo",f"{age:.1f} s")
else: st.info("In attesa del primo prezzo WebSocket. Se non arriva, verifica accesso trial e mercato.")
if st.button("Riconnetti WebSocket"):
    feed.stop=True; feed.ws.close(); del st.session_state.feed; st.rerun()
df,err=get_data(api_key,symbol)
if err: st.error("Dati storici non disponibili"); st.stop()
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
c.metric("Concordanza indicatori", f"{(score-50)//13}/3" if signal != "WAIT" else "Non concordi")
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

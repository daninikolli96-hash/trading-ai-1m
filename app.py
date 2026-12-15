import os
from datetime import datetime, timezone
import pandas as pd
import altair as alt
import requests
import streamlit as st
from streamlit_autorefresh import st_autorefresh

st.set_page_config(page_title="Trading AI 1M", page_icon="📈", layout="wide")
st.title("📈 Trading AI 1M · 2.1")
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
st_autorefresh(interval=60_000, key="market_refresh")

@st.cache_data(ttl=50, show_spinner=False)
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
        return None, str(e)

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

st.caption("Ultimo aggiornamento: " + datetime.now(timezone.utc).strftime("%H:%M:%S UTC"))
df, err = get_data(api_key, symbol)
if err:
    st.info(err)
    st.markdown("Per ottenere i dati crea una chiave su [Twelve Data](https://twelvedata.com/) e inseriscila nel pannello Impostazioni.")
    st.stop()

d = indicators(df).dropna()
if len(d) < 40:
    st.error("Dati insufficienti per calcolare gli indicatori.")
    st.stop()

# Analizza la penultima candela, per evitare quella ancora in formazione.
row = d.iloc[-2]
signal, score, why = make_signal(row)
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

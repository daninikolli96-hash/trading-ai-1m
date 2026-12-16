import json
from urllib.parse import quote
import time
import threading
from collections import deque
import hashlib
import pandas as pd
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

def retry_delay(previous, duration, prices, restricted=False):
    if restricted:
        return 60
    if prices >= 2 and duration >= 10:
        return 2
    return min(30, max(2, previous*2))


def reconnect_wait(previous, duration, prices, restricted, streak):
    # Shorten the gap only following an active stream. Never accelerate rejected sessions.
    if restricted:
        return min(900, 60 * (2 ** min(4,max(0,streak-1))))
    if duration >= 10 and prices >= 2:
        return 1
    return retry_delay(previous, duration, prices)


def stale_after(prices):
    return 30 if prices else 20


class Feed:
    def __init__(self, key, pair):
        self.lock = threading.Lock()
        self.log = deque(maxlen=200)
        self.ticks = {}
        self.events = deque(maxlen=20000)
        self.status = "Connessione in corso"
        self.last = None
        self.active = time.monotonic()
        self.stop = False
        self.done=threading.Event()
        self.opened=None
        self.prices=0
        self.pongs=0
        self.restricted=False
        self.ws = None
        self.key, self.pair = key, pair
        self.connections = 0
        self.last_heartbeat = 0.0
        self.online = False
        self.last_seen = self.active
        self.ack = None
        self.total_events = 0
        self.last_receipt = None
        threading.Thread(target=self.run, daemon=True).start()
        threading.Thread(target=self.watch, daemon=True).start()
    def set_status(self,s):
        with self.lock: self.status=s
    def on_open(self, ws):
        if self.stop:
            ws.close()
            return
        with self.lock:
            self.connections += 1
            self.opened = time.monotonic()
            self.last_seen = self.opened
            self.ack = None
            self.prices=0
            self.pongs=0
            self.online = True
            self.status = "Connesso; attesa sottoscrizione"
            self.last_heartbeat = time.monotonic()
        self.diagnostic(f"Apertura {self.connections}")
        ws.send(json.dumps({"action":"subscribe","params":{"symbols":self.pair}}))
    def diagnostic(self,kind):
        with self.lock:
            self.log.append((time.time(),kind))
    def on_error(self,ws,error):
        # Do not log arbitrary provider text, URLs or credentials.
        code=getattr(error,'status_code',None)
        if code in (401,403,429):
            self.restricted=True
        label=type(error).__name__
        if isinstance(code,int):
            label+=f' HTTP {code}'
        self.diagnostic(label)
        self.set_status("Errore di connessione")
    def on_close(self, ws, code=None, reason=None):
        if code in (1008,1013):
            self.restricted=True
        duration=time.monotonic()-self.opened if self.opened is not None else 0
        detail=str(code) if isinstance(code,int) else "senza codice"
        if self.opened is not None:
            age=time.monotonic()-self.last_seen
            self.diagnostic(f"Fine flusso · {age:.1f} s da ultimo prezzo o apertura · {duration:.1f} s attivi")
        self.diagnostic(f"Chiusura {detail} · {duration:.1f} s · {self.prices} prezzi · {self.pongs} pong")
        with self.lock:
            self.online=False
            self.status="Connessione chiusa"
    def on_pong(self,ws,data):
        self.pongs+=1
        if self.pongs==1: self.diagnostic("Primo pong WebSocket")

    def run(self):
        import websocket
        backoff=1
        streak=0
        while not self.stop:
            self.opened=None
            self.prices=self.pongs=0
            self.restricted=False
            ws=websocket.WebSocketApp("wss://ws.twelvedata.com/v1/quotes/price?apikey=" + quote(self.key,safe=""),
                on_open=self.on_open, on_message=self.message,
                on_error=self.on_error, on_close=self.on_close,on_pong=self.on_pong)
            self.ws=ws
            try:
                ws.run_forever(ping_interval=12,ping_timeout=8,reconnect=0)
            except Exception as error:
                self.on_error(ws,error)
            with self.lock: self.online=False
            if self.stop: break
            duration=time.monotonic()-self.opened if self.opened is not None else 0
            streak=streak+1 if self.restricted else 0
            backoff=reconnect_wait(backoff,duration,self.prices,self.restricted,streak)
            if self.restricted:
                self.set_status("Accesso o sottoscrizione rifiutati · pausa automatica")
            self.diagnostic(f"Nuovo tentativo tra {backoff} s")
            if self.done.wait(backoff):
                break

    def close(self):
        self.stop=True
        self.done.set()
        if self.ws is not None: self.ws.close()
    def watch(self):
        while not self.done.wait(.25):
            ws=self.ws
            if self.online and ws is not None and time.monotonic()-self.last_seen>stale_after(self.prices):
                self.diagnostic(f"Riavvio locale · nessun prezzo da {stale_after(self.prices)} s")
                ws.close()
                continue
            if self.online and ws is not None and time.monotonic()-self.last_heartbeat>=10:
                try:
                    ws.send(json.dumps({"action":"heartbeat"}))
                    self.last_heartbeat=time.monotonic()
                    self.diagnostic("Heartbeat inviato")
                except Exception:
                    self.diagnostic("Invio heartbeat fallito")
                    ws.close()
    def message(self,ws,msg):
        if self.stop or (self.ws is not None and ws is not self.ws):
            return
        try:
            x=json.loads(msg)
            if x.get("event")=="price":
                if x.get('symbol') != self.pair: return
                t=pd.Timestamp(float(x["timestamp"]),unit="s",tz="UTC")
                price=float(x["price"]); minute=t.floor("min")
                with self.lock:
                    # A quote is available only once the queue can actually accept it.
                    received=pd.Timestamp.now(tz="UTC")
                    if pd.isna(t) or not 0<price<float('inf') or t>received: return
                    if self.last is not None and t < self.last[0]: return
                    self.last_seen=time.monotonic()
                    self.last=(t,price); self.status="Prezzi ricevuti"
                    previous=self.last_receipt
                    self.last_receipt=received
                    self.total_events+=1
                    self.prices+=1
                    if self.prices==1:
                        gap=f" · pausa {(received-previous).total_seconds():.1f} s" if previous is not None else ""
                        self.log.append((time.time(),f"Primo prezzo connessione {self.connections}{gap}"))
                    self.events.append((t,price,received))
                    a=self.ticks.setdefault(minute,[price,price,price,price])
                    a[1]=max(a[1],price); a[2]=min(a[2],price); a[3]=price
                    if len(self.ticks)>200: self.ticks.pop(min(self.ticks))
            elif x.get("event") in ("heartbeat","heartbeat-status"):
                self.ack=time.monotonic()
                self.diagnostic(f"Evento heartbeat ricevuto · {max(0,self.ack-self.last_heartbeat):.2f} s da invio")
            elif x.get("event")=="subscribe-status":
                state=x.get("status")
                if state=="error":
                    self.restricted=True
                    self.diagnostic("Sottoscrizione rifiutata")
                    if ws is not None:
                        ws.close()
                    return
                if state!="ok":
                    self.diagnostic("Sottoscrizione non confermata")
                if state=="ok":
                    self.diagnostic("Sottoscrizione confermata")
                self.set_status("Sottoscrizione confermata" if state=="ok" else "Controllare sottoscrizione")
        except Exception: self.set_status("Messaggio non interpretabile")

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

def ml_features(raw, require_target=True):
    import numpy as np
    z = raw[["datetime","open","high","low","close"]].sort_values('datetime').drop_duplicates('datetime').dropna(subset=['open','high','low','close']).copy().reset_index(drop=True)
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
      'Gradient boosting':HistGradientBoostingClassifier(early_stopping=False,max_iter=70,max_leaf_nodes=7,min_samples_leaf=40,l2_regularization=2,random_state=42)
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

def frozen_gradient(raw, cutoff):
    from sklearn.ensemble import HistGradientBoostingClassifier
    raw=raw[raw.datetime+pd.Timedelta(minutes=1)<=cutoff].copy()
    z,cols=ml_features(raw)
    fit=z[z.next_delta!=0]
    y=(fit.next_delta>0).astype(int)
    if len(fit)<1000 or y.nunique()!=2:
        raise ValueError('Campione insufficiente per il modello fisso.')
    model=HistGradientBoostingClassifier(early_stopping=False,max_iter=70,max_leaf_nodes=7,min_samples_leaf=40,l2_regularization=2,random_state=42)
    model.fit(fit[cols],y)
    digest=hashlib.sha256(pd.util.hash_pandas_object(raw.sort_values('datetime')[['datetime','open','high','low','close']],index=False).values.tobytes()).hexdigest()[:16]
    return {'model':model,'cols':cols,'cutoff':cutoff,'created':pd.Timestamp.now(tz='UTC'),'id':digest,'n':len(fit),'threshold':.6,'rows':[],'last_minute':None}

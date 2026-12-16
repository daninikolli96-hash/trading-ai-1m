"""Nikolli FX 6.7 • Esperimento offline sui segnali registrati dalla 6.6.1.
Uso: python replay67.py "EURUSD-66 4.zip" directory_nuova
Python >=3.10, fuso Europe/Rome. Nessuna rete o chiave.
"""
import bisect, csv, io, math, sys, zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from decimal import Decimal
ROME=ZoneInfo('Europe/Rome')
H=(1,3,5)
GOOD={'Corretta','Errata'}
def check(x):
    if not x: raise ValueError('Archivio incompleto o incoerente')
def rome(t):
    return datetime.fromtimestamp(t,ROME).isoformat(timespec='milliseconds')
def read(z,name):
    f=z.getinfo(name+'.csv')
    check(0<f.file_size<64000000)
    with z.open(f) as stream:
        return list(csv.DictReader(io.TextIOWrapper(stream,encoding='utf-8-sig')))
def tick_ok(stamp,rx):
    lag=rx-stamp
    return 0<=lag<=3 or stamp%60==0 and 0<=lag<60
class Tape:
    def __init__(self,q):
        self.rx=[float(x['received']) for x in q]
        self.ts=[float(x['ts']) for x in q]
        self.p=[Decimal(x['price']) for x in q]
        check(self.rx and self.rx==sorted(self.rx))
        check(all(int(x['id'])==i+1 and self.p[i].is_finite() and self.p[i]>0 and math.isfinite(self.rx[i]) and math.isfinite(self.ts[i]) for i,x in enumerate(q)))
        self.bars={}
        buckets=defaultdict(list)
        for i,v in enumerate(self.rx):
            if tick_ok(self.ts[i],v): buckets[int(v//60)*60].append(i)
        for t,idx in buckets.items():
            seq=[t]+[self.rx[i] for i in idx]+[t+60]
            if max(b-a for a,b in zip(seq,seq[1:]))<=15:
                self.bars[t]=(self.p[idx[0]],self.p[idx[-1]])
    def price(self,t):
        i=bisect.bisect_right(self.rx,t)-1
        if i<0 or t>self.rx[-1] or t-self.rx[i]>3 or not tick_ok(self.ts[i],self.rx[i]): return None
        return self.p[i]
    def context(self,slot):
        # Finestre mobili di 5 e 15 minuti chiusi prima della decisione.
        bars=[self.bars.get(slot-60*i) for i in range(1,16)]
        if None in bars: return 'ASSENTE'
        side=[]
        for i in (5,15):
            move=bars[0][1]-bars[i-1][0]
            side.append('BUY' if move>0 else 'SELL' if move<0 else 'PIATTO')
        return side[0] if side[0]==side[1] else 'MISTO'
def result(side,a,b):
    if a is None:return 'Ingresso assente'
    if b is None:return 'Non verificabile'
    if a==b:return 'Pari'
    return 'Corretta' if (b>a)==(side=='BUY') else 'Errata'
def audit(file):
    with zipfile.ZipFile(file) as z:
        check(len(z.namelist())==len(set(z.namelist())))
        q,r,m,o=[read(z,k) for k in ('quotazioni','registro_135','modelli','osservazioni')]
    check(len(m)==1 and m[0]['version'] in ('6.6.1','6.7','6.8'))
    tape=Tape(q)
    slots={int(x['slot']):float(x['issued']) for x in o}
    check(len(slots)==len(o) and len(r)==len(slots)*18)
    groups=defaultdict(dict)
    for x in r:
        k=x['strategy'];s=int(x['slot']);h=int(x['minutes'])
        check(k in ('ema','gb','rf','momentum','inversione','rientro') and h in H)
        g=groups[k,s]
        u=float(x['issued']);due=float(x['due'])
        check(x['model']==m[0]['model'] and s%60==0 and slots[s]==u>=s and abs(due-u-60*h)<1e-5)
        check(h not in g and x['signal'] in ('BUY','SELL','WAIT'))
        g[h]=x
        if x['signal']=='WAIT':
            check(x['outcome']=='WAIT' and not x['entry'] and not x['exit'])
            continue
        a=tape.price(u);check(0<=u-s<=5 and a==Decimal(x['entry']))
        if x['outcome']=='Attesa':
            check(not x['exit'])
            continue
        check(due<=tape.rx[-1])
        b=tape.price(due)
        check(result(x['signal'],a,b)==x['outcome'])
        if b is not None: check(b==Decimal(x['exit']))
    trials=[];pilot=[]
    for (k,s),g in sorted(groups.items()):
        check(set(g)==set(H) and len({v['signal'] for v in g.values()})==1)
        u=slots[s];side=g[1]['signal']
        if side=='WAIT':continue
        if k=='gb' and u+300<=tape.rx[-1]:
            pilot.append(None if any(v['outcome']=='Attesa' for v in g.values()) else int(all(v['outcome'] in GOOD|{'Pari'} for v in g.values())))
        if u+330>tape.rx[-1] or any(v['outcome']=='Attesa' for v in g.values()):continue
        context=tape.context(s)
        for h in H:
            row=dict(strategia=k,emissione=rome(u),minuti=h,verso=side,contesto=context)
            for delay in (0,30):
                start=u+delay
                a=tape.price(start);b=tape.price(start+60*h)
                row['inizio'+str(delay)]=a
                row['fine'+str(delay)]=b
                row['esito'+str(delay)]=result(side,a,b)
            check(row['esito0']==g[h]['outcome'])
            trials.append(row)
    pilot=pilot[:200]
    print('GB scaduti, terne valide, massimo possibile sui primi 200:',len(pilot)-pilot.count(None),pilot.count(1),200-pilot.count(0))
    return trials
def summarize(rows):
    for strategy in ('ema','gb','rf','momentum','inversione','rientro','ema_concorde'):
        group=[x for x in rows if x['strategia']==strategy or (strategy=='ema_concorde' and x['strategia']=='ema' and x['contesto']==x['verso'])]
        for h in H:
            a=[x for x in group if x['minuti']==h]
            for sample in ['tutti','comuni']:
                base=a if sample=='tutti' else [x for x in a if all(x['esito'+d] in GOOD for d in ('0','30'))]
                for delay in ('0','30'):
                    field='esito'+delay
                    b=[x for x in base if x[field] in GOOD]
                    wins=sum(x[field]=='Corretta' for x in b)
                    up=sum(x['fine'+delay]>x['inizio'+delay] for x in b)
                    yield dict(strategia=strategy,minuti=h,campione=sample,secondi=delay,totale=len(base),
                        valutabili=len(b),corrette=wins,errate=len(b)-wins,sempre_buy=up,sempre_sell=len(b)-up,
                        pari=sum(x[field]=='Pari' for x in base),senza_ingresso=sum(x[field]=='Ingresso assente' for x in base),
                        senza_uscita=sum(x[field]=='Non verificabile' for x in base))
def write(path,rows):
    with path.open('x',encoding='utf-8-sig',newline='') as f:
        out=csv.DictWriter(f,fieldnames=rows[0].keys());out.writeheader();out.writerows(rows)
if __name__=='__main__':
    rows=audit(sys.argv[1])
    if not rows:sys.exit('Nessuna finestra completa')
    out=Path(sys.argv[2]);out.mkdir()
    write(out/'dettaglio.csv',rows)
    write(out/'risultati.csv',list(summarize(rows)))

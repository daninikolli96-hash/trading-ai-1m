"""Verifica offline per archivi originali di simulazione 6.6.1 e 6.7."""
from worker import database
from shadow67 import advance,comparison
from replay67 import audit,rome
import zipfile,csv,io,sys
def verify(path):
    expected=audit(path)
    db=database(':memory:')
    with zipfile.ZipFile(path) as z:
        for f,table in [('quotazioni.csv','ticks'),('registro_135.csv','trials66')]:
            with z.open(f) as stream:
                reader=csv.reader(io.TextIOWrapper(stream,encoding='utf-8-sig'))
                cols=next(reader)
                if cols!=[r[1] for r in db.execute('pragma table_info('+table+')')]:raise ValueError(f)
                db.executemany('insert into '+table+' values('+','.join('?'*len(cols))+')',reader)
        logged=None
        if 'ritardo30.csv' in z.namelist():
            logged={(r['strategy'],int(r['slot']),int(r['minutes'])):r['outcome']
                    for r in csv.DictReader(io.TextIOWrapper(z.open('ritardo30.csv'),encoding='utf-8-sig'))}
    advance(db,db.execute('select max(received) from ticks').fetchone()[0])
    if logged is not None:
        for k,t,h,v in db.execute("select strategy,slot,minutes,outcome from shadow67"):
            saved=logged[k,t,h]
            if saved not in ('Ingresso','Attesa') and saved!=v and v not in ('Ingresso','Attesa'):
                raise ValueError('Esito esportato incoerente')
    rows={(k,rome(u),h):v for k,u,h,v in db.execute('select strategy,start-30,minutes,outcome from shadow67')}
    for r in expected:
        if rows[r['strategia'],r['emissione'],r['minuti']]!=r['esito30']:raise ValueError('Esito incoerente')
    print(len(expected),'esiti confrontati')
    for model, in db.execute('select distinct model from trials66'):
        for k in ('gb','ema'):print(k,comparison(db,model,k))
    db.close()
if __name__=='__main__':verify(sys.argv[1])

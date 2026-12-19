"""Portable snapshots of simulation tables. No credentials, uploaded files or user keys."""
from contextlib import closing
from pathlib import Path
import json,gzip,sqlite3,time,hashlib
import demo69,lab70,zones80,rientro90

TABLES=('decisions','scan70','trials70','lock70','zones80','test90')
def schema(d):
    demo69.setup(d)
    lab70.init(d)
    zones80.install(d)
    rientro90.install(d)
    d.execute('create table if not exists sync81(id integer primary key,revision text)')
def snapshot(d):
    with d:
        d.execute('begin')
        data={tab:d.execute('select * from '+tab+' order by rowid').fetchall() for tab in TABLES}
    raw=json.dumps(dict(version=2,tables=data),allow_nan=False,separators=(',',':')).encode()
    return gzip.compress(raw,compresslevel=5,mtime=0)

def decode(payload):
    import io
    with gzip.GzipFile(fileobj=io.BytesIO(payload)) as z:
        raw=z.read(128_000_001)
    if len(raw)>128_000_000:raise ValueError('limit')
    obj=json.loads(raw)
    if obj['version']==1 and set(obj['tables'])==set(TABLES[:-1]):
        obj['tables']['test90']=[]
        return obj['tables']
    if obj['version']!=2 or set(obj['tables'])!=set(TABLES):raise ValueError('format')
    return obj['tables']

def restore(d,payload,revision):
    data=decode(payload)
    with d:
        d.execute('begin immediate')
        if d.execute('select 1 from sync81').fetchone():raise ValueError('already initialized')
        for tab in TABLES:
            n=len(d.execute('pragma table_info('+tab+')').fetchall())
            stmt='insert into '+tab+' values('+','.join('?'*n)+')'
            for row in data[tab]:
                if tab=='zones80':
                    item=json.loads(row[2])
                    if item['s'] not in demo69.SYMS or item['tf'] not in (1,5):raise ValueError('symbol')
                if tab=='lock70' and d.execute('select 1 from lock70').fetchone():raise ValueError('phase conflict')
                try:d.execute(stmt,row)
                except sqlite3.IntegrityError:
                    # An interrupted first sync may already have the identical local record.
                    if not d.execute('select 1 from '+tab+' where '+' and '.join(col[1]+' is ?' for col in d.execute('pragma table_info('+tab+')')),row).fetchone():raise
        d.execute('insert into sync81 values(1,?)',(revision,))
def revision_of(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()

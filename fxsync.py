"""Private archive sync. Fail closed if recovery is uncertain. Only simulation tables."""
import os,time,threading,base64
from datetime import datetime
from zoneinfo import ZoneInfo
from contextlib import closing
import requests,streamlit as st
from feed69 import connect
from fxstore import schema,restore,snapshot,revision_of,decode

BASE='https://api.github.com/repos/daninikolli96-hash/nikolli-fx-backup'
class Remote:
    def __init__(self,token):
        self.headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'}
    def call(self,path='',data=None):
        r=requests.request('GET' if data is None else 'PUT',BASE+path,
            headers=self.headers,json=data,timeout=(6,28),allow_redirects=False)
        if r.status_code not in (200,201):raise ValueError('HTTP '+str(r.status_code))
        return r.json()
    def read(self):
        if not self.call()['private']:raise ValueError('private')
        obj=self.call('/contents/registro.json.gz')
        sha=obj['sha']
        if obj['encoding']!='base64':obj=self.call('/git/blobs/'+sha)
        data=base64.b64decode(obj['content'])
        if revision_of(data)!=sha:raise ValueError('integrity')
        return sha,data
    def write(self,previous,data):
        r=self.call('/contents/registro.json.gz',dict(message='Snapshot automatico simulazioni FX',
            content=base64.b64encode(data).decode('ascii'),sha=previous))
        if r['content']['sha']!=revision_of(data):raise ValueError('write')

def sync(d,remote):
    sha,data=remote.read()
    row=d.execute('select revision from sync81 where id=1').fetchone()
    if not row:
        restore(d,data,sha)
        row=(sha,)
    local=snapshot(d)
    current=revision_of(local)
    if current!=sha:
        if sha!=row[0]:raise ValueError('conflict')
        old=decode(data)
        new=decode(local)
        keys={'decisions':1,'scan70':1,'trials70':2,'lock70':1,'zones80':3,'test90':1}
        for tab,n in keys.items():
            def key(r):return (r[0],r[1],r[3]) if tab=='zones80' else tuple(r[:n])
            if not set(map(key,old[tab])).issubset(set(map(key,new[tab]))):raise ValueError('rollback')
        remote.write(sha,local)
    d.execute('update sync81 set revision=? where id=1',(current,))
    return current

class Service:
    def __init__(self,token):
        self.ready=False
        self.checked=0
        self.error=''
        self.remote=Remote(token)
        self.thread=threading.Thread(target=self.worker,daemon=True)
        self.thread.start()
    def worker(self):
        while True:
            try:
                with closing(connect()) as d:
                    schema(d)
                    sync(d,self.remote)
                self.checked=time.time()
                self.error=''
                self.ready=True
            except Exception as exc:
                self.error=str(exc) if type(exc)==ValueError and (str(exc).startswith('HTTP ') or str(exc) in ('conflict','private','rollback','integrity')) else type(exc).__name__
            time.sleep(60 if self.error else 300)

@st.cache_resource
def instance():
    return Service(os.environ['FX_BACKUP_TOKEN'])

@st.fragment(run_every=15)
def status81():
    svc=instance()
    if svc.error:st.warning('Backup remoto sospeso · '+svc.error+' · nuovo tentativo tra un minuto')
    elif svc.checked:
        stamp=datetime.fromtimestamp(svc.checked,ZoneInfo('Europe/Rome')).strftime('%d/%m %H:%M')
        st.caption('Archivio privato · ultima sincronizzazione '+stamp+' · ogni 5 min con server attivo')
    else:st.info('Verifica e ripristino dei registri in corso…')
    if svc.ready and not st.session_state.get('boot81'):
        st.session_state.boot81=True
        st.rerun()

def protect():
    if not os.getenv('FX_BACKUP_TOKEN'):
        st.warning('Archivio remoto non configurato. Registri solo sul disco del server.')
        return
    status81()
    if not instance().ready:st.stop()

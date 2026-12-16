import os
import unittest
import sqlite3
import tempfile
from pathlib import Path
import zipfile
import io
import csv
from unittest.mock import patch, MagicMock
import runpy
import sys
import time
import pandas as pd
from worker import database
from ledger66 import issue, settle_all, STRATEGIES
from review66 import archive, breakdown, audit_old, replay
from stats66 import summary, gate66
from crosscheck66 import paired_history


class TestLedger(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path=str(Path(directory.name)/'test.sqlite')
        self.db=database(self.path)
        self.addCleanup(self.db.close)
        self.t=1704067200
        self.props=dict.fromkeys(STRATEGIES, ('BUY', None))
        self.props['gb']=('BUY',.8)
        self.props['inversione']=('SELL',None)

    def send(self,delay=0,quote=None):
        t=self.t+delay
        return issue(self.db,t,'A',t+.5,quote or (1.1,t,t+.4),self.props,vol30=.0002)

    def tick(self,dt,price,stamp=None):
        self.db.execute('INSERT INTO ticks(ts,received,price) VALUES(?,?,?)',
                        (self.t+(dt if stamp is None else stamp),self.t+dt,price))

    def status(self,method='gb'):
        return list(self.db.execute("SELECT outcome FROM trials66 WHERE strategy=? ORDER BY minutes",
                                   (method,)))

    def test_strict_receipt_and_tie(self):
        self.send()
        self.tick(60.49,1.2)
        self.tick(60.501,1.0)
        self.tick(177.5,1.1)
        self.tick(297.4999,1.01)
        self.tick(301.,1.15)
        settle_all(self.db,self.t+60.49)
        self.assertEqual(self.status(),[('Attesa',)]*3)
        settle_all(self.db,self.t+301.)
        self.assertEqual(self.status(),[('Corretta',),('Pari',),('Non verificabile',)])
        self.assertEqual(self.status('inversione')[0],('Errata',))
        self.tick(300,1.3)
        settle_all(self.db,self.t+320)
        self.assertEqual(self.status()[-1],('Non verificabile',))

    def test_timestamp_rejected_with_raw_preserved(self):
        self.send()
        self.tick(59.5,1.3)
        self.tick(60.1,1.4,0)
        settle_all(self.db,self.t+61.)
        self.assertEqual(self.status()[0],('Non verificabile',))
        self.assertEqual(self.db.execute("SELECT exit, exclusion FROM trials66 WHERE minutes=1 LIMIT 1").fetchone(),
                         (1.4,'Etichetta del minuto precedente'))
        self.send(60,(1.4,self.t,self.t+60.1))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM trials66 WHERE outcome='WAIT'").fetchone()[0],18)

    def test_wait_cutoff_and_cooldown(self):
        for dt in range(0,360,60):
            self.send(dt)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM trials66 WHERE strategy='rientro' AND signal='BUY'").fetchone()[0],6)
        issue(self.db,self.t+360,'A',self.t+366,(1.2,self.t+366,self.t+366),self.props)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM trials66 WHERE reason='Fuori finestra'").fetchone()[0],18)

    def test_batch_rollback_idempotence_and_restart(self):
        self.props['momentum']=('wrong',None)
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM trials66').fetchone()[0],0)
        self.props['momentum']=('BUY',None)
        self.assertTrue(self.send())
        self.db.commit()
        self.db.close()
        self.db=database(self.path)
        self.addCleanup(self.db.close)
        self.assertFalse(self.send())
        for h,p in [(1,1.0),(3,1.2),(5,1.15)]:
            self.tick(h*60,p)
        settle_all(self.db,self.t+302)
        rows=pd.read_sql_query("SELECT * FROM trials66",self.db)
        self.assertEqual(len(rows),18)
        self.assertEqual(rows.entry.nunique(),1)
        self.assertEqual(rows.issued.nunique(),1)
        self.assertTrue(((rows.due-rows.issued)==rows.minutes*60).all())
        self.assertTrue(summary(rows).common_n.eq(1).all())
        self.assertEqual(gate66(rows,self.t+303)['n'],1)
        self.assertTrue(all(y.n.sum()==18 for y in breakdown(rows)))

    def test_archive_all_rows_no_other_tables(self):
        self.send()
        for i in range(500):
            self.tick(i,1.01)
        self.db.execute('CREATE TABLE private(key TEXT)')
        self.db.execute("INSERT INTO private VALUES ('secret')")
        with zipfile.ZipFile(io.BytesIO(archive(self.db))) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.read('quotazioni.csv').splitlines()),501)
            self.assertEqual(len(z.read('registro_135.csv').splitlines()),19)
            self.assertTrue(all(b'secret' not in z.read(n) for n in z.namelist()))

    def test_review_legacy_and_no_future(self):
        t=self.t
        row=dict(model='x',signal='BUY',issued=t+.3,slot=t,entry=1.1,entry_ts=t-60,entry_rx=t-1,
                 exit=1.2,exit_ts=t,exit_rx=t+59,due=t+60.3,score=.9,outcome='Corretta',reason='')
        frame=audit_old(pd.DataFrame([row]))
        quotes=pd.DataFrame(dict(received=[t-4,t-1,t+59,t+60.4],ts=[t-4,t-1,t+59,t+60.4],price=[1.,1.1,1.2,.9]))
        self.assertEqual(replay(frame,quotes).outcome.iloc[0],'Corretta')
        self.assertEqual(summary(frame).common_n.iloc[0],0)
        with self.assertRaises(ValueError):
            audit_old(frame.assign(exit=.99))

    def test_matched_inversion(self):
        logs=pd.DataFrame({'time':pd.date_range('2025-01-01',periods=5,freq='min',tz='UTC'),
                          'closes':[1,-1,0,1,-1],'6.5':[.7,.3,.2,.3,.5],'previous':[-1,-1,1,0,1]})
        a=paired_history(logs)
        self.assertEqual((a['n'],a['IA'],a['inversione']),(2,2,1))

    def test_offline_dashboard_logic_with_fake_ui(self):
        # Exercise control flow with no credentials, I/O to external services or Streamlit server.
        self.send()
        self.tick(60,1.1)
        settle_all(self.db,self.t+61)
        self.db.execute("INSERT INTO health VALUES(1,?,?,1)",(time.time(),'test'))
        self.db.commit()
        ui=MagicMock()
        ui.cache_resource=lambda f:f
        ui.fragment=lambda **kwargs:lambda f:f
        ui.button.side_effect=lambda text,**k:text.startswith('Prepara')
        ui.selectbox.return_value='gb'
        ui.file_uploader.return_value=None
        with patch.dict(sys.modules,streamlit=ui),patch.dict(os.environ,FX_EXTERNAL='1'),patch('worker.DB',self.path):
            runpy.run_path(str(Path(__file__).with_name('app.py')))
        self.assertTrue(ui.dataframe.called)
        self.assertGreaterEqual(ui.download_button.call_count,4)

import sqlite3,unittest,gzip,json
from datetime import datetime,timezone
from rientro90 import step,session,signal
from fxstore import schema,restore,snapshot,decode

class Simulation(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:',isolation_level=None)
        self.addCleanup(self.db.close)
        schema(self.db)
        self.db.execute('create table ticks(t real,s text,b integer,a integer,stamp integer)')
        self.slot=int(datetime(2026,12,21,6,tzinfo=timezone.utc).timestamp())
        self.x=[0,2,1,3,2,3,2,3,1,2,1,3,2,3,1,3,2,3,2,1,0]
        for i,k in enumerate(self.x):self.tick((i-21)*60+2,k)
        self.tick(2,0)
    def tick(self,t,x):
        self.db.execute("insert into ticks values(?,'GBPUSD',?,?,?)",(self.slot+t,100000+10*x-3,100000+10*x+3,self.slot+t))
    def runstep(self,t):
        return step(self.db,self.slot+t,lambda:self.slot+t+.2)
    def test_long(self):
        self.runstep(2)
        self.runstep(3)
        self.tick(5,0)
        self.runstep(5)
        self.tick(304,-3)
        self.runstep(304)
        self.tick(306,2)
        self.runstep(306)
        self.assertEqual(self.db.execute('select side,status,mid,net from test90').fetchall(),[(1,'chiusa',2.,1.4)])
    def test_short(self):
        self.db.execute('update ticks set b=200000-a,a=200000-b')
        self.runstep(2)
        self.tick(5,0)
        self.runstep(5)
        self.tick(306,1)
        self.runstep(306)
        self.assertEqual(self.db.execute('select side,mid,net from test90').fetchone(),(-1,-1.,-1.6))
    def test_missing(self):
        self.runstep(2)
        self.runstep(12)
        self.assertEqual(self.db.execute('select status,mid from test90').fetchone(),('mancante',None))
    def test_filters(self):
        self.assertFalse(session(self.slot-1))
        self.assertFalse(session(self.slot-86400))
        self.assertFalse(session(self.slot+13*3600))
        self.assertIsNone(signal(self.x,-16,16))
        self.db.execute('delete from ticks where t<?',(self.slot-1100,))
        self.runstep(2)
        self.assertEqual(self.db.execute('select count(*) from test90').fetchone()[0],0)
    def test_restore(self):
        data=decode(snapshot(self.db))
        del data['test90']
        restore(self.db,gzip.compress(json.dumps(dict(version=1,tables=data)).encode()),'old')
        self.runstep(2)
        self.assertEqual(len(decode(snapshot(self.db))['test90']),1)

from lab70 import *
import unittest
from unittest.mock import patch
class LabTest(unittest.TestCase):
    def setUp(self):
        self.d=sqlite3.connect(':memory:',isolation_level=None)
        init(self.d)
        self.d.execute('create table ticks(t real,s text,b integer,a integer,stamp integer)')
        self.slot=1797494400
        for j in range(-21,1):self.quote(j*60+2,100000+j*10)
    def quote(self,sec,b):
        self.d.execute("insert into ticks values(?,'GBPUSD',?,?,?)",(self.slot+sec,b,b+8,self.slot+sec))
    def step(self,sec):
        advance(self.d,self.slot+sec,lambda:self.slot+sec+.1)
    def test_decisions(self):
        self.step(2)
        self.step(3)
        self.assertEqual(self.d.execute('select count(*) from trials70').fetchone()[0],18)
        self.quote(5,100000)
        self.step(5)
        self.quote(67,100010)
        self.step(67)
        self.assertEqual(self.d.execute('select mid,net from trials70 where arm=0 order by slot limit 1').fetchone(),(1,.2))
        self.assertEqual(self.d.execute('select mid,net from trials70 where arm=6 order by slot limit 1').fetchone(),(-1,-1.8))
    def test_gap(self):
        self.d.execute('delete from ticks where t=?',(self.slot-58,))
        self.step(2)
        self.assertEqual(stats(self.d,1),[])
    def test_timeout(self):
        self.step(2)
        self.step(13)
        self.assertTrue(all(i[5]==1 for i in stats(self.d,1)))
    def test_lock(self):
        self.assertIsNone(choose([(0,110,100,10,0,0,1,0)]))
        with patch('lab70.WINDOW',0),patch('lab70.stats',return_value=[(i,100,w,100-w,0,0,-1,0) for i,w in enumerate([52,57,51])]):
            self.step(2)
            self.assertEqual(self.d.execute('select arm from lock70').fetchone()[0],1)
            self.step(3)
            self.assertEqual(stats(self.d,2),[])
            self.quote(62,100020)
            self.step(62)
            self.assertEqual(self.d.execute('select arm,phase from trials70').fetchall(),[(1,2)])
    def tearDown(self):self.d.close()

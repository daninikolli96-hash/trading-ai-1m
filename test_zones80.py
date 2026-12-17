import unittest,sqlite3
from zones80 import Zones
class CheckZones(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.engine=Zones(self.db)
    def create(self,side=1):
        r=dict(s='GBPUSD',slot=120,tf=1,issued=121,last=121,state='attesa',sl=100-10*side,
            stop=100-10*side,atr=8,lo=95,hi=105,side=side,hits=0,pips=0,fills=[])
        self.engine.save(r)
        self.engine.manage(r,122,98,100,121)
        self.assertEqual(r['state'],'attesa')
        self.engine.manage(r,123,98 if side==1 else 100,100 if side==1 else 102,123)
        return r
    def test_long(self):
        r=self.create()
        self.engine.manage(r,125,110,112,125)
        self.assertEqual(r['stop'],100)
        self.engine.manage(r,126,100,102,126)
        self.assertEqual((r['state'],r['pips']),('chiusa',.25))
    def test_short(self):
        r=self.create(-1)
        self.engine.manage(r,126,58,60,126)
        self.assertEqual((r['hits'],r['pips']),(4,2.5))
    def test_gap(self):
        r=self.create()
        self.engine.manage(r,125,84,86,125)
        self.assertEqual(r['pips'],-1.6)
    def test_restart(self):
        self.create()
        e=Zones(self.db)
        r=e.live['GBPUSD']
        self.assertFalse(Zones(self.db,5).live)
        e.expire(190)
        self.assertEqual(r['state'],'incompleta')

import sqlite3,unittest
from fxsync import schema,snapshot,revision_of,sync
class Mirror:
    def __init__(self,data):self.data=data
    def read(self):return revision_of(self.data),self.data
    def write(self,old,data):
        assert self.read()[0]==old
        self.data=data
class Recovery(unittest.TestCase):
    def fresh(self):
        d=sqlite3.connect(':memory:',isolation_level=None)
        schema(d)
        self.addCleanup(d.close)
        return d
    def test_roundtrip(self):
        a=self.fresh()
        m=Mirror(snapshot(a))
        sync(a,m)
        a.execute('insert into scan70 values(123,456,7,1)')
        sync(a,m)
        b=self.fresh()
        sync(b,m)
        self.assertEqual(snapshot(a),snapshot(b))
        b.execute('delete from scan70')
        with self.assertRaisesRegex(ValueError,'rollback'):sync(b,m)
    def test_conflict(self):
        a,b=self.fresh(),self.fresh()
        m=Mirror(snapshot(a))
        sync(a,m)
        sync(b,m)
        a.execute('insert into scan70 values(1,2,3,1)')
        sync(a,m)
        with self.assertRaisesRegex(ValueError,'conflict'):sync(b,m)

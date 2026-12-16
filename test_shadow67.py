import unittest,io,zipfile,csv
from unittest.mock import patch
from worker import database
from core import Feed
from review66 import archive
from shadow67 import advance,comparison
from ledger66 import settle_all

class TestShadow(unittest.TestCase):
    def setUp(self):
        self.db=database(':memory:')
        self.addCleanup(self.db.close)
    def signal(self,side='BUY'):
        self.db.executemany("""INSERT INTO trials66
          (slot,model,strategy,issued,signal,reason,entry,minutes,due,outcome)
          VALUES(120,'A','gb',120,?,'',1,?,?,?)""",
          [(side,h,120+60*h,'WAIT' if side=='WAIT' else 'Attesa') for h in (1,3,5)])
    def ticks(self,*rows):
        self.db.executemany('INSERT INTO ticks(received,ts,price) VALUES(?,?,?)',rows)
    def values(self):
        return self.db.execute('SELECT entry,exit,outcome FROM shadow67 ORDER BY minutes').fetchall()
    def test_wait(self):
        self.signal('WAIT')
        advance(self.db,999)
        self.assertEqual(self.values(),[(None,None,'WAIT')]*3)
    def test_boundary_and_restart(self):
        self.signal()
        self.ticks((147,120,1),(150.01,120,5),(210,180,2),(210.01,180,.5),(330,300,1),(450,420,.9))
        advance(self.db,149)
        self.assertEqual(self.values()[0][2],'Ingresso')
        advance(self.db,150)
        self.assertEqual(self.values()[0],(1,None,'Attesa'))
        advance(self.db,500)
        advance(self.db,999)
        self.assertEqual(self.values(),[(1,2,'Corretta'),(1,1,'Pari'),(1,.9,'Errata')])
        with zipfile.ZipFile(io.BytesIO(archive(self.db))) as z:
            self.assertEqual(len(z.read('ritardo30.csv').splitlines()),4)
    def test_previous_minute(self):
        self.signal()
        self.ticks((149,120,1),(150,60,2),(210,180,3))
        advance(self.db,600)
        self.assertEqual(self.values()[0][2],'Ingresso assente')
    def test_paired(self):
        self.signal('SELL')
        self.ticks((150,120,1),(180,180,.8),(210,180,2),(300,300,1),(330,300,1),(420,420,1.1),(450,420,.8))
        settle_all(self.db,450)
        advance(self.db,449)
        self.assertEqual(comparison(self.db,'A','gb')[0],0)
        advance(self.db,450)
        self.assertEqual(comparison(self.db,'A','gb'),(1,[1,1],[(1,1,1,0,1,0),(3,0,0,0,0,0),(5,1,0,1,0,1)]))
    def test_heartbeat_private(self):
        with patch('threading.Thread.start'):
            feed=Feed('hidden','EUR/USD')
            feed.message(None,'{"event":"heartbeat","note":"hidden"}')
            self.assertIn('heartbeat ricevuto',str(feed.log))
            self.assertNotIn('hidden',str(feed.log))

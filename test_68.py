import io, unittest, zipfile, threading
from unittest.mock import patch, Mock
from contextlib import closing
from worker import database, settle
from ledger66 import issue, STRATEGIES
from core import Feed, reconnect_wait, stale_after
from audit68 import quote, rows, snapshot, load_zip, validate
from review66 import archive

class Checks68(unittest.TestCase):
    def setUp(self):
        self.db=database(':memory:')
        self.addCleanup(self.db.close)
        self.tick(119,1)
        p=dict.fromkeys(STRATEGIES, ('WAIT',None))
        p['gb']=('BUY',.7)
        issue(self.db,120,'RX68-test',120.5,(1,119,119),p)

    def tick(self,t,price,ts=None):
        self.db.execute('INSERT INTO ticks(received,price,ts) VALUES(?,?,?)',(t,price,t if ts is None else ts))

    def view(self):
        return {r['mode']:r for r in rows(self.db) if r['minutes']==1}

    def test_strict_separate(self):
        self.tick(178,.9)
        self.tick(180.2,1.3,120)
        self.tick(180.51,1.4)
        settle(self.db,181)
        v=self.view()
        self.assertEqual(v['Originale']['outcome'],'Non verificabile')
        self.assertEqual(v['Recupero']['exit_rx'],178)
        self.assertEqual(v['Recupero']['outcome'],'Errata')
        self.assertEqual(v['Recupero']['note'],'Recuperato')
        self.assertEqual(v,self.view())

    def test_late_is_not_strict(self):
        self.tick(180.501,1.2)
        settle(self.db,181)
        self.assertEqual(self.view()['Recupero']['outcome'],'Non verificabile')

    def test_first_timing(self):
        self.tick(120.6,20,60)
        self.tick(122,1.2)
        self.tick(123,1)
        self.tick(181.99,1.6)
        self.tick(182,1.5,120)
        self.tick(190,1.1)
        self.tick(190.01,2)
        v=self.view()['Primo prezzo']
        self.assertEqual((v['entry_rx'],v['due'],v['exit_rx']),(122,182,190))
        self.assertEqual((v['seconds_actual'],v['extra_seconds'],v['outcome']),(68,8,'Errata'))

    def test_forward_late(self):
        self.tick(128.5,1.2)
        self.tick(196.501,1.1)
        self.assertEqual(self.view()['Primo prezzo']['outcome'],'Non verificabile')

    def test_pending(self):
        self.assertEqual(self.view()['Primo prezzo']['outcome'],'Ingresso')
        self.tick(121,1.2)
        self.assertEqual(self.view()['Primo prezzo']['outcome'],'Attesa')
        self.tick(182,1.2)
        self.assertEqual(self.view()['Primo prezzo']['outcome'],'Pari')

    def test_absent(self):
        self.tick(128.501,1.1)
        self.assertEqual(self.view()['Primo prezzo']['outcome'],'Ingresso assente')

    def test_bounds_and_same_timestamp(self):
        self.tick(177.5,1.2)
        self.tick(177.5,1.3)
        self.assertEqual(quote(self.db,180.5)[0],1.3)
        self.assertIsNone(quote(self.db,180.501))
        self.assertEqual(quote(self.db,177.5,True)[0],1.2)

    def test_export_reload(self):
        for t in (121,150,180,181,210,300,301,330,420,421,450,451):
            self.tick(t,1.1)
        settle(self.db,452)
        raw=archive(self.db)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(len(z.read('verifica68.csv').splitlines()),13)
        with closing(load_zip(io.BytesIO(raw))) as copy:
            self.assertEqual(snapshot(self.db),snapshot(copy))
            self.assertEqual([x['Completi'] for x in snapshot(copy)[0]],[1,1,1,1])
            copy.execute("UPDATE trials66 SET exit=99 WHERE minutes=1")
            with self.assertRaises(ValueError):
                validate(copy)

    def test_reconnect(self):
        self.assertEqual(reconnect_wait(2,31,15,False,0),1)
        self.assertEqual(reconnect_wait(2,31,15,True,1),60)
        self.assertEqual(reconnect_wait(2,31,15,True,5),900)
        self.assertEqual(reconnect_wait(2,1,0,False,0),4)

    def test_stalled(self):
        with patch('threading.Thread.start'):
            feed=Feed('PRIVATE_MARKER','EUR/USD')
            ws=Mock()
            feed.ws=ws
            feed.on_open(ws)
            feed.last_seen-=stale_after(0)+1
            ws.close.side_effect=feed.done.set
            feed.watch()
            self.assertIn('Riavvio locale',str(feed.log))
            ws.close.assert_called_once()

    def test_denial(self):
        with patch('threading.Thread.start'):
            feed=Feed('PRIVATE_MARKER','EUR/USD')
            ws=Mock()
            feed.on_open(ws)
            feed.message(ws,'{"event":"subscribe-status","status":"error","message":"PRIVATE_MARKER"}')
            self.assertTrue(feed.restricted)
            ws.close.assert_called_once()
            self.assertNotIn('PRIVATE_MARKER',str(feed.log))

    def test_disconnect_restart(self):
        import websocket
        sockets=[]
        class TestSocket:
            def __init__(self,url,**callbacks):
                sockets.append(self)
                self.cb=callbacks
            def send(self,s):
                self.sub=s
            def close(self):
                pass
            def run_forever(self,**params):
                self.cb['on_open'](self)
                self.cb['on_message'](self,'{"event":"price","symbol":"EUR/USD","timestamp":120,"price":1.1}')
                self.cb['on_close'](self)
                if len(sockets)==3:
                    feed.stop=True
        with patch('threading.Thread.start'),patch.object(websocket,'WebSocketApp',TestSocket):
            feed=Feed('PRIVATE_MARKER','EUR/USD')
            with patch.object(feed.done,'wait',return_value=False):
                feed.run()
            self.assertEqual((feed.connections,len(feed.events)),(3,3))
            self.assertTrue(all('subscribe' in s.sub for s in sockets))
            self.assertNotIn('PRIVATE_MARKER',str(feed.log))

import os
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
try:
    from streamlit.testing.v1 import AppTest
except ModuleNotFoundError:
    AppTest = None
from core import ml_features,ml_report,research_report,frozen_gradient
from research import walk,compare,validate
from worker import record,settle,database,forecast,minute,training


def bars():
    x=1+np.random.default_rng(42).normal(0,.0001,3000).cumsum()
    return pd.DataFrame(dict(datetime=pd.date_range('2024-01-01',periods=len(x),freq='min',tz='UTC'),
         open=x,high=x+.0001,low=x-.0001,close=x))


class Test(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=self.temp.name+'/test.sqlite'
        self.db=database(self.path)
        self.addCleanup(self.db.close)
        self.slot=pd.Timestamp.now(tz='UTC').floor('min')
        self.t=self.slot.timestamp()

    def issue(self,age=1,score=.7):
        record(self.db,self.slot,{'id':'test'},score,'BUY','',
               (self.slot-pd.Timedelta(seconds=age),1.,self.slot),self.t)

    def test_expiry(self):
        self.issue()
        self.issue(score=.2)
        for t,p,r in [(59,1.1,59),(60,.9,60.1),(61,.9,61)]:
            self.db.execute('INSERT INTO ticks(ts,price,received) VALUES(?,?,?)',(self.t+t,p,self.t+r))
        settle(self.db,self.t+59)
        self.assertEqual(self.result(),'Attesa')
        self.db.commit()
        self.db.close()
        with database(self.path) as db:
            settle(db,self.t+80)
            self.assertEqual(db.execute('select outcome from decisions').fetchall(),[('Corretta',)])
        db.close()

    def result(self):
        return self.db.execute('select outcome from decisions').fetchone()[0]

    def test_stale(self):
        self.issue(22)
        self.assertEqual(self.result(),'WAIT')

    def test_missing(self):
        self.issue()
        settle(self.db,self.t+61)
        self.assertEqual(self.result(),'Non verificabile')

    def test_sell(self):
        self.issue(score=.3)
        self.db.execute('INSERT INTO ticks(ts,price,received) VALUES(?,?,?)',(self.t+60,.99,self.t+60))
        settle(self.db,self.t+60)
        self.assertEqual(self.result(),'Corretta')

    def test_features(self):
        d=bars()
        d['return_future']=d.close.shift(-1)
        z,c=ml_features(d)
        self.assertNotIn('return_future',c)
        prefix,_=ml_features(d.iloc[:1200],False)
        pd.testing.assert_frame_equal(prefix[c],z[c].head(len(prefix)))
        gap,_=ml_features(d.drop(index=1000))
        self.assertFalse(gap.datetime.between(d.datetime[999],d.datetime[1060]).any())
        with self.assertRaises(ValueError):
            validate(pd.concat([d,d.head(1)]))

    def test_walk(self):
        d=bars()
        a=walk(d)
        self.assertTrue(a.utc.is_unique)
        self.assertEqual(len(compare(a)),40)
        d.loc[2800:,['open','high','low','close']]+=.1
        b=walk(d)
        earlier=a.utc<d.datetime[2800]
        np.testing.assert_array_equal(a.score[earlier],b.score[earlier])
        self.assertEqual(len(ml_report(d)[0]),2)
        self.assertEqual(len(research_report(d)[0]),5)

    def test_stream(self):
        d=bars()
        d.to_csv(self.path+'.csv',index=False)
        # The model must already exist before the tested decision.
        with patch('worker.utc',return_value=self.slot-minute):
            exp=training(self.path,'')
        events=[]
        for i in range(-3660,0,5):
            t=self.slot+pd.Timedelta(seconds=i)
            events.append((t,1+np.sin(i)*.001,t))
        p=forecast(events,self.slot,exp)[0]
        self.assertIsNotNone(p)
        events.append((self.slot-pd.Timedelta(seconds=1),2.,self.slot))
        self.assertEqual(forecast(events,self.slot,exp)[0],p)
        self.assertIsNone(forecast(events[:-20],self.slot,exp)[0])

    @unittest.skipIf(AppTest is None, "Installare Streamlit per questo test")
    def test_ui(self):
        self.issue()
        self.db.execute('insert into health values(1,?,?,1)',(pd.Timestamp.now(tz='UTC').timestamp(),'test'))
        self.db.commit()
        with patch.dict(os.environ,FX_EXTERNAL='1'),patch('worker.DB',self.path):
            app=AppTest.from_file('app.py').run()
            self.assertFalse(app.exception)
            self.assertTrue(app.metric)

    def test_days(self):
        from research import daily_interval
        d=pd.DataFrame(dict(issued=np.arange(20)*86400.,outcome='Corretta',entry=1.,exit=2.,traditional='BUY'))
        self.assertIsNone(daily_interval(d.head(19),'BUY'))
        np.testing.assert_array_equal(daily_interval(d,'SELL'),[1,1])
        np.testing.assert_array_equal(daily_interval(d,'indicatori'),[0,0])

    def test_tie(self):
        self.issue()
        self.db.execute('INSERT INTO ticks(ts,price,received) VALUES(?,?,?)',(self.t+60,1.,self.t+60))
        settle(self.db,self.t+60)
        self.assertEqual(self.result(),'Pari')

    def test_minute_clock(self):
        from worker import recent
        self.assertTrue(recent(self.t, self.t+58, self.t+60))
        self.assertFalse(recent(self.t, self.t+58, self.t+62))
        self.assertFalse(recent(self.t, self.t+61, self.t+61))
        self.assertFalse(recent(self.t+5, self.t+40, self.t+40))
        self.assertFalse(recent(self.t+60, self.t+59, self.t+60))
        r=self.slot-pd.Timedelta(seconds=1)
        record(self.db,self.slot,{'id':'test'},.7,'BUY','',(r.floor('min'),1.,r),self.t)
        self.db.execute('INSERT INTO ticks(ts,price,received) VALUES(?,?,?)',(self.t,1.1,self.t+59))
        settle(self.db,self.t+60)
        self.assertEqual(self.result(),'Corretta')
        self.assertEqual(self.db.execute('select exit_ts,exit_rx from decisions').fetchone(),(self.t,self.t+59))

    def test_rounded_stream(self):
        exp=frozen_gradient(bars(),self.slot)
        times=pd.date_range(self.slot-61*minute,self.slot,freq='2s',inclusive='left')
        events=[(r.floor('min'),1+.001*np.sin(i),r) for i,r in enumerate(times)]
        score=forecast(events,self.slot,exp)[0]
        self.assertIsNotNone(score)
        self.assertEqual(score,forecast([(r,p,r) for _,p,r in events],self.slot,exp)[0])
        self.assertIsNone(forecast(events[:-30]+events[-10:],self.slot,exp)[0])

    def test_reference(self):
        from research import reference_check
        a=pd.DataFrame(dict(received=[100.,110.],price=[1.,1.]))
        b=pd.DataFrame(dict(ts=[99.,100.1],price=[1.0001,2.]))
        result=reference_check(a,b)
        self.assertAlmostEqual(result.pip_abs.iloc[0],1.)
        self.assertTrue(pd.isna(result.ref.iloc[1]))

    def test_seed_and_gaps(self):
        from worker import merge_history
        exp=frozen_gradient(bars(),self.slot)
        d=bars().tail(125).copy()
        d.datetime=pd.date_range(end=self.slot,periods=125,freq='min')
        cache={}
        merge_history(cache,d,self.slot)
        self.assertEqual(max(cache),self.slot-3*minute)
        times=pd.date_range(self.slot-2*minute,self.slot,freq='2s',inclusive='left')
        events=[(r.floor('min'),1+.001*np.sin(i),r) for i,r in enumerate(times)]
        stats={}
        self.assertIsNotNone(forecast(events,self.slot,exp,cache,stats)[0])
        self.assertEqual(stats,dict(live=2,history=59,missing=0))
        self.assertIsNone(forecast(events[:3]+events[14:],self.slot,exp,cache)[0])
        self.assertIsNone(forecast(events[:30],self.slot,exp,cache)[0])
        later={}
        merge_history(later,d,self.slot+minute)
        self.assertIsNone(forecast(events,self.slot,exp,later)[0])
        self.assertIsNone(forecast([],self.slot,exp,cache)[0])

    def test_no_secret(self):
        from core import Feed
        with patch('threading.Thread.start'):
            feed=Feed('PRIVATE_MARKER','EUR/USD')
            feed.on_error(None,ValueError('PRIVATE_MARKER'))
            feed.on_close(None,1008,'PRIVATE_MARKER')
            self.assertNotIn('PRIVATE_MARKER',str(feed.log))
            self.assertIn('1008',str(feed.log))

    def test_worker_end_to_end(self):
        import threading
        import worker
        from collections import deque
        from types import SimpleNamespace
        d=bars().tail(125).copy()
        d.datetime=pd.date_range(end=self.slot,periods=125,freq='min')
        d.to_csv(self.path+'.csv',index=False)
        clock=[self.slot]
        stop=threading.Event()
        feed=SimpleNamespace(lock=threading.Lock(),log=deque(),events=deque(),status='test',connections=1,prices=2,online=True,close=lambda:None)
        class Model:
            def predict_proba(self,x):
                return np.array([[.2,.8]])
        def step(_):
            if clock[0]>=self.slot+12*minute:
                stop.set()
                return
            clock[0]+=pd.Timedelta(seconds=2)
            r=clock[0]
            feed.events.append((r.floor('min'),1+(r-self.slot).total_seconds()*.00001,r))
        exp=dict(created=self.slot,id='test',cols=ml_features(bars())[1],model=Model())
        with patch.object(worker,'Feed',return_value=feed),patch.object(worker,'training',return_value=exp),patch.object(worker,'fetch_history',side_effect=lambda key:(d,clock[0])) as fetch,patch.object(worker,'utc',side_effect=lambda:clock[0]),patch.object(worker.time,'monotonic',side_effect=lambda:clock[0].timestamp()),patch.object(worker.time,'sleep',side_effect=step):
            worker.run(self.path,'example',stop)
        self.assertEqual(fetch.call_count,2)
        outcome=self.db.execute("SELECT due-issued,outcome FROM decisions WHERE signal='BUY' ORDER BY slot LIMIT 1").fetchone()
        self.assertEqual(outcome,(60.,'Corretta'))
        batch=self.db.execute("""SELECT minutes,due-issued,outcome FROM trials66 WHERE
            strategy='gb' AND signal='BUY' ORDER BY slot,minutes LIMIT 3""").fetchall()
        self.assertEqual(batch,[(1,60.,'Corretta'),(3,180.,'Corretta'),(5,300.,'Corretta')])
        self.assertTrue(self.db.execute("SELECT COUNT(*) FROM observations66").fetchone()[0]>=7)

    def test_retry_healthy(self):
        from core import retry_delay
        self.assertEqual([retry_delay(p,30,8) for p in (1,2,4,8,16,30)],[2]*6)
        self.assertEqual(retry_delay(30,30,8,True),60)

    def test_retry_no_data(self):
        from core import retry_delay
        p=1
        retries=[]
        for _ in range(6):
            p=retry_delay(p,2,0)
            retries.append(p)
        self.assertEqual(retries,[2,4,8,16,30,30])

    def test_singleton(self):
        import worker
        with patch.object(worker,'collect',side_effect=lambda *args: self.assertFalse(worker.run(self.path,'example'))) as collect:
            self.assertTrue(worker.run(self.path,' example '))
            self.assertEqual(collect.call_count,1)

    def test_socket_diagnostics(self):
        from core import Feed
        from unittest.mock import Mock
        with patch('threading.Thread.start'):
            feed=Feed('PRIVATE_MARKER','EUR/USD')
            ws=Mock()
            feed.on_open(ws)
            feed.on_pong(ws,b'')
            feed.on_close(ws,1008,'PRIVATE_MARKER')
            self.assertTrue(feed.restricted)
            self.assertIn('1 pong',str(feed.log))
            self.assertNotIn('PRIVATE_MARKER',str(feed.log))
            feed.close()
            self.assertTrue(feed.done.is_set())

    def test_after_reconnect(self):
        import json
        from core import Feed
        from worker import entry_note
        from unittest.mock import Mock
        with patch('threading.Thread.start'):
            feed=Feed('PRIVATE_MARKER','EUR/USD')
            ws=Mock()
            feed.on_open(ws)
            message=json.dumps(dict(event='price',symbol='EUR/USD',timestamp=self.t,price=1.1))
            feed.message(ws,message)
            self.assertFalse(entry_note(feed.online,feed.prices,''))
            feed.on_close(ws)
            self.assertTrue(entry_note(feed.online,feed.prices,''))
            feed.on_open(ws)
            self.assertTrue(entry_note(feed.online,feed.prices,''))
            feed.message(ws,message)
            self.assertFalse(entry_note(feed.online,feed.prices,''))
            self.assertIn('pausa',str(feed.log))
            feed.close()

import os
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest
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

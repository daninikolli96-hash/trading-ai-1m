import unittest
from demo69 import *
class Demo(unittest.TestCase):
 def test_prices(self):
  db=sqlite3.connect(':memory:')
  setup(db)
  db.execute("insert into decisions(slot,issued,s,score,status) values(60,61.1,'GBPUSD',0.61,'attesa')")
  def tick(t,b,stamp):settle(db,t,[(t,'GBPUSD',b,b+3,stamp)])
  tick(62,95,61)
  tick(64,100,63)
  tick(124,111,123)
  tick(127,102,126)
  self.assertEqual(db.execute('select entry,exit,mid,net from decisions').fetchone(),(64,127,.2,-.1))
  self.assertEqual(total(db),1)
  db.execute("insert into decisions(slot,issued,s,score,status) values(180,181,'GBPUSD',0.39,'attesa')")
  tick(190,90,190)
  self.assertEqual(db.execute('select status from decisions where slot=180').fetchone()[0],'mancante')
  db.close()
 def test_gap(self):
  self.assertIsNone(pick({},set(SYMS)))

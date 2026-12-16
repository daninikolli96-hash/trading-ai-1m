"""Diagnostic tests on invented quotes only. No account or network."""
import os
import io
import zipfile
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch, MagicMock
import pandas as pd

from clock661 import (ABSENT, MISSING, VALID, NOTES, Tape, compare_clock, counts,
                      from_db, opportunities, pilot)
from review66 import audit_old, archive
from verifica_notte import measures
from worker import database

T=1704067200


def log():
    return pd.DataFrame([dict(slot=T,model='test',issued=T+.5,signal='BUY',reason='',score=.8,
        traditional='WAIT',entry=1.1,entry_ts=T-60,entry_rx=T-1,due=T+60.5,outcome='Corretta',
        exit=1.2,exit_ts=T,exit_rx=T+59)])


def tape():
    sec=[-5,-1,3,4.001,59,60.501,63,64.001,179,183,299,303,310]
    v=[1.,1.1,1.3,1.8,1.2,.9,1.3,1.5,1.1,1.2,1.0,1.31,1.2]
    return pd.DataFrame(dict(id=range(1,len(v)+1),received=[T+x for x in sec],
                              ts=[T+int(x//60)*60 for x in sec],price=v))


def compare(data=None,quotes=None):
    return compare_clock(audit_old(log() if data is None else data),
                         tape() if quotes is None else quotes)


class ClockTests(unittest.TestCase):
    def test_decision_is_fixed_no_quote_from_the_future(self):
        rows=compare()
        r=rows.iloc[0]
        self.assertTrue(r.allineato)
        self.assertEqual((r.base_0_price,r.quarto_0_price),(1.1,1.3))
        self.assertEqual((r.base_1_price,r.quarto_1_price),(1.2,1.3))
        self.assertEqual((r.base_1_outcome,r.quarto_1_outcome),('Corretta','Pari'))
        self.assertEqual((r.base_3_outcome,r.quarto_3_outcome),('Pari','Errata'))
        self.assertEqual((r.base_5_outcome,r.quarto_5_outcome),('Errata','Corretta'))
        self.assertEqual(counts(rows).entrambi.tolist(),[1,1,1,1])
        self.assertEqual(pilot(rows)['quarto'],1)

    def test_age_exactly_three_seconds_and_one_millisecond_late(self):
        q=tape()
        q.loc[2,'received']=T+1
        self.assertEqual(Tape(q).at(T+4)[0],VALID)
        q.loc[2,'received']=T+.999
        self.assertEqual(Tape(q).at(T+4)[0],MISSING)
        self.assertEqual(Tape(q).at(T+350)[0],ABSENT)

    def test_no_fallback_to_older_tick(self):
        q=tape()
        q.loc[3,['received','ts']]=[T+4,T-60]
        r=compare(quotes=q).iloc[0]
        self.assertEqual(r.quarto_0,'Etichetta del minuto precedente')
        self.assertEqual(r.quarto_1_outcome,'WAIT')

    def test_same_receipt_last_id_wins(self):
        q=tape()
        q.loc[3,'received']=T+3
        self.assertEqual(Tape(q.iloc[::-1]).at(T+4)[1],1.8)

    def test_bad_tape_fails(self):
        for q in (tape().assign(price=float('nan')),tape().assign(id=2),
                  tape().assign(price=0),tape().drop(index=1),tape().drop(columns='id').iloc[::-1]):
            with self.assertRaises(ValueError):
                Tape(q)

    def test_only_price_blocked_wait_is_eligible(self):
        data=log().assign(signal='WAIT',outcome='WAIT',reason=NOTES[0],entry=None,entry_ts=None,
                          entry_rx=None,exit=None,exit_ts=None,exit_rx=None)
        q=tape().drop(index=1,columns='id')
        rows=compare(data,q)
        self.assertEqual(rows.iloc[0].side,'BUY')
        self.assertEqual(counts(rows).guadagnati.tolist(),[1,1,1,1])
        for sub in [data.assign(score=.5),data.assign(reason='Disconnesso'),
                    data.assign(issued=T+4.001,due=T+64.001),data.assign(score=None)]:
            self.assertTrue(compare(sub,q).empty)
        self.assertTrue(opportunities(data.assign(score=.4)).side.eq('SELL').all())

    def test_wrong_score_direction_or_key(self):
        for bad in (log().assign(score=.2),log().assign(score=None),log().assign(score=1.1),
                    log().assign(model=None),log().assign(due=T+65),
                    pd.concat([log(),log().assign(slot=T+60,model='different')]),
                    pd.concat([log(),log()])):
            with self.assertRaises(ValueError):
                compare(bad)

    def test_readonly_database(self):
        db=database(':memory:')
        self.addCleanup(db.close)
        log().to_sql('decisions',db,if_exists='append',index=False)
        tape().to_sql('ticks',db,if_exists='append',index=False)
        db.execute('PRAGMA query_only=ON')
        n=db.total_changes
        pd.testing.assert_frame_equal(compare(),from_db(db,'test'),check_dtype=False)
        self.assertTrue(from_db(db,'unknown').empty)
        self.assertEqual(n,db.total_changes)
        self.assertFalse(db.in_transaction)

    def test_rejected_quote_also_checked(self):
        q=tape()
        q.loc[4,['received','ts']]=[T+60.4,T]
        bad=log().assign(outcome='Non verificabile',exit_rx=T+60.4)
        self.assertTrue(compare(bad,q).iloc[0].allineato)
        self.assertFalse(compare(bad,q.drop(index=4,columns='id')).iloc[0].allineato)
        self.assertFalse(compare(bad.assign(exit=1.5),q).iloc[0].allineato)

    def test_partial_archive_and_disagreement(self):
        self.assertEqual(counts(compare(quotes=tape().iloc[:-4])).finestre.tolist(),[1,1,0,0])
        self.assertEqual(counts(compare(quotes=tape().iloc[:-2])).finestre.tolist(),[1,1,1,0])
        self.assertEqual(counts(compare(quotes=tape().iloc[1:])).finestre.sum(),0)
        self.assertEqual(counts(compare(quotes=pd.DataFrame())).finestre.sum(),0)
        self.assertEqual(counts(pd.DataFrame()).finestre.sum(),0)
        rows=compare(log().assign(entry=1.09))
        self.assertEqual(counts(rows).finestre.sum(),0)
        self.assertTrue(pilot(rows)['status'].startswith('STOP'))

    def test_first_200_only_full_data_no_substitution(self):
        rows=pd.concat([compare()]*201,ignore_index=True)
        rows['slot']=range(201)
        rows.loc[:40,'base_5']=MISSING
        rows.loc[:39,'quarto_3']=MISSING
        g=pilot(rows.iloc[::-1])
        self.assertEqual((g['complete'],g['base'],g['quarto']),(200,159,160))
        self.assertTrue(g['status'].startswith('Qualità'))
        rows.loc[0,'base_1']=ABSENT
        self.assertEqual(pilot(rows)['complete'],199)
        self.assertTrue(pilot(rows)['status'].startswith('WAIT'))
        rows.loc[0,'base_1']=VALID
        rows.loc[40,'quarto_3']=MISSING
        self.assertTrue(pilot(rows)['status'].startswith('STOP'))

    def test_full_archive_pilot_synthetic(self):
        db=database(':memory:')
        self.addCleanup(db.close)
        db.execute('INSERT INTO ticks(ts,price,received) VALUES(?,?,?)',(T-60,1.1,T-5))
        for i in range(207):
            t=T+60*i
            db.executemany('INSERT INTO ticks(ts,price,received) VALUES(?,?,?)',
                           [(t-60,1.0,t+.2),(t,1.2,t+3)])
            if i<201:
                db.execute('INSERT INTO decisions(slot,model,issued,signal,reason,score,due,outcome) '
                           'VALUES(?,?,?,?,?,?,?,?)',(t,'demo',t+.5,'WAIT',NOTES[0],.9,t+60.5,'WAIT'))
        db.commit()
        start=db.total_changes
        direct=from_db(db,'demo')
        with zipfile.ZipFile(io.BytesIO(archive(db))) as z:
            csv=pd.read_csv(z.open('simulazione.csv'),float_precision='round_trip')
            q=pd.read_csv(z.open('quotazioni.csv'),float_precision='round_trip')
        pairs=compare(csv,q)
        self.assertEqual(len(pairs),201)
        self.assertEqual(len(direct),200)
        self.assertEqual(pilot(pairs),pilot(direct))
        self.assertEqual((pilot(pairs)['base'],pilot(pairs)['quarto']),(0,200))
        self.assertEqual(counts(pairs).quarto_pari.tolist(),[0,201,201,201])
        self.assertEqual(measures(csv).proposte_fermate_solo_per_prezzo,201)
        self.assertEqual(db.total_changes,start)

    def test_control_aggregate_same_sample(self):
        a=measures(log())
        self.assertEqual((a.corrette,a.errate,a.sempre_buy_corrette,a.sempre_sell_corrette),(1,0,1,0))
        b=measures(log().assign(exit=1.1,outcome='Pari'))
        self.assertEqual((b.direzioni_valutabili,b.pari,b.prezzi_verificabili_1_min),(0,1,1))

    def test_offline_ui_mock_no_key_no_service(self):
        class EndOfPage(Exception):
            pass
        ui=MagicMock()
        ui.cache_resource=lambda f:f
        ui.text_input.return_value=''
        ui.stop.side_effect=EndOfPage
        uploads=[MagicMock(),MagicMock()]
        for f,d in zip(uploads,[log(),tape()]):
            f.getvalue.return_value=d.to_csv(index=False).encode()
        ui.file_uploader.side_effect=uploads
        with patch.dict(sys.modules,streamlit=ui),patch.dict(os.environ,FX_EXTERNAL='0',
                TWELVE_DATA_API_KEY=''),patch('worker.run') as start, self.assertRaises(EndOfPage):
            runpy.run_path(str(Path(__file__).with_name('app.py')))
        start.assert_not_called()
        ui.warning.assert_not_called()
        self.assertEqual(ui.dataframe.call_args.args[0]['Casi'].tolist(),[1,1,1,1])

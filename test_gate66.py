import unittest

import numpy as np
import pandas as pd

from stats66 import gate66


DAY = 86400
START = 1704067200
END = START + 30 * DAY


def fixture(days=20, per_day=50):
    i = np.arange(days * per_day).repeat(6)
    slot = START + (i // per_day) * DAY + (i % per_day) * 60
    inverse = np.arange(len(i)) % 6 >= 3
    h = np.tile([1, 3, 5], len(i) // 3)
    rising = i % 2 == 0
    up = np.where(h == 1, rising, ~rising)
    buy = rising ^ inverse
    return pd.DataFrame(dict(model='A', slot=slot, issued=slot + .25, minutes=h,
                             signal=np.where(buy, 'BUY', 'SELL'), entry=1.,
                             exit=np.where(up, 1.1, .9),
                             strategy=np.where(inverse, 'inversione', 'gb'),
                             outcome=np.where(up == buy, 'Corretta', 'Errata')))


class GateTest(unittest.TestCase):
    def test_fixed_window_and_intervals(self):
        d = fixture()
        early = gate66(d, END - 1)
        self.assertIn('in corso', early['status'])
        self.assertTrue(early['table'].low_pp.isna().all())
        r = gate66(d.sample(frac=1, random_state=5), END)
        self.assertEqual((r['end'], r['n'], r['days'], r['coverage']), (END, 1000, 20, 1.))
        self.assertIn('replica indipendente', r['status'])
        self.assertIn('1 min', r['status'])
        self.assertEqual(len(r['table']), 12)
        np.testing.assert_array_equal(r['table'].low_pp,
                                      [50, 50, 100, -50, -50, -100, -50, -50, -100, 100, 100, 0])

    def test_inversione_required_and_stop(self):
        d = fixture()
        for field in ['signal', 'outcome']:
            d.loc[d.strategy == 'inversione', field] = d.loc[d.strategy == 'gb', field].to_numpy()
        r = gate66(d, END)
        self.assertIn('STOP', r['status'])
        self.assertEqual(r['table'].low_pp.iloc[2], 0.)

    def test_mismatch_and_tie(self):
        for field, value in [('issued', START + .26), ('entry', 1.05), ('exit', 1.2)]:
            x = fixture(1, 2)
            x.loc[3, field] = value
            r = gate66(x, END)
            self.assertEqual(r['n'], 1)
            self.assertEqual(r['coverage'], 1.)
        x = fixture(1, 2)
        x.loc[0, ['outcome', 'exit']] = ['Pari', 1.]
        r = gate66(x, END)
        self.assertEqual((r['n'], r['coverage']), (1, 1.))
        self.assertTrue(r['table'].high_pp.isna().all())

    def test_coverage_pending(self):
        x = fixture(1, 5)
        x.loc[2, 'outcome'] = 'Attesa'
        self.assertEqual(gate66(x, END - 1)['coverage'], 1.)
        self.assertEqual(gate66(x, END)['coverage'], .8)
        x.loc[6, 'outcome'] = 'Non verificabile'
        self.assertEqual(gate66(x, END)['coverage'], .6)

    def test_coverage_and_days_block_inference(self):
        d = fixture(20, 70)
        d.loc[(d.slot % DAY < 20 * 60) & (d.strategy == 'gb'), 'outcome'] = 'Non verificabile'
        r = gate66(d, END)
        self.assertEqual(r['n'], 1000)
        self.assertLess(r['coverage'], .8)
        self.assertTrue(r['table'].high_pp.isna().all())
        self.assertTrue(gate66(fixture(19, 60), END)['table'].high_pp.isna().all())
        self.assertTrue(gate66(fixture(20, 49), END)['table'].high_pp.isna().all())

    def test_pilot_fixed_even_if_later_coverage_improves(self):
        d = fixture(21, 60)
        ix = d[(d.strategy=='gb') & (d.minutes==3)].index
        d.loc[ix[:41], 'outcome'] = 'Non verificabile'
        r = gate66(d, END)
        self.assertEqual((r['pilot_ok'],r['pilot_n']),(159,200))
        self.assertIn('STOP tecnico',r['status'])
        self.assertTrue(r['table'].low_pp.isna().all())
        d.loc[ix[40], 'outcome']='Errata'
        self.assertEqual(gate66(d, END)['pilot_ok'],160)

    def test_end_cutoff_and_duplicates(self):
        d = fixture(1, 2)
        d.loc[6:, ['slot', 'issued']] = [END - 300, END - 300]
        self.assertEqual(gate66(d, END)['n'], 2)
        d.loc[6:, 'issued'] += .001
        self.assertEqual(gate66(d, END + DAY)['n'], 1)
        with self.assertRaises(ValueError):
            gate66(pd.concat([d, d]), END)
        self.assertIsNone(gate66(pd.DataFrame(), END)['end'])
        self.assertEqual(gate66(d[d.strategy == 'inversione'], END)['coverage'], 0.)


if __name__ == '__main__':
    unittest.main()

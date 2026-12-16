import unittest

import numpy as np
import pandas as pd

from stats66 import paired, summary


def sample(count=3, strategy='gb'):
    rows = []
    for i in range(count):
        slot = 1704067200 + 86400 * i
        for minutes in (1, 3, 5):
            up = minutes == 1 or (minutes == 3 and i % 2 == 0)
            signal = 'SELL' if i % 3 == 2 else 'BUY'
            hit = (signal == 'BUY') == up
            rows.append(dict(strategy=strategy, model='A', slot=slot, issued=slot + .25,
                             minutes=minutes, signal=signal, entry=1.5, exit=1.6 if up else 1.4,
                             outcome='Corretta' if hit else 'Errata'))
    return pd.DataFrame(rows)


class Stats66Test(unittest.TestCase):
    def test_matched_sample_and_direction(self):
        d = sample().sample(frac=1, random_state=8)
        d = pd.concat([d, sample(1, 'ema')])
        g = summary(d).query('strategy=="gb"')
        self.assertEqual(list(g.wins), [2, 1, 1])
        self.assertEqual(list(g.sell_wins), [0, 1, 3])
        self.assertEqual(list(g.common_n), [3] * 3)
        p = paired(d)
        self.assertEqual(len(p), 9)
        self.assertTrue(p.low_pp.isna().all())
        self.assertTrue((p.days == 3).all())
        np.testing.assert_allclose(p.delta_pp, np.array([-1, 2, -1, 0, 1, -2, 1, 1, 0]) * 100 / 3)

    def test_exclusions_and_missing_duration(self):
        d = sample(6)
        d.loc[0, ['outcome', 'exit']] = ['Pari', 1.5]
        d.loc[3, 'outcome'] = 'Non verificabile'  # price present, intentionally rejected
        d.loc[6, ['signal', 'outcome']] = ['WAIT', 'WAIT']
        d.loc[9, 'outcome'] = 'Attesa'
        d = d.drop(index=12)
        g = summary(d)
        self.assertEqual(list(g.common_n), [1, 1, 1])
        self.assertEqual(g.iloc[0][['ties', 'missing', 'pending', 'wait', 'n']].tolist(), [1]*5)
        self.assertTrue((paired(d).n == 1).all())

    def test_inconsistent_rows_and_inputs(self):
        for field, value in [('issued', 1704067200.75), ('entry', 1.51),
                             ('exit', np.nan), ('signal', 'SELL'), ('outcome', 'Errata')]:
            d = sample(1)
            d.loc[0, field] = value
            self.assertEqual(summary(d).common_n.sum(), 0, field)
            self.assertTrue(paired(d).delta_pp.isna().all())
        mixed = sample()
        mixed.loc[0, 'model'] = 'B'
        for f in (summary, paired):
            with self.assertRaises(ValueError):
                f(mixed)
            with self.assertRaises(ValueError):
                f(pd.concat([sample(), sample()]))
        self.assertTrue(summary(pd.DataFrame()).empty)
        self.assertTrue((paired(sample(), 'missing').n == 0).all())

    def test_repeated_block_bootstrap(self):
        x = sample(24)
        self.assertTrue(paired(x).low_pp.isna().all())
        self.assertTrue(paired(x, min_n=10, min_days=25).high_pp.isna().all())
        p = paired(x, min_n=10)
        self.assertTrue((p.low_pp <= p.high_pp).all())
        self.assertTrue((p.days == 24).all())
        pd.testing.assert_frame_equal(p, paired(x.iloc[::-1], min_n=10))

    def test_counts_are_per_signal_not_daily_averages(self):
        d = sample(3)
        d.loc[6:8, ['slot', 'issued']] -= 86400 - 60
        p = paired(d)
        self.assertTrue((p.days == 2).all())
        self.assertAlmostEqual(p.iloc[0].delta_pp, -100/3)


if __name__ == '__main__':
    unittest.main()

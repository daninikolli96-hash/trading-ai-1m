"""Confronti appaiati per la simulazione 6.6. I conteggi sono per singolo modello."""
from itertools import combinations

import numpy as np
import pandas as pd

DURATIONS = (1, 3, 5)
KEY = ['strategy', 'slot']
GROUP = ['strategy', 'minutes']
FIELDS = KEY + ['model', 'issued', 'minutes', 'signal', 'outcome', 'entry', 'exit']
COUNTS = ['n', 'wins', 'losses', 'ties', 'missing', 'pending', 'wait',
          'buy_wins', 'sell_wins', 'common_n', 'common_wins', 'common_buy', 'common_sell']
PAIRED = ['comparison', 'n', 'days', 'delta_pp', 'low_pp', 'high_pp']


def _checked(d):
    """Retain the reported exclusions even where a candidate exit is present."""
    x = d[FIELDS].copy().reset_index(drop=True)
    if x.model.isna().any() or x.model.nunique() != 1:
        raise ValueError('Selezionare un unico modello.')
    for field in ['issued', 'entry', 'exit', 'slot', 'minutes']:
        x[field] = pd.to_numeric(x[field], errors='coerce').astype(float)
    if (x.strategy.isna().any() or not x.minutes.isin(DURATIONS).all()
            or not np.isfinite(x.slot).all() or (x.slot % 1 != 0).any()):
        raise ValueError('Chiavi di confronto non valide.')
    x['minutes'] = x.minutes.astype(int)
    if x.duplicated(KEY + ['minutes']).any():
        raise ValueError('Decisioni duplicate per strategia, minuto e durata.')
    s, o = x.signal, x.outcome
    ready = (s.isin(['BUY', 'SELL']) & np.isfinite(x.issued) & np.isfinite(x.entry)
             & (x.entry > 0) & np.isfinite(x.exit) & (x.exit > 0))
    higher = x.exit > x.entry
    hit = (s == 'BUY') == higher
    x['n'] = (ready & (x.entry != x.exit)
              & ((hit & o.eq('Corretta')) | (~hit & o.eq('Errata')))).fillna(False)
    x['wins'] = x.n & hit
    x['losses'] = x.n & ~hit
    x['ties'] = (ready & (x.entry == x.exit) & o.eq('Pari')).fillna(False)
    x['pending'] = (s.isin(['BUY', 'SELL']) & o.eq('Attesa')).fillna(False)
    x['wait'] = (s.eq('WAIT') & o.eq('WAIT')).fillna(False)
    x['missing'] = ~(x.n | x.ties | x.pending | x.wait)
    x['buy_wins'] = x.n & higher
    x['sell_wins'] = x.n & ~higher
    x['common_n'] = False
    valid = x[x.n]
    if len(valid):
        # Three valid rows plus the duplicate-key guard imply exactly 1, 3, 5.
        g = valid.groupby(KEY, sort=False, observed=True)
        same = g.minutes.transform('size').eq(3)
        for k in ['issued', 'signal', 'entry']:
            same &= g[k].transform('nunique').eq(1)
        x.loc[valid.index[same], 'common_n'] = True
    for target, source in [('common_wins', 'wins'), ('common_buy', 'buy_wins'),
                           ('common_sell', 'sell_wins')]:
        x[target] = x.common_n & x[source]
    return x


def summary(d):
    """Count all records and the directionally evaluable intersection, separately."""
    if d.empty:
        return pd.DataFrame(columns=GROUP + COUNTS)
    x = _checked(d)
    return (x.groupby(GROUP, observed=True, sort=True)[COUNTS]
            .sum().astype('int64').reset_index())


def _intervals(by_day):
    """Circular moving blocks of 3 observed UTC days. Resample all contrasts jointly."""
    days, ncols = by_day.shape
    # Draw exactly 'days' days per replicate, truncating only the final block.
    block = min(3, max(1, days // 2))
    offsets = np.arange(0, days, block)
    lengths = np.minimum(block, days - offsets)
    prefix = np.vstack([np.zeros(ncols), np.vstack([by_day, by_day[:block]]).cumsum(axis=0)])
    rng = np.random.default_rng(660135)
    values = np.empty((20_000, ncols - 1))
    for pos in range(0, len(values), 500):
        starts = rng.integers(0, days, size=(500, len(offsets)))
        totals = (prefix[starts + lengths] - prefix[starts]).sum(axis=1)
        # Column zero contains paired counts. Weight each observation equally.
        values[pos:pos + 500] = 100 * totals[:, 1:] / totals[:, :1]
    # Bonferroni over every contrast provided by this prespecified family.
    tail = .05 / (2 * values.shape[1])
    return np.quantile(values, [tail, 1 - tail], axis=0)


def paired(d, strategy='gb', min_n=1000, min_days=20):
    """Exploratory differences in percentage points on exactly the same decisions.

    Intervals cover the nine contrasts for ONE prespecified strategy. No adjustment
    for choosing a strategy, repeated looks, nonrandom omissions or changing markets.
    Empty or insufficient samples keep their labels and have undefined intervals.
    """
    labels = [f'{h} min − sempre {base}' for h in DURATIONS for base in ('BUY', 'SELL')]
    labels += [f'{a} min − {b} min' for a, b in combinations(DURATIONS, 2)]
    out = pd.DataFrame(dict(comparison=labels, n=0, days=0, delta_pp=np.nan,
                            low_pp=np.nan, high_pp=np.nan), columns=PAIRED)
    if d.empty:
        return out
    data = d.loc[d.strategy == strategy]
    if data.empty:
        return out
    x = _checked(data)
    common = x.loc[x.common_n].sort_values(['slot', 'minutes'])
    if common.empty:
        return out
    win = common.wins.to_numpy(dtype=int).reshape(-1, 3)
    buy = common.buy_wins.to_numpy(dtype=int).reshape(-1, 3)
    diffs = [win[:, i] - base for i in range(3) for base in (buy[:, i], 1 - buy[:, i])]
    diffs.extend(win[:, i] - win[:, j] for i, j in combinations(range(3), 2))
    contrasts = np.column_stack(diffs)
    utc_day = np.floor(common.issued.to_numpy()[::3] / 86400)
    day_totals = (pd.DataFrame(np.column_stack([np.ones(len(win)), contrasts]))
                  .groupby(utc_day, sort=True).sum().to_numpy())
    out['n'] = len(win)
    out['days'] = len(day_totals)
    out['delta_pp'] = 100 * contrasts.mean(axis=0)
    if len(win) >= min_n and len(day_totals) >= max(min_days, 2):
        out['low_pp'], out['high_pp'] = _intervals(day_totals)
    return out


def gate66(d, now):
    """Fixed 30-day screen for GB. Only a separate, untouched period can confirm it.

    Coverage uses all emitted GB decisions, including verified ties. Inference
    requires complete directional triplets also matched to active inversione.
    The twelve contrasts share the same resampled days and Bonferroni family.
    """
    now = float(now)
    if not np.isfinite(now):
        raise ValueError('Ora di valutazione non valida.')
    labels = [f'{h} min − {base}' for h in DURATIONS
              for base in ('sempre BUY', 'sempre SELL', 'inversione')]
    labels += [f'{a} min − {b} min' for a, b in combinations(DURATIONS, 2)]
    out = pd.DataFrame(dict(comparison=labels, n=0, days=0, delta_pp=np.nan,
                            low_pp=np.nan, high_pp=np.nan), columns=PAIRED)
    report = dict(n=0, days=0, coverage=0., pilot_n=0, pilot_ok=0, end=None,
                  status='Dati insufficienti', table=out)
    if d.empty:
        return report
    x = _checked(d)
    if not np.isfinite(x.issued).all() or (x.issued < x.slot).any():
        raise ValueError('Orario di emissione non valido.')
    end = float(x.slot.min() + 30 * 86400)
    finished = now >= end
    report['end'] = end
    report['status'] = 'Dati insufficienti · WAIT' if finished else 'Prova in corso · WAIT'
    # No future labels or partial five-minute windows, even on a historical replay.
    x = x.loc[x.issued + 300 <= min(now, end)]
    gb = x.loc[(x.strategy == 'gb') & x.signal.isin(['BUY', 'SELL'])]
    if gb.empty:
        return report
    groups = gb.groupby('slot', sort=False)
    matured = ~groups.pending.any() if not finished else groups.size().gt(0)
    verified = ((gb.n | gb.ties).groupby(gb.slot, sort=False).sum() == 3)
    for k in ['signal', 'issued', 'entry']:
        verified &= groups[k].nunique().eq(1)
    if matured.any():
        report['coverage'] = float(verified[matured].mean())

    # A feasibility check only. Never select by win rate or extend a failing pilot.
    pilot = verified.sort_index().iloc[:200]
    pilot_done = matured.reindex(pilot.index)
    report['pilot_n'] = int(pilot_done.sum())
    report['pilot_ok'] = int((pilot & pilot_done).sum())
    failed = report['pilot_n'] == 200 and report['pilot_ok'] < 160
    if failed:
        report['status'] = 'STOP tecnico · quotazioni insufficienti'
    keys = ['slot', 'minutes', 'issued', 'entry', 'exit']
    left = gb.loc[gb.common_n, keys + ['wins', 'buy_wins']]
    right = x.loc[x.common_n & x.strategy.eq('inversione'), keys + ['wins']]
    both = left.merge(right, on=keys, suffixes=('', '_inv'), validate='one_to_one')
    both = both.loc[both.groupby('slot').minutes.transform('size').eq(3)]
    if both.empty:
        return report
    both = both.sort_values(['slot', 'minutes'])
    win = both.wins.to_numpy(dtype=int).reshape(-1, 3)
    buy = both.buy_wins.to_numpy(dtype=int).reshape(-1, 3)
    inv = both.wins_inv.to_numpy(dtype=int).reshape(-1, 3)
    diffs = [win[:, i] - base for i in range(3)
             for base in (buy[:, i], 1 - buy[:, i], inv[:, i])]
    diffs.extend(win[:, i] - win[:, j] for i, j in combinations(range(3), 2))
    contrasts = np.column_stack(diffs)
    utc_day = np.floor(both.issued.to_numpy()[::3] / 86400)
    totals = (pd.DataFrame(np.column_stack([np.ones(len(win)), contrasts]))
              .groupby(utc_day, sort=True).sum().to_numpy())
    report['n'] = out['n'] = len(win)
    report['days'] = out['days'] = len(totals)
    out['delta_pp'] = 100 * contrasts.mean(axis=0)
    if failed or not finished or len(win) < 1000 or len(totals) < 20 or report['coverage'] < .8:
        return report
    out['low_pp'], out['high_pp'] = _intervals(totals)
    passes = (out.low_pp.to_numpy()[:9].reshape(3, 3) > 0).all(axis=1)
    candidates = [str(h) for h, passed in zip(DURATIONS, passes) if passed]
    report['status'] = ('Solo replica indipendente · ' + ', '.join(candidates) + ' min'
                        if candidates else 'STOP · vantaggio non dimostrato')
    return report

"""Aggregates from the recorded control log only. No tick reconstruction."""
import argparse
from pathlib import Path

import pandas as pd
from clock661 import opportunities, PILOT
from review66 import audit_old

def measures(data):
    d=audit_old(data).sort_values('slot')
    p=opportunities(d)
    s=d[d.signal!='WAIT']
    ok=s[s.outcome.isin(['Corretta','Errata'])]
    def verified(group):
        return group.outcome.isin(['Corretta','Errata','Pari']).sum()
    missing=s[s.outcome.eq('Non verificabile')]
    prev=(missing.exit_ts.mod(60).eq(0)&(missing.exit_rx-missing.exit_ts).between(60,120,inclusive='left'))
    return pd.Series({
        'minuti_registrati':len(d),'proposte_entro_secondo_04':len(p),
        'proposte_fermate_solo_per_prezzo':p.signal.eq('WAIT').sum(),
        'wait_totali':d.signal.eq('WAIT').sum(),'segnali_emessi':len(s),
        'in_attesa':s.outcome.eq('Attesa').sum(),
        'non_verificabili':len(missing),'di_cui_etichetta_minuto_precedente':prev.sum(),
        'di_cui_senza_prezzo':missing.exit.isna().sum(),
        'prezzi_verificabili_1_min':verified(s),'pari':s.outcome.eq('Pari').sum(),
        'direzioni_valutabili':len(ok),'corrette':ok.outcome.eq('Corretta').sum(),
        'errate':ok.outcome.eq('Errata').sum(),'sempre_buy_corrette':(ok.exit>ok.entry).sum(),
        'sempre_sell_corrette':(ok.exit<ok.entry).sum(),
        'prime_proposte':len(p.head(PILOT)),'prezzi_verificabili_1_min_prime_proposte':verified(p.head(PILOT)),
        'prime_emissioni':len(s.head(PILOT)),'prezzi_verificabili_1_min_prime_emissioni':verified(s.head(PILOT)),
    },dtype=int,name='conteggio')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Riepilogo del controllo a 60 s per un singolo modello')
    parser.add_argument('registro',type=Path)
    opt=parser.parse_args()
    print(measures(pd.read_csv(opt.registro,float_precision='round_trip')).to_csv(index_label='voce'),end='')

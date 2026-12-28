"""Replay one frozen ALFA snapshot with optional reviewed execution data."""
import argparse
import json
from pathlib import Path

from research.p0_capital import capital
from research.p0_passage import passage
from research.p0_router import choose, markouts, router, summarize


def report(state, evidence=None):
    evidence = evidence or {}
    pairs = []
    choices = []
    for sample in sorted(evidence.get('samples', []), key=lambda r: r['event']['decision_ms']):
        event = sample['event']
        choices.append(dict(signal_event_key=event['signal_event_key'], **choose(event, pairs)))
        pairs.append(router(event, sample['quotes'], sample['asof_ms'],
                            sample.get('complete_through_ms')))
    observed = []
    for row in state.get('instruments', []):
        if row.get('phase') != 'OPEN':
            continue
        labels = markouts(row['symbol'], row['side'], row['entry'], row['opened_ts'],
                          evidence.get('quotes', []), state['updated_ts'])
        observed.append(dict(symbol=row['symbol'], fill_ms=row['opened_ts'],
                             markout_bps=labels, observed=sum(v is not None for v in labels.values())))
    return dict(mode='OFFLINE_ONLY', updated_ts=state.get('updated_ts'),
                capital=capital(state, evidence.get('second')), passage=passage(state),
                execution=dict(observed_open=observed, pairs=pairs, choices=choices,
                               summary=summarize(pairs)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('snapshot', type=Path)
    p.add_argument('--evidence', type=Path)
    args = p.parse_args()
    state = json.loads(args.snapshot.read_bytes())
    data = json.loads(args.evidence.read_bytes()) if args.evidence else None
    print(json.dumps(report(state, data), sort_keys=True, allow_nan=False))


if __name__ == '__main__':
    main()

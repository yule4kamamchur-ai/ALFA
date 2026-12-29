"""Shared primary PAPER placement clock, independent of model and order type."""
WINDOW_MS = 6 * 60 * 60 * 1000


def cooling(book, candidate, now):
    import alfa_high_freq_paper as hf
    window=hf.COOLDOWN_MS if hf.registered(candidate) else WINDOW_MS
    key = candidate['symbol'], candidate['side']
    for slot in book.get('_v167_slots', ()):
        for suffix in ('_history', '_unfilled'):
            for row in reversed(book.get(slot + suffix, ())):
                if (row.get('symbol'), row.get('side')) != key:
                    continue
                for field in ('placed_ts', 'opened_ts', 'closed_ts', 'ts'):
                    stamp = row.get(field)
                    if type(stamp) is int and stamp > 0:
                        if stamp > now - window:
                            return True
                        break
    return False

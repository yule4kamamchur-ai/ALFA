"""Six-hour primary order cooldown, derived from the existing ledger."""
WINDOW = 6 * 3600000


def blocked(book, symbol, side, now):
    """Count actual primary placements including expired orders, never forecasts."""
    for slot in book.get('_v167_slots', ()):
        for suffix in ('_history', '_unfilled', '_active'):
            rows = book.get(slot + suffix)
            for row in ([rows] if suffix == '_active' else rows or ()):
                if not row or row.get('symbol') != symbol or row.get('side') != side:
                    continue
                ts = row.get('placed_ts') or row.get('opened_ts')
                if type(ts) is not int or ts > now - WINDOW:
                    return True
    return False

MIN_START_GAP = 5


def find_window_conflicts(beat, starts):
    return tuple(sorted({start for start in starts if abs(start - beat) < MIN_START_GAP}))


def occupied_windows(records, request_id, beat):
    confirmed = []
    unresolved = []
    for record in records:
        if record.request_id == request_id:
            continue
        if record.state == 'aired':
            confirmed.append(record.receipt['beat'])
        elif record.state == 'accepted':
            confirmed.append(record.beat)
        elif record.state in {'sending', 'withdrawing'}:
            unresolved.append(record.beat)
    return find_window_conflicts(beat, confirmed), find_window_conflicts(beat, unresolved)

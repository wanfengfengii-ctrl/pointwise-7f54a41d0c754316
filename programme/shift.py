def get_shift(store, programme):
    lineup = store.get(programme)
    if lineup is None:
        return {'state': 'not_found'}
    return lineup.describe()


def finish_shift(store, lineup, completed_beat, final_sequence):
    if lineup.state != 'open' or completed_beat != lineup.timeline.last:
        raise RuntimeError('only completion of the scheduled last beat can finish a shift')
    store.record_finished(lineup.programme, final_sequence)

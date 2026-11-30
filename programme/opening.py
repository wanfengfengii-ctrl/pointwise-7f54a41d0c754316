from programme.timeline import compile_timeline


def open_programme(store, programme, source):
    try:
        timeline = compile_timeline(source)
    except ValueError as error:
        return {'state': 'rejected', 'reason': 'invalid_lineup', 'detail': str(error)}
    existing = store.get(programme)
    if existing is not None:
        if existing.timeline.source() != timeline.source():
            return {'state': 'rejected', 'reason': 'lineup_frozen'}
        return existing.describe()
    store.insert_opened(programme, timeline)
    return store.get(programme).describe()

from dataclasses import asdict

from materials.archive import FrozenCopy
from materials.preview import make_preview


def release_copy(store, lookup_programme, programme, copy_id, revision, prompt_id):
    state, preview = make_preview(store.connection, copy_id, revision)
    if preview is None:
        return {'state': 'rejected', 'reason': state}
    candidate = FrozenCopy(prompt_id, programme, **asdict(preview))
    existing = store.get(prompt_id)
    if existing is None:
        lineup = lookup_programme(programme)
        if lineup is None:
            return {'state': 'pending', 'reason': 'playout_unavailable'}
        if lineup['state'] not in {'open', 'finished'}:
            return {'state': 'rejected', 'reason': 'unknown_programme'}
        with store.connection:
            existing = store.insert(candidate)
    if existing != candidate:
        return {'state': 'rejected', 'reason': 'prompt_id_conflict'}
    return {'state': 'released', 'copy': asdict(existing)}

from dataclasses import replace

from desk.status import RequestRecord, TERMINAL_STATES, reflect_outcome, request_status
from desk.windows import occupied_windows
from programme.timeline import compile_timeline


def admit(ledger, archive, peer, programme, request_id, prompt_id, beat):
    record = ledger.get(programme, request_id)
    if record is not None:
        if (record.prompt_id, record.beat) != (prompt_id, beat):
            return {'state': 'rejected', 'reason': 'identity_mismatch'}
        if record.state in TERMINAL_STATES:
            return record.public()
        if record.state in {'accepted', 'withdrawing'}:
            return request_status(ledger, peer.lookup, programme, request_id)
    else:
        record = ledger.save(RequestRecord(programme, request_id, prompt_id, beat, 'waiting'))

    copy = archive.get(prompt_id)
    if record.state == 'sending':
        # A committed send intent can already have reached playout. Replay its exact command.
        return submit(ledger, peer, record, copy)
    if copy is None or copy.programme != programme:
        return reject(ledger, record, 'invalid_frozen_copy')
    shift = peer.lineup(programme)
    if shift is None:
        return ledger.save(replace(record, reason='playout_unavailable', conflicts=())).public()
    if shift['state'] == 'not_found':
        return reject(ledger, record, 'unknown_programme')
    if not compile_timeline(shift['lineup']).contains(beat):
        return reject(ledger, record, 'outside_lineup')
    if shift['current'] is not None and beat <= shift['current']:
        return reject(ledger, record, 'expired')

    confirmed, unresolved = occupied_windows(ledger.list_for_programme(programme), request_id, beat)
    if confirmed:
        return reject(ledger, record, 'window_conflict', confirmed)
    if unresolved:
        return ledger.save(replace(record, reason='window_pending', conflicts=unresolved)).public()
    sending = ledger.save(replace(record, state='sending', reason='delivery_pending', conflicts=()))
    return submit(ledger, peer, sending, copy)


def reject(ledger, record, reason, conflicts=()):
    return ledger.save(replace(record, state='rejected', reason=reason, conflicts=conflicts)).public()


def submit(ledger, peer, record, copy):
    command = {
        **record.binding(), 'copy_id': copy.copy_id, 'revision': copy.revision,
        'reviewer': copy.reviewer, 'text': copy.text,
    }
    return reflect_outcome(ledger, record, peer.receive(command), from_receive=True)

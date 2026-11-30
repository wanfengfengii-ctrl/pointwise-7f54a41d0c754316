from dataclasses import replace

from desk.status import TERMINAL_STATES, reflect_outcome


def withdraw(ledger, cancel_at_playout, programme, request_id):
    record = ledger.get(programme, request_id)
    if record is None:
        return {'state': 'not_found'}
    if record.state in TERMINAL_STATES:
        return record.public()
    if record.state == 'waiting':
        # locally waiting requests have never been sent to playout
        return ledger.save(replace(record, state='withdrawn', reason=None, conflicts=())).public()
    if record.state != 'withdrawing':
        record = ledger.save(replace(record, state='withdrawing', reason='withdrawal_pending'))
    return reflect_outcome(ledger, record, cancel_at_playout(programme, request_id))

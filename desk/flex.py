import json
from dataclasses import dataclass, replace

from desk.windows import MIN_START_GAP
from programme.timeline import compile_timeline
from station_policy import yield_policy


PENDING_STATES = frozenset({'waiting', 'sending'})
TERMINAL_STATES = frozenset({'aired', 'rejected'})
# States where a flex order is actually committed at playout and therefore
# owns the programme's single flex slot (even after it airs, a programme keeps
# only one successful flex commitment).
COMMITTED_STATES = frozenset({'sending', 'accepted', 'aired'})


@dataclass(frozen=True)
class FlexRecord:
    programme: str
    request_id: str
    prompt_id: str
    early_beat: int
    late_beat: int
    state: str
    reason: str | None = None
    selected_beat: int | None = None
    receipt: dict | None = None

    def binding(self):
        return {
            'programme': self.programme, 'request_id': self.request_id,
            'prompt_id': self.prompt_id, 'early_beat': self.early_beat,
            'late_beat': self.late_beat,
        }

    def public(self):
        state = 'pending' if self.state in PENDING_STATES else self.state
        result = {**self.binding(), 'state': state}
        if self.reason is not None:
            result['reason'] = self.reason
        if self.selected_beat is not None:
            result['selected_beat'] = self.selected_beat
        if self.receipt is not None:
            result['beat'] = self.receipt['beat']
            result['receipt'] = self.receipt
        return result


class FlexLedger:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS flex_requests (
                programme TEXT NOT NULL, request_id TEXT NOT NULL, prompt_id TEXT NOT NULL,
                early_beat INTEGER NOT NULL, late_beat INTEGER NOT NULL,
                state TEXT NOT NULL, reason TEXT, selected_beat INTEGER, receipt TEXT,
                PRIMARY KEY (programme, request_id)
            )
        ''')

    def get(self, programme, request_id):
        row = self.connection.execute(
            'SELECT * FROM flex_requests WHERE programme = ? AND request_id = ?',
            (programme, request_id),
        ).fetchone()
        return None if row is None else self._read(row)

    def save(self, record):
        receipt = None if record.receipt is None else json.dumps(record.receipt)
        with self.connection:
            written = self.connection.execute('''
                INSERT INTO flex_requests VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (programme, request_id) DO UPDATE SET
                    state = excluded.state, reason = excluded.reason,
                    selected_beat = excluded.selected_beat, receipt = excluded.receipt
                WHERE flex_requests.prompt_id = excluded.prompt_id
                  AND flex_requests.early_beat = excluded.early_beat
                  AND flex_requests.late_beat = excluded.late_beat
            ''', (
                record.programme, record.request_id, record.prompt_id,
                record.early_beat, record.late_beat, record.state,
                record.reason, record.selected_beat, receipt,
            ))
            if written.rowcount != 1:
                raise RuntimeError('a flex request binding cannot change')
        return record

    def list_for_programme(self, programme):
        rows = self.connection.execute(
            'SELECT * FROM flex_requests WHERE programme = ? ORDER BY early_beat, request_id',
            (programme,),
        )
        return [self._read(row) for row in rows]

    @staticmethod
    def _read(row):
        values = dict(row)
        if values['receipt'] is not None:
            values['receipt'] = json.loads(values['receipt'])
        return FlexRecord(**values)


def locked_start(record):
    """A flex order's fixed start once it has aired or been pinned to a beat."""
    if record.receipt is not None:
        return record.receipt['beat']
    return record.selected_beat


def is_live(record):
    return record.state in COMMITTED_STATES


def candidate_blockers(ordinary_records, candidate):
    """Return (confirmed, unresolved) ordinary starts near ``candidate``.

    A withdrawn ordinary keeps its start permanently disqualifying under the
    ``permanent`` yield policy; under ``restore`` it releases the candidate.
    A still-withdrawing ordinary has not been confirmed unplayed, so it keeps
    holding the candidate under either policy.
    """
    policy = yield_policy()
    confirmed, unresolved = [], []
    for record in ordinary_records:
        if abs(record.beat - candidate) >= MIN_START_GAP:
            continue
        if record.state == 'aired':
            confirmed.append(record.beat)
        elif record.state == 'accepted':
            confirmed.append(record.beat)
        elif record.state == 'withdrawn':
            if policy == 'permanent':
                confirmed.append(record.beat)
        elif record.state == 'sending':
            unresolved.append(record.beat)
        elif record.state == 'withdrawing':
            unresolved.append(record.beat)
    return confirmed, unresolved


def playable_candidates(record, ordinary_records, current):
    """Candidates still open for a flex order that has not yet been locked."""
    candidates = []
    for candidate in (record.early_beat, record.late_beat):
        if current is not None and candidate <= current:
            continue
        confirmed, unresolved = candidate_blockers(ordinary_records, candidate)
        if confirmed or unresolved:
            continue
        candidates.append(candidate)
    return candidates


def admit_flex(ledger, flex_ledger, archive, peer, programme, request_id,
               prompt_id, early_beat, late_beat):
    if ledger.get(programme, request_id) is not None:
        # The number already belongs to an ordinary request in this programme.
        return {'state': 'rejected', 'reason': 'identity_mismatch'}
    existing = flex_ledger.get(programme, request_id)
    if existing is not None:
        if (existing.prompt_id, existing.early_beat, existing.late_beat) != (
                prompt_id, early_beat, late_beat):
            return {'state': 'rejected', 'reason': 'identity_mismatch'}
        if existing.state in TERMINAL_STATES:
            return existing.public()
        if existing.state == 'accepted':
            return flex_status(flex_ledger, peer, programme, request_id)
        if existing.state == 'sending':
            copy = archive.get(prompt_id)
            if copy is not None and copy.programme == programme:
                return _replay(flex_ledger, peer, existing, copy)
        record = existing
    else:
        record = flex_ledger.save(FlexRecord(
            programme, request_id, prompt_id, early_beat, late_beat, 'waiting',
        ))

    if early_beat >= late_beat:
        return _reject(flex_ledger, record, 'invalid_candidates')
    copy = archive.get(prompt_id)
    if copy is None or copy.programme != programme:
        return _reject(flex_ledger, record, 'invalid_frozen_copy')
    shift = peer.lineup(programme)
    if shift is None:
        return flex_ledger.save(replace(record, reason='playout_unavailable')).public()
    if shift['state'] == 'not_found':
        return _reject(flex_ledger, record, 'unknown_programme')
    timeline = compile_timeline(shift['lineup'])
    if not (timeline.contains(early_beat) and timeline.contains(late_beat)):
        return _reject(flex_ledger, record, 'outside_lineup')
    current = shift['current']
    if current is not None and early_beat <= current:
        return _reject(flex_ledger, record, 'expired')

    for sibling in flex_ledger.list_for_programme(programme):
        if sibling.request_id != request_id and is_live(sibling):
            return _reject(flex_ledger, record, 'flex_exists')

    ordinary_records = ledger.list_for_programme(programme)
    playable = playable_candidates(record, ordinary_records, current)
    if not playable:
        confirmed, unresolved = [], []
        for candidate in (early_beat, late_beat):
            if current is not None and candidate <= current:
                continue
            hits, held = candidate_blockers(ordinary_records, candidate)
            confirmed.extend(hits)
            unresolved.extend(held)
        if unresolved:
            return flex_ledger.save(replace(record, reason='window_pending')).public()
        return _reject(flex_ledger, record, 'window_conflict',
                       tuple(sorted(set(confirmed))))

    sending = flex_ledger.save(replace(record, state='sending', reason='delivery_pending'))
    return _submit(flex_ledger, peer, sending, copy)


def flex_status(flex_ledger, peer, programme, request_id):
    record = flex_ledger.get(programme, request_id)
    if record is None:
        return {'state': 'not_found'}
    if record.state in TERMINAL_STATES or record.state == 'waiting':
        return record.public()
    return reflect_outcome(
        flex_ledger, record, peer.flex_lookup(programme, request_id)).public()


def refresh_live(flex_ledger, peer, programme):
    for record in flex_ledger.list_for_programme(programme):
        if record.state in {'sending', 'accepted'}:
            reflect_outcome(flex_ledger, record, peer.flex_lookup(programme, record.request_id))


def flex_conflicts_for_ordinary(flex_ledger, programme, ordinary_records, request_id,
                                beat, current):
    """Return (locked_starts, stranded) for an ordinary start proposed at ``beat``.

    ``locked_starts`` are already fixed flex starts sharing the five-beat
    window. ``stranded`` are the flex candidates a live unlocked order would
    lose as its last playable option, which the rule forbids.
    """
    locked, stranded = [], []
    for record in flex_ledger.list_for_programme(programme):
        if record.request_id == request_id:
            continue
        start = locked_start(record)
        if start is not None:
            if abs(start - beat) < MIN_START_GAP:
                locked.append(start)
            continue
        if not is_live(record):
            continue
        playable = playable_candidates(record, ordinary_records, current)
        if not playable:
            continue
        survivors = [candidate for candidate in playable
                     if abs(candidate - beat) >= MIN_START_GAP]
        if not survivors:
            stranded.extend(candidate for candidate in playable
                            if abs(candidate - beat) < MIN_START_GAP)
    return locked, stranded


def _reject(flex_ledger, record, reason, conflicts=()):
    public = flex_ledger.save(replace(
        record, state='rejected', reason=reason, selected_beat=None, receipt=None,
    )).public()
    if conflicts:
        public['conflicts'] = list(conflicts)
    return public


def _replay(flex_ledger, peer, record, copy):
    refreshed = reflect_outcome(
        flex_ledger, record, peer.flex_lookup(record.programme, record.request_id))
    if refreshed.state != 'sending':
        return refreshed.public()
    return _submit(flex_ledger, peer, record, copy)


def _submit(flex_ledger, peer, record, copy):
    command = {
        **record.binding(), 'copy_id': copy.copy_id, 'revision': copy.revision,
        'reviewer': copy.reviewer, 'text': copy.text,
    }
    return reflect_outcome(
        flex_ledger, record, peer.flex_receive(command), from_receive=True).public()


def _receipt_matches(receipt, command, selected):
    if not isinstance(receipt, dict):
        return False
    keys = ('programme', 'request_id', 'prompt_id', 'copy_id', 'revision', 'reviewer', 'text')
    if any(receipt.get(key) != command.get(key) for key in keys):
        return False
    if selected is None or receipt.get('beat') != selected:
        return False
    return (type(receipt.get('sequence')) is int and receipt['sequence'] >= 1
            and isinstance(receipt.get('receipt_id'), str) and bool(receipt['receipt_id']))


def reflect_outcome(flex_ledger, record, outcome, *, from_receive=False):
    if outcome is None or record.state in TERMINAL_STATES:
        return record
    command = outcome.get('command')
    if not isinstance(command, dict) or any(
        command.get(key) != value for key, value in record.binding().items()
    ):
        return record
    state = outcome['state']
    selected = outcome.get('selected_beat')
    if state == 'aired':
        receipt = outcome.get('receipt')
        if selected is None and isinstance(receipt, dict):
            selected = receipt.get('beat')
        if not _receipt_matches(receipt, command, selected):
            return record
        return flex_ledger.save(replace(
            record, state='aired', reason=None, selected_beat=selected, receipt=receipt,
        ))
    if state == 'accepted':
        if selected is not None and selected not in {record.early_beat, record.late_beat}:
            return record
        if selected is not None and record.selected_beat is not None \
                and selected != record.selected_beat:
            return record
        chosen = selected if selected is not None else record.selected_beat
        return flex_ledger.save(replace(
            record, state='accepted', reason=None, selected_beat=chosen,
        ))
    if from_receive and state == 'rejected' and outcome.get('reason') in {
            'expired', 'outside_lineup', 'flex_exists', 'invalid_candidates'}:
        return flex_ledger.save(replace(
            record, state='rejected', reason=outcome['reason'],
            selected_beat=None, receipt=None,
        ))
    return record

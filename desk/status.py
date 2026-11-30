import json
from dataclasses import dataclass, replace


TERMINAL_STATES = frozenset({'aired', 'withdrawn', 'rejected'})
PENDING_STATES = frozenset({'waiting', 'sending', 'withdrawing'})


@dataclass(frozen=True)
class RequestRecord:
    programme: str
    request_id: str
    prompt_id: str
    beat: int
    state: str
    reason: str | None = None
    conflicts: tuple[int, ...] = ()
    receipt: dict | None = None

    def public(self):
        state = 'pending' if self.state in PENDING_STATES else self.state
        result = {**self.binding(), 'state': state}
        if self.reason is not None:
            result['reason'] = self.reason
        if self.conflicts:
            result['conflicts'] = list(self.conflicts)
        if self.receipt is not None:
            result['receipt'] = self.receipt
        return result

    def binding(self):
        return {
            'programme': self.programme, 'request_id': self.request_id,
            'prompt_id': self.prompt_id, 'beat': self.beat,
        }


class RequestLedger:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS requests (
                programme TEXT NOT NULL, request_id TEXT NOT NULL, prompt_id TEXT NOT NULL,
                beat INTEGER NOT NULL, state TEXT NOT NULL, reason TEXT,
                conflicts TEXT NOT NULL, receipt TEXT,
                PRIMARY KEY (programme, request_id)
            )
        ''')

    def get(self, programme, request_id):
        row = self.connection.execute(
            'SELECT * FROM requests WHERE programme = ? AND request_id = ?',
            (programme, request_id),
        ).fetchone()
        return None if row is None else self._read(row)

    def save(self, record):
        receipt = None if record.receipt is None else json.dumps(record.receipt)
        with self.connection:
            written = self.connection.execute('''
                INSERT INTO requests VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (programme, request_id) DO UPDATE SET
                    state = excluded.state, reason = excluded.reason,
                    conflicts = excluded.conflicts, receipt = excluded.receipt
                WHERE requests.prompt_id = excluded.prompt_id AND requests.beat = excluded.beat
            ''', (
                record.programme, record.request_id, record.prompt_id, record.beat,
                record.state, record.reason, json.dumps(record.conflicts), receipt,
            ))
            if written.rowcount != 1:
                raise RuntimeError('a request binding cannot change')
        return record

    def list_for_programme(self, programme):
        rows = self.connection.execute(
            'SELECT * FROM requests WHERE programme = ? ORDER BY beat, request_id', (programme,)
        )
        return [self._read(row) for row in rows]

    @staticmethod
    def _read(row):
        values = dict(row)
        values['conflicts'] = tuple(json.loads(values['conflicts']))
        if values['receipt'] is not None:
            values['receipt'] = json.loads(values['receipt'])
        return RequestRecord(**values)


def reflect_outcome(ledger, record, outcome, *, from_receive=False):
    if outcome is None or record.state in TERMINAL_STATES:
        return record.public()
    command = outcome.get('command')
    if not isinstance(command, dict) or any(
        command.get(key) != value for key, value in record.binding().items()
    ):
        return record.public()
    state = outcome['state']
    if state == 'aired':
        receipt = outcome.get('receipt')
        if not isinstance(receipt, dict) or any(
            receipt.get(key) != value for key, value in command.items()
        ):
            return record.public()
        if type(receipt.get('sequence')) is not int or receipt['sequence'] < 1 or not receipt.get('receipt_id'):
            return record.public()
        return ledger.save(replace(record, state=state, receipt=receipt, reason=None)).public()
    if state == 'withdrawn' or (state == 'accepted' and record.state == 'sending'):
        return ledger.save(replace(record, state=state, reason=None)).public()
    if from_receive and state == 'rejected' and outcome.get('reason') in {'expired', 'outside_lineup'}:
        return ledger.save(replace(record, state=state, reason=outcome['reason'])).public()
    return record.public()


def request_status(ledger, lookup, programme, request_id):
    record = ledger.get(programme, request_id)
    if record is None:
        return {'state': 'not_found'}
    if record.state in TERMINAL_STATES or record.state == 'waiting':
        return record.public()
    return reflect_outcome(ledger, record, lookup(programme, request_id))

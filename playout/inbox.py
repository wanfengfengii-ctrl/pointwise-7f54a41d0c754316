from dataclasses import asdict, dataclass

from playout.receipts import ReceiptLedger


@dataclass(frozen=True)
class PlayCommand:
    programme: str
    request_id: str
    prompt_id: str
    beat: int
    copy_id: str
    revision: int
    reviewer: str
    text: str


@dataclass(frozen=True)
class InboxEntry:
    command: PlayCommand
    state: str


class CommandInbox:
    def __init__(self, connection):
        self.connection = connection
        self.receipts = ReceiptLedger(connection)

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS commands (
                programme TEXT NOT NULL REFERENCES lineups (programme),
                request_id TEXT NOT NULL, prompt_id TEXT NOT NULL, beat INTEGER NOT NULL,
                copy_id TEXT NOT NULL, revision INTEGER NOT NULL, reviewer TEXT NOT NULL,
                text TEXT NOT NULL, state TEXT NOT NULL CHECK (state IN ('accepted', 'aired', 'withdrawn')),
                PRIMARY KEY (programme, request_id)
            )
        ''')
        self.connection.execute(
            'CREATE INDEX IF NOT EXISTS commands_due ON commands (programme, beat, state)'
        )

    def receive(self, command, lineup, current):
        existing = self.get(command.programme, command.request_id)
        if existing is not None:
            if existing.command != command:
                return {'state': 'rejected', 'reason': 'identity_mismatch'}
            return self.outcome(existing)
        if lineup is None:
            return {'state': 'not_found'}
        if not lineup.timeline.contains(command.beat):
            return {'state': 'rejected', 'reason': 'outside_lineup', 'command': asdict(command)}
        if lineup.state == 'finished' or (current is not None and command.beat <= current):
            return {'state': 'rejected', 'reason': 'expired', 'command': asdict(command)}
        self.connection.execute('''
            INSERT INTO commands VALUES (
                :programme, :request_id, :prompt_id, :beat, :copy_id,
                :revision, :reviewer, :text, 'accepted'
            )
        ''', asdict(command))
        return self.outcome(InboxEntry(command, 'accepted'))

    def get(self, programme, request_id):
        row = self.connection.execute(
            'SELECT * FROM commands WHERE programme = ? AND request_id = ?',
            (programme, request_id),
        ).fetchone()
        return None if row is None else self._read(row)

    def due_at(self, programme, beat):
        rows = self.connection.execute(
            "SELECT * FROM commands WHERE programme = ? AND beat = ? AND state = 'accepted' "
            'ORDER BY request_id', (programme, beat),
        )
        return [self._read(row).command for row in rows]

    def withdraw_known(self, programme, request_id):
        entry = self.get(programme, request_id)
        if entry is None or entry.state != 'accepted':
            return self.outcome(entry)
        self.connection.execute(
            "UPDATE commands SET state = 'withdrawn' WHERE programme = ? AND request_id = ?",
            (programme, request_id),
        )
        return self.outcome(InboxEntry(entry.command, 'withdrawn'))

    def mark_aired(self, programme, request_id):
        updated = self.connection.execute(
            "UPDATE commands SET state = 'aired' WHERE programme = ? AND request_id = ? AND state = 'accepted'",
            (programme, request_id),
        )
        if updated.rowcount != 1:
            raise RuntimeError('airing requires an executable command')

    def outcome(self, entry):
        if entry is None:
            return {'state': 'missing'}
        result = {'state': entry.state, 'command': asdict(entry.command)}
        if entry.state == 'aired':
            receipt = self.receipts.find(entry.command.programme, entry.command.request_id)
            if receipt is None:
                raise RuntimeError('an aired command requires its original receipt')
            result['receipt'] = asdict(receipt)
        return result

    @staticmethod
    def _read(row):
        data = dict(row)
        state = data.pop('state')
        return InboxEntry(PlayCommand(**data), state)

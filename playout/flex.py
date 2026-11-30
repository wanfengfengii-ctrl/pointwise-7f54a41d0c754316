from dataclasses import asdict, dataclass

from playout.receipts import ReceiptLedger
from station_policy import yield_policy


MIN_START_GAP = 5


@dataclass(frozen=True)
class FlexCommand:
    programme: str
    request_id: str
    prompt_id: str
    early_beat: int
    late_beat: int
    copy_id: str
    revision: int
    reviewer: str
    text: str


@dataclass(frozen=True)
class FlexEntry:
    command: FlexCommand
    state: str
    selected_beat: int | None = None


class FlexInbox:
    def __init__(self, connection):
        self.connection = connection
        self.receipts = ReceiptLedger(connection)

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS flex_commands (
                programme TEXT NOT NULL REFERENCES lineups (programme),
                request_id TEXT NOT NULL, prompt_id TEXT NOT NULL,
                early_beat INTEGER NOT NULL, late_beat INTEGER NOT NULL,
                copy_id TEXT NOT NULL, revision INTEGER NOT NULL, reviewer TEXT NOT NULL,
                text TEXT NOT NULL, state TEXT NOT NULL
                    CHECK (state IN ('accepted', 'aired', 'withdrawn')),
                selected_beat INTEGER, PRIMARY KEY (programme, request_id)
            )
        ''')

    def get(self, programme, request_id):
        row = self.connection.execute(
            'SELECT * FROM flex_commands WHERE programme = ? AND request_id = ?',
            (programme, request_id),
        ).fetchone()
        return None if row is None else self._read(row)

    def live_for_programme(self, programme):
        rows = self.connection.execute(
            "SELECT * FROM flex_commands WHERE programme = ? AND state = 'accepted' "
            'ORDER BY early_beat, request_id', (programme,),
        )
        return [self._read(row) for row in rows]

    def committed_for_programme(self, programme):
        rows = self.connection.execute(
            "SELECT * FROM flex_commands WHERE programme = ? AND state IN ('accepted', 'aired') "
            'ORDER BY early_beat, request_id', (programme,),
        )
        return [self._read(row) for row in rows]

    def receive(self, command, lineup, current):
        existing = self.get(command.programme, command.request_id)
        if existing is not None:
            if existing.command != command:
                return {'state': 'rejected', 'reason': 'identity_mismatch'}
            return self.outcome(existing)
        if lineup is None:
            return {'state': 'not_found'}
        if command.early_beat >= command.late_beat:
            return {'state': 'rejected', 'reason': 'invalid_candidates', 'command': asdict(command)}
        if not (lineup.timeline.contains(command.early_beat)
                and lineup.timeline.contains(command.late_beat)):
            return {'state': 'rejected', 'reason': 'outside_lineup', 'command': asdict(command)}
        if lineup.state == 'finished' or (
                current is not None and command.early_beat <= current):
            return {'state': 'rejected', 'reason': 'expired', 'command': asdict(command)}
        if self.committed_for_programme(command.programme):
            return {'state': 'rejected', 'reason': 'flex_exists', 'command': asdict(command)}
        self.connection.execute('''
            INSERT INTO flex_commands VALUES (
                :programme, :request_id, :prompt_id, :early_beat, :late_beat,
                :copy_id, :revision, :reviewer, :text, 'accepted', NULL
            )
        ''', asdict(command))
        return self.outcome(FlexEntry(command, 'accepted'))

    def select_for_tick(self, programme, beat, preference):
        """Settle a flex order when the early beat advances; otherwise return None."""
        for entry in self.live_for_programme(programme):
            command = entry.command
            if command.early_beat == beat:
                return self._select(entry, preference)
            if entry.selected_beat == beat:
                return entry
        return None

    def _select(self, entry, preference):
        command = entry.command
        ordered = [command.early_beat, command.late_beat]
        if preference == 'late':
            ordered.reverse()
        playable = [candidate for candidate in ordered
                    if not self._blocked(command.programme, candidate)]
        if not playable:
            return None
        chosen = playable[0]
        self.connection.execute(
            'UPDATE flex_commands SET selected_beat = ? '
            'WHERE programme = ? AND request_id = ? AND selected_beat IS NULL',
            (chosen, command.programme, command.request_id),
        )
        return FlexEntry(command, 'accepted', chosen)

    def _blocked(self, programme, candidate):
        rows = self.connection.execute(
            "SELECT beat, state FROM commands WHERE programme = ?", (programme,),
        ).fetchall()
        policy = yield_policy()
        for row in rows:
            if abs(row['beat'] - candidate) >= MIN_START_GAP:
                continue
            if row['state'] in {'accepted', 'aired'}:
                return True
            if row['state'] == 'withdrawn' and policy == 'permanent':
                return True
        return False

    def mark_aired(self, programme, request_id, beat):
        updated = self.connection.execute(
            "UPDATE flex_commands SET state = 'aired', selected_beat = ? "
            "WHERE programme = ? AND request_id = ? AND state = 'accepted'",
            (beat, programme, request_id),
        )
        if updated.rowcount != 1:
            raise RuntimeError('airing requires an executable flex command')

    def outcome(self, entry):
        if entry is None:
            return {'state': 'missing'}
        result = {'state': entry.state, 'command': asdict(entry.command)}
        if entry.selected_beat is not None:
            result['selected_beat'] = entry.selected_beat
        if entry.state == 'aired':
            receipt = self.receipts.find(entry.command.programme, entry.command.request_id)
            if receipt is None:
                raise RuntimeError('an aired flex command requires its original receipt')
            result['receipt'] = asdict(receipt)
            result['selected_beat'] = receipt.beat
        return result

    @staticmethod
    def _read(row):
        data = dict(row)
        state = data.pop('state')
        selected = data.pop('selected_beat')
        return FlexEntry(FlexCommand(**data), state, selected)

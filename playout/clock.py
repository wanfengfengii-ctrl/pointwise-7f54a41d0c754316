from dataclasses import asdict, dataclass

from playout.execution import execute_due, execute_flex
from playout.flex import FlexInbox
from playout.receipts import AirReceipt
from programme.shift import finish_shift


@dataclass(frozen=True)
class TickResult:
    programme: str
    beat: int
    main: str | None
    segment: str | None
    aired: tuple[AirReceipt, ...]
    finished: bool

    def public(self):
        return {'state': 'advanced', **asdict(self)}


def initialize_clock(connection):
    connection.execute('''
        CREATE TABLE IF NOT EXISTS clocks (
            programme TEXT PRIMARY KEY REFERENCES lineups (programme), beat INTEGER NOT NULL
        )
    ''')


def read_clock(connection, programme):
    row = connection.execute('SELECT beat FROM clocks WHERE programme = ?', (programme,)).fetchone()
    return None if row is None else row['beat']


def tick(connection, lineups, inbox, receipts, programme, beat, preference=None):
    lineup = lineups.get(programme)
    if lineup is None:
        return {'state': 'not_found'}
    current = read_clock(connection, programme)
    if lineup.state == 'finished':
        return {'state': 'rejected', 'reason': 'shift_finished', 'current': current}
    next_beat = lineup.timeline.next_beat(current)
    if not lineup.timeline.contains(beat) or beat != next_beat:
        return {'state': 'rejected', 'reason': 'not_next_beat', 'current': current, 'next': next_beat}
    aired = list(execute_due(inbox, receipts, programme, beat))
    flex_inbox = FlexInbox(connection)
    flex_receipt = execute_flex(flex_inbox, receipts, programme, beat, preference or 'early')
    if flex_receipt is not None:
        aired.append(flex_receipt)
    connection.execute(
        'INSERT INTO clocks VALUES (?, ?) ON CONFLICT (programme) DO UPDATE SET beat = excluded.beat',
        (programme, beat),
    )
    finished = beat == lineup.timeline.last
    if finished:
        finish_shift(lineups, lineup, beat, receipts.last_sequence(programme))
    return TickResult(
        programme, beat, lineup.timeline.entry_at(beat), lineup.timeline.segment_at(beat),
        tuple(aired), finished,
    ).public()

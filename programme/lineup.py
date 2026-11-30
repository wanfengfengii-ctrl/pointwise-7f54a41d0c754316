import json
from dataclasses import dataclass

from programme.timeline import ProgrammeTimeline, compile_timeline


@dataclass(frozen=True)
class Lineup:
    programme: str
    timeline: ProgrammeTimeline
    state: str
    final_sequence: int | None

    def describe(self):
        return {
            'programme': self.programme,
            'lineup': self.timeline.source(),
            'state': self.state,
            'final_sequence': self.final_sequence,
        }


class LineupStore:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS lineups (
                programme TEXT PRIMARY KEY, source TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('open', 'finished')),
                final_sequence INTEGER,
                CHECK ((state = 'open' AND final_sequence IS NULL) OR
                       (state = 'finished' AND final_sequence IS NOT NULL AND final_sequence >= 0))
            )
        ''')

    def insert_opened(self, programme, timeline):
        self.connection.execute(
            "INSERT INTO lineups VALUES (?, ?, 'open', NULL)",
            (programme, json.dumps(timeline.source(), ensure_ascii=True)),
        )

    def get(self, programme):
        row = self.connection.execute(
            'SELECT * FROM lineups WHERE programme = ?', (programme,)
        ).fetchone()
        if row is None:
            return None
        timeline = compile_timeline(json.loads(row['source']))
        return Lineup(programme, timeline, row['state'], row['final_sequence'])

    def record_finished(self, programme, final_sequence):
        updated = self.connection.execute(
            "UPDATE lineups SET state = 'finished', final_sequence = ? "
            "WHERE programme = ? AND state = 'open'",
            (final_sequence, programme),
        )
        if updated.rowcount != 1:
            raise RuntimeError('the shift was not open at its final beat')

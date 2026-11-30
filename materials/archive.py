from dataclasses import dataclass


@dataclass(frozen=True)
class FrozenCopy:
    prompt_id: str
    programme: str
    copy_id: str
    revision: int
    reviewer: str
    text: str


class FrozenCopyStore:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS frozen_copies (
                prompt_id TEXT PRIMARY KEY, programme TEXT NOT NULL, copy_id TEXT NOT NULL,
                revision INTEGER NOT NULL, reviewer TEXT NOT NULL, text TEXT NOT NULL,
                FOREIGN KEY (copy_id, revision) REFERENCES reviews (copy_id, revision)
            )
        ''')

    def insert(self, copy):
        self.connection.execute(
            'INSERT OR IGNORE INTO frozen_copies VALUES (?, ?, ?, ?, ?, ?)',
            (copy.prompt_id, copy.programme, copy.copy_id, copy.revision, copy.reviewer, copy.text),
        )
        return self.get(copy.prompt_id)

    def get(self, prompt_id):
        row = self.connection.execute(
            'SELECT * FROM frozen_copies WHERE prompt_id = ?', (prompt_id,)
        ).fetchone()
        return None if row is None else FrozenCopy(**dict(row))

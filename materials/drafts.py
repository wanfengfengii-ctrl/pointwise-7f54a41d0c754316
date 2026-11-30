from dataclasses import dataclass


@dataclass(frozen=True)
class CopyRevision:
    copy_id: str
    revision: int
    text: str


def initialize_drafts(connection):
    connection.execute('''
        CREATE TABLE IF NOT EXISTS drafts (
            copy_id TEXT NOT NULL, revision INTEGER NOT NULL, text TEXT NOT NULL,
            PRIMARY KEY (copy_id, revision)
        )
    ''')


def create_revision(connection, copy_id, text):
    # The caller allocates and inserts under one immediate transaction.
    previous = connection.execute(
        'SELECT COALESCE(MAX(revision), 0) FROM drafts WHERE copy_id = ?', (copy_id,)
    ).fetchone()[0]
    draft = CopyRevision(copy_id, previous + 1, text)
    connection.execute('INSERT INTO drafts VALUES (?, ?, ?)', (copy_id, draft.revision, text))
    return draft


def read_revision(connection, copy_id, revision):
    row = connection.execute(
        'SELECT * FROM drafts WHERE copy_id = ? AND revision = ?', (copy_id, revision)
    ).fetchone()
    return None if row is None else CopyRevision(**dict(row))

from dataclasses import dataclass

from materials.drafts import read_revision


@dataclass(frozen=True)
class ReviewDecision:
    copy_id: str
    revision: int
    reviewer: str
    approved: bool


def initialize_reviews(connection):
    connection.execute('''
        CREATE TABLE IF NOT EXISTS reviews (
            copy_id TEXT NOT NULL, revision INTEGER NOT NULL, reviewer TEXT NOT NULL,
            approved INTEGER NOT NULL CHECK (approved IN (0, 1)),
            PRIMARY KEY (copy_id, revision),
            FOREIGN KEY (copy_id, revision) REFERENCES drafts (copy_id, revision)
        )
    ''')


def read_decision(connection, copy_id, revision):
    row = connection.execute(
        'SELECT reviewer, approved FROM reviews WHERE copy_id = ? AND revision = ?',
        (copy_id, revision),
    ).fetchone()
    if row is None:
        return None
    return ReviewDecision(copy_id, revision, row['reviewer'], bool(row['approved']))


def record_review(connection, copy_id, revision, reviewer, approved):
    if read_revision(connection, copy_id, revision) is None:
        return 'not_found', None
    decision = ReviewDecision(copy_id, revision, reviewer, approved)
    connection.execute(
        'INSERT OR IGNORE INTO reviews VALUES (?, ?, ?, ?)',
        (copy_id, revision, reviewer, approved),
    )
    existing = read_decision(connection, copy_id, revision)
    if decision != existing:
        return 'review_fixed', existing
    return 'reviewed', existing


def require_approved(connection, copy_id, revision):
    decision = read_decision(connection, copy_id, revision)
    if decision is not None and decision.approved:
        return decision
    return None

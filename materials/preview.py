from dataclasses import dataclass

from materials.drafts import read_revision
from materials.review import require_approved


@dataclass(frozen=True)
class CopyPreview:
    copy_id: str
    revision: int
    reviewer: str
    text: str


def make_preview(connection, copy_id, revision):
    draft = read_revision(connection, copy_id, revision)
    if draft is None:
        return 'not_found', None
    decision = require_approved(connection, copy_id, revision)
    if decision is None:
        return 'unapproved_revision', None
    return 'previewed', CopyPreview(copy_id, revision, decision.reviewer, draft.text)

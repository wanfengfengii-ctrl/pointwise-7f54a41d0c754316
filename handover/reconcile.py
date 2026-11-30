from dataclasses import asdict, dataclass

from materials.archive import FrozenCopy
from programme.timeline import compile_timeline


class EvidenceProblem(ValueError):
    pass


@dataclass(frozen=True)
class ReconciledShift:
    programme: str
    lineup: dict
    final_sequence: int
    rows: tuple[tuple[dict, FrozenCopy], ...]


def reconcile_airings(programme, evidence, archive):
    if evidence is None:
        raise EvidenceProblem('playout_unavailable')
    if evidence.get('state') == 'not_found':
        raise EvidenceProblem('unknown_programme')
    if evidence.get('programme') != programme:
        raise EvidenceProblem('incomplete_evidence')
    if evidence.get('state') == 'open':
        raise EvidenceProblem('not_finished')
    if evidence.get('state') != 'finished':
        raise EvidenceProblem('incomplete_evidence')
    try:
        timeline = compile_timeline(evidence.get('lineup'))
    except ValueError as error:
        raise EvidenceProblem('incomplete_evidence') from error
    final_sequence = evidence.get('final_sequence')
    receipts = evidence.get('receipts')
    if (evidence.get('current') != timeline.last or type(final_sequence) is not int
            or final_sequence < 0 or not isinstance(receipts, list) or len(receipts) != final_sequence):
        raise EvidenceProblem('incomplete_evidence')

    by_sequence = {}
    request_ids = set()
    receipt_ids = set()
    for receipt in receipts:
        if not isinstance(receipt, dict) or receipt.get('programme') != programme:
            raise EvidenceProblem('incomplete_evidence')
        sequence, beat = receipt.get('sequence'), receipt.get('beat')
        request_id, receipt_id = receipt.get('request_id'), receipt.get('receipt_id')
        prompt_id = receipt.get('prompt_id')
        if (type(sequence) is not int or not 1 <= sequence <= final_sequence or sequence in by_sequence
                or not timeline.contains(beat) or not all(isinstance(item, str) and item
                for item in (request_id, receipt_id, prompt_id))
                or request_id in request_ids or receipt_id in receipt_ids):
            raise EvidenceProblem('incomplete_evidence')
        copy = archive.get(prompt_id)
        if copy is None or any(receipt.get(key) != value for key, value in asdict(copy).items()):
            raise EvidenceProblem('incomplete_evidence')
        by_sequence[sequence] = (receipt, copy)
        request_ids.add(request_id)
        receipt_ids.add(receipt_id)

    ordered = tuple(by_sequence[sequence] for sequence in range(1, final_sequence + 1))
    for (left, _), (right, _) in zip(ordered, ordered[1:]):
        if right['beat'] - left['beat'] < 5:
            raise EvidenceProblem('incomplete_evidence')
    return ReconciledShift(programme, timeline.source(), final_sequence, ordered)

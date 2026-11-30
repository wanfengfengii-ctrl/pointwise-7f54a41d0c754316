from handover.reconcile import EvidenceProblem, reconcile_airings
from handover.report import build_report


def seal(history, archive, fetch_evidence, programme, report_id):
    existing = history.find(report_id)
    if existing is None:
        try:
            shift = reconcile_airings(programme, fetch_evidence(programme), archive)
        except EvidenceProblem as error:
            return {'state': 'pending', 'reason': str(error)}
        report = build_report(report_id, shift)
        with history.connection:
            existing = history.insert(report)
    if existing['programme'] != programme:
        return {'state': 'rejected', 'reason': 'report_id_conflict'}
    return {'state': 'sealed', 'report': existing}

from dataclasses import dataclass

from materials.archive import FrozenCopy


@dataclass(frozen=True)
class ReportRow:
    beat: int
    sequence: int
    request_id: str
    receipt: dict
    copy: FrozenCopy


@dataclass(frozen=True)
class FrozenReport:
    report_id: str
    programme: str
    lineup: dict
    final_sequence: int
    airings: tuple[ReportRow, ...]


def build_report(report_id, shift):
    rows = tuple(
        ReportRow(receipt['beat'], receipt['sequence'], receipt['request_id'], receipt, copy)
        for receipt, copy in shift.rows
    )
    return FrozenReport(report_id, shift.programme, shift.lineup, shift.final_sequence, rows)

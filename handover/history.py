import json
from dataclasses import asdict


class ReportHistory:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS reports (
                report_id TEXT PRIMARY KEY, programme TEXT NOT NULL, document TEXT NOT NULL
            )
        ''')

    def insert(self, report):
        self.connection.execute(
            'INSERT OR IGNORE INTO reports VALUES (?, ?, ?)',
            (report.report_id, report.programme, json.dumps(asdict(report), ensure_ascii=True)),
        )
        return self.find(report.report_id)

    def find(self, report_id):
        row = self.connection.execute(
            'SELECT document FROM reports WHERE report_id = ?', (report_id,)
        ).fetchone()
        return None if row is None else json.loads(row['document'])


def read_report(history, report_id):
    report = history.find(report_id)
    return {'state': 'not_found'} if report is None else {'state': 'sealed', 'report': report}

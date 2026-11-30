from dataclasses import asdict, dataclass, fields


@dataclass(frozen=True)
class AirReceipt:
    programme: str
    request_id: str
    prompt_id: str
    beat: int
    sequence: int
    receipt_id: str
    copy_id: str
    revision: int
    reviewer: str
    text: str


class ReceiptLedger:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS air_receipts (
                programme TEXT NOT NULL REFERENCES lineups (programme),
                request_id TEXT NOT NULL, prompt_id TEXT NOT NULL, beat INTEGER NOT NULL,
                sequence INTEGER NOT NULL, receipt_id TEXT NOT NULL UNIQUE,
                copy_id TEXT NOT NULL, revision INTEGER NOT NULL, reviewer TEXT NOT NULL,
                text TEXT NOT NULL, PRIMARY KEY (programme, request_id),
                UNIQUE (programme, sequence)
            )
        ''')

    def record_first(self, command, beat=None):
        existing = self.find(command.programme, command.request_id)
        if existing is not None:
            return existing
        sequence = self.last_sequence(command.programme) + 1
        available = {field.name for field in fields(command)}
        values = {field.name: getattr(command, field.name)
                  for field in fields(AirReceipt)
                  if field.name in available
                  and field.name not in {'beat', 'sequence', 'receipt_id'}}
        receipt = AirReceipt(
            **values, beat=command.beat if beat is None else beat, sequence=sequence,
            receipt_id=f'{command.programme}/air/{sequence}',
        )
        self.connection.execute('''
            INSERT INTO air_receipts VALUES (
                :programme, :request_id, :prompt_id, :beat, :sequence,
                :receipt_id, :copy_id, :revision, :reviewer, :text
            )
        ''', asdict(receipt))
        return receipt

    def find(self, programme, request_id):
        row = self.connection.execute(
            'SELECT * FROM air_receipts WHERE programme = ? AND request_id = ?',
            (programme, request_id),
        ).fetchone()
        return None if row is None else AirReceipt(**dict(row))

    def list_aired(self, programme):
        rows = self.connection.execute(
            'SELECT * FROM air_receipts WHERE programme = ? ORDER BY sequence', (programme,)
        )
        return [AirReceipt(**dict(row)) for row in rows]

    def last_sequence(self, programme):
        return self.connection.execute(
            'SELECT COALESCE(MAX(sequence), 0) FROM air_receipts WHERE programme = ?', (programme,)
        ).fetchone()[0]

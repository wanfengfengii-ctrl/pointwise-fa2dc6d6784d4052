import json
import sqlite3
from dataclasses import asdict

from bindery.slips.instructions import SlipObservation, SlipSnapshot


class SlipHistory:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def initialize(self):
        self.connection.executescript('''
            CREATE TABLE IF NOT EXISTS slips (
                id INTEGER PRIMARY KEY,
                round_id INTEGER NOT NULL UNIQUE REFERENCES inspection_rounds(id),
                snapshot TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS slip_claims (
                id INTEGER PRIMARY KEY,
                slip_id INTEGER NOT NULL REFERENCES slips(id)
            );
            CREATE INDEX IF NOT EXISTS slip_claims_by_slip ON slip_claims(slip_id, id);
        ''')

    def issue_or_retrieve(self, snapshot: SlipSnapshot) -> SlipSnapshot:
        data = asdict(snapshot)
        del data['number']
        self.connection.execute('BEGIN IMMEDIATE')
        try:
            self.connection.execute('''
                INSERT INTO slips (round_id, snapshot) VALUES (?, ?)
                ON CONFLICT (round_id) DO NOTHING
            ''', (snapshot.round_id, json.dumps(data, ensure_ascii=False)))
            number, payload = self.connection.execute('''
                SELECT id, snapshot FROM slips WHERE round_id = ?
            ''', (snapshot.round_id,)).fetchone()
            result = self._decode(number, payload)
            self.connection.execute('INSERT INTO slip_claims (slip_id) VALUES (?)', (number,))
            self.connection.commit()
        except BaseException:
            self.connection.rollback()
            raise
        return result

    def get(self, number: int) -> SlipSnapshot | None:
        row = self.connection.execute('SELECT id, snapshot FROM slips WHERE id = ?', (number,)).fetchone()
        return None if row is None else self._decode(*row)

    def claims(self, number: int) -> tuple[int, ...]:
        rows = self.connection.execute('SELECT id FROM slip_claims WHERE slip_id = ? ORDER BY id',
                                       (number,))
        return tuple(row[0] for row in rows)

    @staticmethod
    def _decode(number: int, payload: str) -> SlipSnapshot:
        fields = json.loads(payload)
        fields['observations'] = tuple(SlipObservation(**o) for o in fields['observations'])
        return SlipSnapshot(number=number, **fields)

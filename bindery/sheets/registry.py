import json
import sqlite3
from dataclasses import asdict, dataclass

from bindery.sheets.specification import FoldLine, SheetSpecification


@dataclass(frozen=True)
class SampleRecord:
    id: int
    imprint: str
    batch: str
    name: str
    specification: SheetSpecification
    demo_key: str | None


class SampleRegistry:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS samples (
                id INTEGER PRIMARY KEY,
                imprint TEXT NOT NULL,
                batch TEXT NOT NULL,
                name TEXT NOT NULL,
                specification TEXT NOT NULL,
                demo_key TEXT UNIQUE
            )
        ''')

    def add(self, imprint: str, batch: str, name: str, specification: SheetSpecification,
            *, demo_key: str | None = None) -> SampleRecord:
        cursor = self.connection.execute('''
            INSERT INTO samples (imprint, batch, name, specification, demo_key)
            VALUES (?, ?, ?, ?, ?)
        ''', (imprint, batch, name, json.dumps(asdict(specification)), demo_key))
        return SampleRecord(cursor.lastrowid, imprint, batch, name, specification, demo_key)

    def get(self, sample_id: int) -> SampleRecord:
        row = self.connection.execute('SELECT * FROM samples WHERE id = ?', (sample_id,)).fetchone()
        if row is None:
            raise KeyError(f'未找到样帖 {sample_id}')
        return self._record(row)

    def find_demo(self, key: str) -> SampleRecord | None:
        row = self.connection.execute('SELECT * FROM samples WHERE demo_key = ?', (key,)).fetchone()
        return None if row is None else self._record(row)

    @staticmethod
    def _record(row) -> SampleRecord:
        sample_id, imprint, batch, name, raw_specification, key = row
        specification = json.loads(raw_specification)
        folds = tuple(FoldLine(**entry) for entry in specification['folds'])
        shape = SheetSpecification(specification['width'], specification['height'], folds)
        return SampleRecord(sample_id, imprint, batch, name, shape, key)

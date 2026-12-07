import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class IssuedAction:
    id: int
    round_id: int
    step: int
    position: str

    @property
    def kind(self) -> str:
        return 'window' if self.step == 1 else 'side'


@dataclass(frozen=True)
class AcceptedObservation:
    id: int
    action_id: int
    step: int
    position: str
    code: int


@dataclass(frozen=True)
class RoundRecord:
    id: int
    sample_id: int
    edition_id: int
    state: str
    direction: str | None
    reason: str | None
    current_action: IssuedAction | None
    observations: tuple[AcceptedObservation, ...]
    kind: str = 'ordinary'


class InspectionStore:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def initialize(self):
        self.connection.executescript('''
            CREATE TABLE IF NOT EXISTS inspection_rounds (
                id INTEGER PRIMARY KEY,
                sample_id INTEGER NOT NULL REFERENCES samples(id),
                edition_id INTEGER NOT NULL REFERENCES proof_editions(id),
                state TEXT NOT NULL CHECK (state IN ('window', 'side', 'decided', 'replace')),
                direction TEXT,
                reason TEXT,
                kind TEXT NOT NULL DEFAULT 'ordinary' CHECK (kind IN ('ordinary', 'clamp')),
                UNIQUE (sample_id, edition_id),
                CHECK ((state = 'decided') = (direction IS NOT NULL)),
                CHECK ((state = 'replace') = (reason IS NOT NULL))
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_active_round_per_sample
                ON inspection_rounds(sample_id) WHERE state IN ('window', 'side');
            CREATE TABLE IF NOT EXISTS issued_actions (
                id INTEGER PRIMARY KEY,
                round_id INTEGER NOT NULL REFERENCES inspection_rounds(id),
                step INTEGER NOT NULL CHECK (step IN (1, 2)),
                position TEXT NOT NULL,
                UNIQUE (round_id, step)
            );
            CREATE TABLE IF NOT EXISTS accepted_observations (
                id INTEGER PRIMARY KEY,
                action_id INTEGER NOT NULL UNIQUE REFERENCES issued_actions(id),
                code TEXT NOT NULL
            );
        ''')
        columns = {row[1] for row in self.connection.execute('PRAGMA table_info(inspection_rounds)')}
        if 'kind' not in columns:
            self.connection.execute(
                "ALTER TABLE inspection_rounds ADD COLUMN kind TEXT NOT NULL DEFAULT 'ordinary'")

    @contextmanager
    def transaction(self, *, write: bool = True):
        self.connection.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield
            self.connection.commit()
        except BaseException:
            self.connection.rollback()
            raise

    def create_round(self, sample_id: int, edition_id: int, position: str | None,
                     reason: str | None, *, kind: str = 'ordinary') -> RoundRecord:
        state = 'window' if position is not None else 'replace'
        cursor = self.connection.execute('''
            INSERT INTO inspection_rounds (sample_id, edition_id, state, reason, kind)
            VALUES (?, ?, ?, ?, ?)
        ''', (sample_id, edition_id, state, reason, kind))
        round_id = cursor.lastrowid
        if position is not None:
            self._issue_action(round_id, 1, position)
        return self.get_round(round_id)

    def _issue_action(self, round_id: int, step: int, position: str):
        self.connection.execute('''
            INSERT INTO issued_actions (round_id, step, position) VALUES (?, ?, ?)
        ''', (round_id, step, position))

    def find_active(self, sample_id: int) -> RoundRecord | None:
        row = self.connection.execute('''
            SELECT id FROM inspection_rounds WHERE sample_id = ? AND state IN ('window', 'side')
        ''', (sample_id,)).fetchone()
        return None if row is None else self.get_round(row[0])

    def find_for_edition(self, sample_id: int, edition_id: int) -> RoundRecord | None:
        row = self.connection.execute('''
            SELECT id FROM inspection_rounds WHERE sample_id = ? AND edition_id = ?
        ''', (sample_id, edition_id)).fetchone()
        return None if row is None else self.get_round(row[0])

    def get_round(self, round_id: int) -> RoundRecord:
        row = self.connection.execute('''
            SELECT r.id, r.sample_id, r.edition_id, r.state, r.direction, r.reason,
                   a.id, a.step, a.position, r.kind
            FROM inspection_rounds r LEFT JOIN issued_actions a
                ON a.round_id = r.id AND a.step = CASE r.state WHEN 'window' THEN 1 WHEN 'side' THEN 2 END
            WHERE r.id = ?
        ''', (round_id,)).fetchone()
        if row is None:
            raise KeyError(f'未找到验样轮 {round_id}')
        action = None if row[6] is None else IssuedAction(row[6], round_id, row[7], row[8])
        records = self.connection.execute('''
            SELECT o.id, a.id, a.step, a.position, o.code
            FROM issued_actions a JOIN accepted_observations o ON o.action_id = a.id
            WHERE a.round_id = ? ORDER BY a.step
        ''', (round_id,))
        observations = tuple(self._observation(record) for record in records)
        return RoundRecord(*row[:6], action, observations, row[9])

    def save_round(self, round_id: int, state: str, *, direction: str | None = None,
                   reason: str | None = None, position: str | None = None) -> RoundRecord:
        self.connection.execute('''
            UPDATE inspection_rounds SET state = ?, direction = ?, reason = ? WHERE id = ?
        ''', (state, direction, reason, round_id))
        if state == 'side':
            if position is None:
                raise ValueError('开侧动作须有观察位')
            self._issue_action(round_id, 2, position)
        return self.get_round(round_id)

    def add_observation(self, action: IssuedAction, code: int) -> AcceptedObservation:
        cursor = self.connection.execute('''
            INSERT INTO accepted_observations (action_id, code) VALUES (?, ?)
        ''', (action.id, str(code)))
        return AcceptedObservation(cursor.lastrowid, action.id, action.step, action.position, code)

    def get_observation(self, observation_id: int) -> AcceptedObservation:
        row = self.connection.execute('''
            SELECT o.id, a.id, a.step, a.position, o.code
            FROM accepted_observations o JOIN issued_actions a ON a.id = o.action_id
            WHERE o.id = ?
        ''', (observation_id,)).fetchone()
        if row is None:
            raise KeyError(f'未找到正式实见 {observation_id}')
        return self._observation(row)

    @staticmethod
    def _observation(row) -> AcceptedObservation:
        return AcceptedObservation(*row[:4], int(row[4]))

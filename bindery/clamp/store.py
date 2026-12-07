"""夹台业务库（clamp.sqlite3）：原采样号、固定出处与换板事件。

该库与台架库（rig.sqlite3）、验样台库（workbench.sqlite3）各自独立落库，
跨台只通过 HTTP 送交，不共享写事务。
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class ClampCapture:
    id: int
    round_id: int
    action_id: int
    position: str
    stage: str  # armed：已布防待实取；fixed：已取回并固定原采样
    delivery: str  # waiting 待送 / checking 待核 / adopted 已采用 / incompatible 不相容 / conflict 归属冲突
    channel_receiver: int | None
    contact_receiver: int | None
    pulse: int | None
    raw_a: int | None
    raw_b: int | None
    used_board: str | None
    channel: str | None
    adopted_code: int | None
    detail: str | None


@dataclass(frozen=True)
class MountEvent:
    id: int
    board: str
    capture_id: int | None


class ClampStore:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def initialize(self):
        self.connection.executescript('''
            CREATE TABLE IF NOT EXISTS clamp_captures (
                id INTEGER PRIMARY KEY,
                round_id INTEGER NOT NULL,
                action_id INTEGER NOT NULL,
                position TEXT NOT NULL CHECK (position IN ('L', 'R')),
                stage TEXT NOT NULL CHECK (stage IN ('armed', 'fixed')),
                delivery TEXT NOT NULL CHECK (delivery IN
                    ('waiting', 'checking', 'adopted', 'incompatible', 'conflict')),
                channel_receiver INTEGER,
                contact_receiver INTEGER,
                pulse INTEGER,
                raw_a INTEGER,
                raw_b INTEGER,
                used_board TEXT CHECK (used_board IN ('P-A', 'P-B')),
                channel TEXT CHECK (channel IN ('A', 'B')),
                adopted_code INTEGER,
                detail TEXT,
                UNIQUE (round_id, action_id)
            );
            CREATE TABLE IF NOT EXISTS clamp_mount_events (
                id INTEGER PRIMARY KEY,
                board TEXT NOT NULL CHECK (board IN ('P-A', 'P-B')),
                capture_id INTEGER REFERENCES clamp_captures(id)
            );
            CREATE INDEX IF NOT EXISTS clamp_mount_events_by_capture
                ON clamp_mount_events(capture_id, id);
        ''')

    @contextmanager
    def transaction(self):
        self.connection.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.connection.commit()
        except BaseException:
            self.connection.rollback()
            raise

    def next_capture_id(self) -> int:
        row = self.connection.execute('SELECT COALESCE(MAX(id), 0) + 1 FROM clamp_captures').fetchone()
        return int(row[0])

    def create_armed(self, capture_id: int, round_id: int, action_id: int, position: str,
                     channel_receiver: int, contact_receiver: int) -> ClampCapture:
        with self.transaction():
            self.connection.execute('''
                INSERT INTO clamp_captures
                    (id, round_id, action_id, position, stage, delivery,
                     channel_receiver, contact_receiver)
                VALUES (?, ?, ?, ?, 'armed', 'waiting', ?, ?)
            ''', (capture_id, round_id, action_id, position,
                  channel_receiver, contact_receiver))
        return self.get_capture(capture_id)

    def get_capture(self, capture_id: int) -> ClampCapture:
        row = self.connection.execute('''
            SELECT id, round_id, action_id, position, stage, delivery,
                   channel_receiver, contact_receiver, pulse, raw_a, raw_b,
                   used_board, channel, adopted_code, detail
            FROM clamp_captures WHERE id = ?
        ''', (capture_id,)).fetchone()
        if row is None:
            raise KeyError(f'未找到原采样 {capture_id}')
        return ClampCapture(*row)

    def find_by_action(self, round_id: int, action_id: int) -> ClampCapture | None:
        row = self.connection.execute('''
            SELECT id FROM clamp_captures WHERE round_id = ? AND action_id = ?
        ''', (round_id, action_id)).fetchone()
        return None if row is None else self.get_capture(row[0])

    def list_captures(self) -> tuple[ClampCapture, ...]:
        rows = self.connection.execute('SELECT id FROM clamp_captures ORDER BY id').fetchall()
        return tuple(self.get_capture(row[0]) for row in rows)

    def freeze(self, capture_id: int, *, pulse: int, raw_a: int, raw_b: int,
               used_board: str, channel: str, adopted_code: int) -> ClampCapture:
        with self.transaction():
            self.connection.execute('''
                UPDATE clamp_captures SET
                    stage = 'fixed', pulse = ?, raw_a = ?, raw_b = ?,
                    used_board = ?, channel = ?, adopted_code = ?
                WHERE id = ? AND stage = 'armed'
            ''', (pulse, raw_a, raw_b, used_board, channel, adopted_code, capture_id))
        return self.get_capture(capture_id)

    def mark_delivery(self, capture_id: int, delivery: str, detail: str | None = None) -> ClampCapture:
        with self.transaction():
            self.connection.execute(
                'UPDATE clamp_captures SET delivery = ?, detail = ? WHERE id = ?',
                (delivery, detail, capture_id))
        return self.get_capture(capture_id)

    def add_mount_event(self, board: str, capture_id: int | None = None) -> MountEvent:
        with self.transaction():
            cursor = self.connection.execute(
                'INSERT INTO clamp_mount_events (board, capture_id) VALUES (?, ?)',
                (board, capture_id))
            event_id = cursor.lastrowid
        return MountEvent(event_id, board, capture_id)

    def mount_events(self, capture_id: int | None = None, *, limit: int = 10) -> tuple[MountEvent, ...]:
        if capture_id is None:
            rows = self.connection.execute(
                'SELECT id, board, capture_id FROM clamp_mount_events ORDER BY id DESC LIMIT ?',
                (limit,)).fetchall()
        else:
            rows = self.connection.execute('''
                SELECT id, board, capture_id FROM clamp_mount_events
                WHERE capture_id = ? ORDER BY id DESC LIMIT ?
            ''', (capture_id, limit)).fetchall()
        return tuple(MountEvent(*row) for row in reversed(rows))

    def latest_armed_capture_id(self) -> int | None:
        row = self.connection.execute(
            "SELECT id FROM clamp_captures WHERE stage = 'armed' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return None if row is None else int(row[0])

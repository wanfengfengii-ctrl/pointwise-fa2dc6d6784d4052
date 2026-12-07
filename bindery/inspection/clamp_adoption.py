"""验样台侧的夹台原采样采纳。

夹台把「实取当时冻结」的原始读数、实用板与采用通道送交过来；这里在
验样台自己的写事务内核对归属、只采纳核发开侧动作在实取当时接到的一路，
并复用普通实见的相容筛除与定向规则。同一开侧动作只准采纳一次。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from bindery.clamp.wiring import BOARDS, CLAMP_SIDES, channel_for_position
from bindery.inspection.candidates import compatible_conditions
from bindery.inspection.outcomes import determine_outcome
from bindery.inspection.store import InspectionStore
from bindery.proofs.editions import ProofEditions


class AdoptionError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ClampAdoption:
    action_id: int
    round_id: int
    capture_id: int
    board: str
    channel: str
    raw_a: int
    raw_b: int
    pulse: int
    code: int
    observation_id: int


@dataclass(frozen=True)
class DeliveryRecord:
    id: int
    round_id: int
    action_id: int
    capture_id: int
    outcome: str
    detail: str | None


class ClampLinkStore:
    """验样台库里记录的夹台送交与采纳出处。"""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def initialize(self):
        self.connection.executescript('''
            CREATE TABLE IF NOT EXISTS clamp_deliveries (
                id INTEGER PRIMARY KEY,
                round_id INTEGER NOT NULL,
                action_id INTEGER NOT NULL,
                capture_id INTEGER NOT NULL,
                outcome TEXT NOT NULL CHECK (outcome IN
                    ('received', 'adopted', 'incompatible', 'conflict')),
                detail TEXT,
                payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clamp_adoptions (
                action_id INTEGER PRIMARY KEY REFERENCES issued_actions(id),
                round_id INTEGER NOT NULL REFERENCES inspection_rounds(id),
                capture_id INTEGER NOT NULL,
                board TEXT NOT NULL CHECK (board IN ('P-A', 'P-B')),
                channel TEXT NOT NULL CHECK (channel IN ('A', 'B')),
                raw_a INTEGER NOT NULL,
                raw_b INTEGER NOT NULL,
                pulse INTEGER NOT NULL,
                code INTEGER NOT NULL,
                observation_id INTEGER NOT NULL UNIQUE REFERENCES accepted_observations(id)
            );
        ''')

    def get_adoption(self, action_id: int) -> ClampAdoption | None:
        row = self.connection.execute('''
            SELECT action_id, round_id, capture_id, board, channel, raw_a, raw_b,
                   pulse, code, observation_id
            FROM clamp_adoptions WHERE action_id = ?
        ''', (action_id,)).fetchone()
        return None if row is None else ClampAdoption(*row)

    def get_adoption_for_round(self, round_id: int) -> ClampAdoption | None:
        row = self.connection.execute('''
            SELECT action_id, round_id, capture_id, board, channel, raw_a, raw_b,
                   pulse, code, observation_id
            FROM clamp_adoptions WHERE round_id = ? ORDER BY action_id LIMIT 1
        ''', (round_id,)).fetchone()
        return None if row is None else ClampAdoption(*row)

    def list_deliveries(self, round_id: int) -> tuple[DeliveryRecord, ...]:
        rows = self.connection.execute('''
            SELECT id, round_id, action_id, capture_id, outcome, detail
            FROM clamp_deliveries WHERE round_id = ? ORDER BY id
        ''', (round_id,)).fetchall()
        return tuple(DeliveryRecord(*row) for row in rows)

    def record_delivery(self, *, round_id: int, action_id: int, capture_id: int,
                        outcome: str, payload: dict, detail: str | None = None) -> int:
        cursor = self.connection.execute('''
            INSERT INTO clamp_deliveries (round_id, action_id, capture_id, outcome, detail, payload)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (round_id, action_id, capture_id, outcome, detail,
              json.dumps(payload, ensure_ascii=False)))
        return int(cursor.lastrowid)

    def save_adoption(self, adoption: ClampAdoption):
        self.connection.execute('''
            INSERT INTO clamp_adoptions
                (action_id, round_id, capture_id, board, channel, raw_a, raw_b,
                 pulse, code, observation_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (adoption.action_id, adoption.round_id, adoption.capture_id, adoption.board,
              adoption.channel, adoption.raw_a, adoption.raw_b, adoption.pulse,
              adoption.code, adoption.observation_id))


def _strict_int(value: object, label: str) -> int:
    if type(value) is not int or value <= 0:
        raise AdoptionError(400, f'{label} 须为正整数')
    return value


def parse_adopt_payload(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise AdoptionError(400, '送交回包须为 JSON 对象')
    round_id = _strict_int(payload.get('round'), 'round')
    action_id = _strict_int(payload.get('action'), 'action')
    capture_id = _strict_int(payload.get('capture'), 'capture')
    pulse = _strict_int(payload.get('pulse'), 'pulse')
    raw_a = payload.get('raw_a')
    raw_b = payload.get('raw_b')
    if type(raw_a) is not int or type(raw_b) is not int:
        raise AdoptionError(400, '原始读数 A/B 须为整数')
    board = payload.get('board')
    position = payload.get('position')
    channel = payload.get('channel')
    if board not in BOARDS:
        raise AdoptionError(400, '实用板须为 P-A 或 P-B')
    if position not in CLAMP_SIDES:
        raise AdoptionError(400, '夹台开侧观察位须为 L 或 R')
    expected_channel = channel_for_position(board, position)
    if channel != expected_channel:
        raise AdoptionError(400,
                            f'实用板 {board} 上观察位 {position} 应取通道 {expected_channel}')
    code = raw_a if channel == 'A' else raw_b
    claimed_code = payload.get('code')
    if type(claimed_code) is not int or claimed_code != code:
        raise AdoptionError(400, '采用读数与原始读数、实用板接线不一致')
    return {
        'round_id': round_id, 'action_id': action_id, 'capture_id': capture_id,
        'pulse': pulse, 'raw_a': raw_a, 'raw_b': raw_b, 'board': board,
        'position': position, 'channel': channel, 'code': code,
    }


def adopt_capture(store: InspectionStore, editions: ProofEditions,
                  links: ClampLinkStore, payload: dict) -> dict:
    """采纳一次夹台原采样；返回给夹台的 JSON 结果字典。"""
    data = parse_adopt_payload(payload)
    round_id, action_id, capture_id = data['round_id'], data['action_id'], data['capture_id']

    record = store.get_round(round_id)  # 未知轮抛 KeyError -> 404
    if record.kind != 'clamp':
        raise AdoptionError(409, '该验样轮不是夹台轮，不能采纳夹台原采样')
    action = record.current_action
    if action is None or action.id != action_id or action.step != 2:
        raise AdoptionError(409, '送交动作不是该轮当前核发的开侧动作（串动作或归属欠证）')
    if action.position != data['position']:
        raise AdoptionError(409, '送交观察位与核发开侧观察位不符（归属欠证）')
    if record.state != 'side':
        raise AdoptionError(409, f'验样轮当前状态为 {record.state}，不能再采纳开侧原件')

    existing = links.get_adoption(action_id)
    if existing is not None:
        if existing.capture_id == capture_id and existing.code == data['code']:
            updated = store.get_round(round_id)
            return {'status': 'adopted', 'idempotent': True, 'round': _round_summary(updated),
                    'capture': capture_id, 'observation_id': existing.observation_id}
        raise AdoptionError(409, '同一开侧动作只准实采一次，须用原采样号复领')

    edition = editions.get(record.edition_id)
    compatible = tuple(
        condition for condition in compatible_conditions(edition, record.observations)
        if condition.expected[action.position] == data['code']
    )
    if not compatible:
        links.record_delivery(round_id=round_id, action_id=action_id, capture_id=capture_id,
                              outcome='incompatible', payload=data,
                              detail=f'归位读数 {action.position}={data["code"]} 与相容校样不符')
        raise AdoptionError(422,
                            f'归位读数 {action.position}={data["code"]} 与当前相容校样不符；'
                            '原采样已在夹台保留，未添正式实见')

    outcome = determine_outcome(compatible, 2, None)
    with store.transaction():
        # 写锁内再查一次，防止两个送交并发把同一动作采纳两次。
        raced = links.get_adoption(action_id)
        if raced is not None:
            if raced.capture_id == capture_id:
                updated = store.get_round(round_id)
                return {'status': 'adopted', 'idempotent': True, 'round': _round_summary(updated),
                        'capture': capture_id, 'observation_id': raced.observation_id}
            raise AdoptionError(409, '同一开侧动作只准实采一次，须用原采样号复领')
        observation = store.add_observation(action, data['code'])
        updated = store.save_round(round_id, outcome.state, direction=outcome.direction,
                                   reason=outcome.reason, position=outcome.position)
        adoption = ClampAdoption(
            action_id=action.id, round_id=round_id, capture_id=capture_id,
            board=data['board'], channel=data['channel'], raw_a=data['raw_a'],
            raw_b=data['raw_b'], pulse=data['pulse'], code=data['code'],
            observation_id=observation.id)
        links.save_adoption(adoption)
        links.record_delivery(round_id=round_id, action_id=action_id, capture_id=capture_id,
                              outcome='adopted', payload=data,
                              detail=f'已采纳 {data["board"]}/{data["channel"]} -> '
                                     f'{action.position}={data["code"]}')
    return {'status': 'adopted', 'idempotent': False, 'round': _round_summary(updated),
            'capture': capture_id, 'observation_id': observation.id,
            'direction': outcome.direction, 'state': outcome.state}


def _round_summary(record) -> dict:
    current = None if record.current_action is None else {
        'id': record.current_action.id, 'step': record.current_action.step,
        'position': record.current_action.position,
    }
    return {
        'id': record.id, 'kind': record.kind, 'state': record.state,
        'direction': record.direction, 'reason': record.reason,
        'current_action': current,
        'observations': [{'id': o.id, 'action_id': o.action_id, 'step': o.step,
                          'position': o.position, 'code': o.code}
                         for o in record.observations],
    }


def round_json(store: InspectionStore, round_id: int) -> dict:
    record = store.get_round(round_id)
    return _round_summary(record)

import json
from dataclasses import asdict, dataclass

from bindery.proofs.folding import FoldStep
from bindery.proofs.imposition import build_imposition
from bindery.proofs.visibility import ReadPoint
from bindery.proofs.windows import ObservationPosition, ProofCondition, build_expected_table, parse_positions
from bindery.sheets.registry import SampleRegistry


@dataclass(frozen=True)
class ProofEdition:
    id: int
    sample_id: int
    first: str
    side: str
    positions: tuple[ObservationPosition, ...]
    conditions: tuple[ProofCondition, ...]


class ProofEditions:
    def __init__(self, registry: SampleRegistry):
        self.registry = registry
        self.connection = registry.connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS proof_editions (
                id INTEGER PRIMARY KEY,
                sample_id INTEGER NOT NULL REFERENCES samples(id),
                snapshot TEXT NOT NULL,
                demo_key TEXT UNIQUE
            )
        ''')

    def publish(self, sample_id: int, configuration: object) -> ProofEdition:
        return self._publish(sample_id, configuration, None)

    def _publish(self, sample_id: int, configuration: object, key: str | None) -> ProofEdition:
        sample = self.registry.get(sample_id)
        if not isinstance(configuration, dict):
            raise ValueError('校样配置须为 JSON 对象')
        panels = build_imposition(sample.specification, configuration.get('marks'))
        positions = parse_positions(configuration.get('positions'))
        first, side = configuration.get('first'), configuration.get('side')
        if not any(p.name == first and p.kind == 'window' for p in positions):
            raise ValueError('预置首窗须引用已登记的窗')
        if not any(p.name == side and p.kind == 'side' for p in positions):
            raise ValueError('预置侧须引用已登记的开侧观察位')
        conditions = build_expected_table(panels, sample.specification.folds, positions,
                                          configuration.get('conditions'))
        snapshot = {
            'first': first, 'side': side,
            'positions': [asdict(position) for position in positions],
            'conditions': [asdict(condition) for condition in conditions],
        }
        cursor = self.connection.execute('''
            INSERT INTO proof_editions (sample_id, snapshot, demo_key) VALUES (?, ?, ?)
        ''', (sample_id, json.dumps(snapshot, ensure_ascii=False), key))
        return ProofEdition(cursor.lastrowid, sample_id, first, side, positions, conditions)

    def get(self, edition_id: int) -> ProofEdition:
        row = self.connection.execute('''
            SELECT id, sample_id, snapshot FROM proof_editions WHERE id = ?
        ''', (edition_id,)).fetchone()
        if row is None:
            raise KeyError(f'未找到校样 {edition_id}')
        return self._edition(row)

    def ensure_demo_edition(self, sample_id: int, key: str, configuration: object) -> ProofEdition:
        row = self.connection.execute('''
            SELECT id, sample_id, snapshot FROM proof_editions WHERE demo_key = ?
        ''', (key,)).fetchone()
        if row is None:
            return self._publish(sample_id, configuration, key)
        edition = self._edition(row)
        if edition.sample_id != sample_id:
            raise ValueError('样例初版与原登记样帖不相属')
        return edition

    @staticmethod
    def _edition(row) -> ProofEdition:
        edition_id, sample_id, snapshot = row
        data = json.loads(snapshot)
        positions = tuple(ObservationPosition(p['name'], p['kind'], p['view'], ReadPoint(**p['point']))
                          for p in data['positions'])
        conditions = tuple(ProofCondition(c['key'], c['direction'],
                                          tuple(FoldStep(**step) for step in c['steps']), c['expected'])
                           for c in data['conditions'])
        return ProofEdition(edition_id, sample_id, data['first'], data['side'], positions, conditions)

from dataclasses import dataclass

from bindery.proofs.folding import FoldStep, apply_folds, parse_steps, view_from_side
from bindery.proofs.imposition import Panel
from bindery.proofs.visibility import ReadPoint, parse_point, read_visible_code
from bindery.sheets.specification import FoldLine


@dataclass(frozen=True)
class ObservationPosition:
    name: str
    kind: str
    view: str
    point: ReadPoint


@dataclass(frozen=True)
class ProofCondition:
    key: str
    direction: str
    steps: tuple[FoldStep, ...]
    expected: dict[str, int | None]


def _name(entry: dict, key: str, label: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'请填写{label}')
    return value.strip()


def parse_positions(entries: object) -> tuple[ObservationPosition, ...]:
    if not isinstance(entries, list) or not entries:
        raise ValueError('请配置具名观察位')
    positions = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError('观察位配置须为对象')
        name = _name(entry, 'name', '观察位名称')
        kind, view = entry.get('kind'), entry.get('view')
        if kind not in ('window', 'side'):
            raise ValueError(f'观察位 {name} 须为窗或开侧')
        if view not in ('closed_top', 'closed_bottom', 'open_fixed', 'open_flap'):
            raise ValueError(f'观察位 {name} 引用未知视图')
        if kind == 'window' and view not in ('closed_top', 'closed_bottom'):
            raise ValueError(f'首窗观察位 {name} 须使用闭合视图')
        if name in positions:
            raise ValueError(f'观察位 {name} 重复')
        positions[name] = ObservationPosition(name, kind, view, parse_point(entry.get('point')))
    return tuple(positions.values())


def build_expected_table(panels: tuple[Panel, ...], registered: tuple[FoldLine, ...],
                         positions: tuple[ObservationPosition, ...], entries: object
                         ) -> tuple[ProofCondition, ...]:
    if not isinstance(entries, list) or not entries:
        raise ValueError('请配置至少一种可能折向')
    conditions = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError('折向情形须为对象')
        key = _name(entry, 'id', '情形号')
        direction = _name(entry, 'direction', '装订方向')
        if key in conditions:
            raise ValueError(f'情形号 {key} 重复')
        steps = parse_steps(entry.get('steps'), registered)
        try:
            layout = apply_folds(panels, steps)
        except ValueError as error:
            raise ValueError(f'情形 {key}：{error}') from error
        expected = {}
        for position in positions:
            try:
                view = view_from_side(layout, position.view)
                expected[position.name] = read_visible_code(view, position.point)
            except ValueError as error:
                raise ValueError(f'情形 {key} 的观察位 {position.name}：{error}') from error
        conditions[key] = ProofCondition(key, direction, steps, expected)
    return tuple(conditions.values())

from dataclasses import dataclass, replace

from bindery.proofs.imposition import FaceMark, Panel
from bindery.sheets.specification import FoldLine


@dataclass(frozen=True)
class FoldStep:
    axis: str
    at: int
    move: str
    stack: str


@dataclass(frozen=True)
class LayerView:
    panels: tuple[Panel, ...]
    from_top: bool


@dataclass(frozen=True)
class FoldedLayout:
    panels: tuple[Panel, ...]
    fixed_view: LayerView
    flap_view: LayerView


def parse_steps(entries: object, registered: tuple[FoldLine, ...]) -> tuple[FoldStep, ...]:
    if not isinstance(entries, list) or not entries:
        raise ValueError('每个折向情形须配置至少一道折')
    steps = []
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {'axis', 'at', 'move', 'stack'}:
            raise ValueError('折向须包含轴、折位、活动半面和堆叠方向')
        step = FoldStep(**entry)
        _validate_step(step)
        if FoldLine(step.axis, step.at) not in registered:
            raise ValueError(f'折向引用未登记的折位 {step.axis}={step.at}')
        steps.append(step)
    return tuple(steps)


def _validate_step(step: FoldStep):
    if step.axis not in ('x', 'y') or type(step.at) is not int:
        raise ValueError('折向须使用整数折位')
    if step.move not in ('low', 'high') or step.stack not in ('over', 'under'):
        raise ValueError('请选择有效的活动半面和堆叠方向')


def _clip(panel: Panel, axis: str, low: int, high: int) -> Panel:
    piece = (replace(panel, x0=low, x1=high) if axis == 'x'
             else replace(panel, y0=low, y1=high))
    return replace(piece, marks=tuple(mark for mark in panel.marks
                                      if piece.interior(mark.x, mark.y)))


def _divide(panel: Panel, step: FoldStep) -> tuple[Panel | None, Panel | None]:
    low, high = (panel.x0, panel.x1) if step.axis == 'x' else (panel.y0, panel.y1)
    if high <= step.at:
        return panel, None
    if low >= step.at:
        return None, panel
    return _clip(panel, step.axis, low, step.at), _clip(panel, step.axis, step.at, high)


def _reflect(panel: Panel, step: FoldStep) -> Panel:
    mirror = 2 * step.at
    if step.axis == 'x':
        marks = tuple(FaceMark(mirror - m.x, m.y, m.face, m.code) for m in panel.marks)
        return Panel(mirror - panel.x1, panel.y0, mirror - panel.x0,
                     panel.y1, not panel.front_up, marks)
    marks = tuple(FaceMark(m.x, mirror - m.y, m.face, m.code) for m in panel.marks)
    return Panel(panel.x0, mirror - panel.y1, panel.x1, mirror - panel.y0,
                 not panel.front_up, marks)


def _fold_once(panels: tuple[Panel, ...], step: FoldStep) -> FoldedLayout:
    _validate_step(step)
    fixed = []
    moving = []
    for panel in panels:
        low, high = _divide(panel, step)
        active, stationary = (low, high) if step.move == 'low' else (high, low)
        if stationary is not None:
            fixed.append(stationary)
        if active is not None:
            moving.append(_reflect(active, step))
    if not fixed or not moving:
        raise ValueError(f'当前折位 {step.axis}={step.at} 两侧须有面片')
    kept, flap = tuple(fixed), tuple(reversed(moving))
    over = step.stack == 'over'
    stack = kept + flap if over else flap + kept
    return FoldedLayout(stack, LayerView(kept, over), LayerView(flap, not over))


def apply_folds(panels: tuple[Panel, ...], steps: tuple[FoldStep, ...]) -> FoldedLayout:
    if not steps:
        raise ValueError('缺少折向步骤')
    layout = _fold_once(panels, steps[0])
    for step in steps[1:]:
        layout = _fold_once(layout.panels, step)
    return layout


def view_from_side(layout: FoldedLayout, view: str) -> LayerView:
    if view == 'closed_top':
        return LayerView(layout.panels, True)
    if view == 'closed_bottom':
        return LayerView(layout.panels, False)
    if view == 'open_fixed':
        return layout.fixed_view
    if view == 'open_flap':
        return layout.flap_view
    raise ValueError(f'未知观察视图 {view}')

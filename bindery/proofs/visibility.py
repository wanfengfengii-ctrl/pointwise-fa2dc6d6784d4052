from dataclasses import dataclass

from bindery.proofs.folding import LayerView


@dataclass(frozen=True)
class ReadPoint:
    x: int
    y: int


def parse_point(value: object) -> ReadPoint:
    if not isinstance(value, list) or len(value) != 2 or any(type(v) is not int for v in value):
        raise ValueError('取读点须为一对整数毫米坐标')
    return ReadPoint(*value)


def read_visible_code(view: LayerView, point: ReadPoint) -> int | None:
    layers = reversed(view.panels) if view.from_top else iter(view.panels)
    for panel in layers:
        if not panel.covers(point.x, point.y):
            continue
        if not panel.interior(point.x, point.y):
            raise ValueError(f'取读点 ({point.x}, {point.y}) 落在可见面片边界')
        face = 'front' if panel.front_up == view.from_top else 'back'
        for mark in panel.marks:
            if (mark.x, mark.y, mark.face) == (point.x, point.y, face):
                return mark.code
        return None
    raise ValueError(f'取读点 ({point.x}, {point.y}) 不在该观察视图内')

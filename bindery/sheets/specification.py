from dataclasses import dataclass


@dataclass(frozen=True)
class FoldLine:
    axis: str
    at: int


@dataclass(frozen=True)
class SheetSpecification:
    width: int
    height: int
    folds: tuple[FoldLine, ...]


def validate_specification(payload: dict) -> SheetSpecification:
    width = payload.get('width')
    height = payload.get('height')
    if type(width) is not int or type(height) is not int or min(width, height) < 2:
        raise ValueError('纸幅须为至少 2 毫米的整数尺寸')
    entries = payload.get('folds')
    if not isinstance(entries, list) or not entries:
        raise ValueError('请登记至少一道折位')
    folds = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError('折位须包含轴和整数位置')
        axis, at = entry.get('axis'), entry.get('at')
        if axis not in ('x', 'y') or type(at) is not int:
            raise ValueError('折位须使用 x 或 y 轴上的整数位置')
        limit = width if axis == 'x' else height
        if not 0 < at < limit:
            raise ValueError(f'折位 {axis}={at} 须在纸幅内部')
        line = FoldLine(axis, at)
        if line in folds:
            raise ValueError(f'折位 {axis}={at} 重复')
        folds.append(line)
    return SheetSpecification(width, height, tuple(folds))

from dataclasses import dataclass

from bindery.sheets.specification import SheetSpecification


@dataclass(frozen=True)
class FaceMark:
    x: int
    y: int
    face: str
    code: int | None


@dataclass(frozen=True)
class Panel:
    x0: int
    y0: int
    x1: int
    y1: int
    front_up: bool
    marks: tuple[FaceMark, ...]

    def interior(self, x: int, y: int) -> bool:
        return self.x0 < x < self.x1 and self.y0 < y < self.y1

    def covers(self, x: int, y: int) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1


def build_imposition(specification: SheetSpecification, entries: object) -> tuple[Panel, ...]:
    if not isinstance(entries, list):
        raise ValueError('版面标记须为列表')
    marks = {}
    for entry in entries:
        if not isinstance(entry, list) or len(entry) != 4:
            raise ValueError('版面标记须包含坐标、正反面和报码')
        x, y, face, code = entry
        if type(x) is not int or type(y) is not int:
            raise ValueError('版面标记须使用整数毫米坐标')
        if not (0 < x < specification.width and 0 < y < specification.height):
            raise ValueError(f'版面标记 ({x}, {y}) 须在纸幅内部')
        if face not in ('front', 'back') or (code is not None and type(code) is not int):
            raise ValueError('标记须位于正面或反面，报码须为整数或空')
        key = (x, y, face)
        if key in marks and marks[key] != code:
            raise ValueError(f'同一可见位置 ({x}, {y}, {face}) 有矛盾标记')
        marks[key] = code
    face_marks = tuple(FaceMark(*key, code) for key, code in marks.items())
    return (Panel(0, 0, specification.width, specification.height, True, face_marks),)

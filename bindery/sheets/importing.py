from bindery.sheets.registry import SampleRecord, SampleRegistry
from bindery.sheets.specification import validate_specification


class SheetImportError(ValueError):
    pass


def parse_sheet(payload: object):
    if not isinstance(payload, dict):
        raise SheetImportError('印样登记须为 JSON 对象')
    fields = []
    for key, label in (('imprint', '印样号'), ('batch', '批次'), ('name', '样帖名')):
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise SheetImportError(f'请填写{label}')
        fields.append(value.strip())
    try:
        specification = validate_specification(payload)
    except ValueError as error:
        raise SheetImportError(str(error)) from error
    return *fields, specification


def register(registry: SampleRegistry, payload: object, *, demo_key: str | None = None) -> SampleRecord:
    imprint, batch, name, specification = parse_sheet(payload)
    return registry.add(imprint, batch, name, specification, demo_key=demo_key)

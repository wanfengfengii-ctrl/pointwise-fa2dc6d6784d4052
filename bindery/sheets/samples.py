from dataclasses import dataclass

from bindery.sheets.importing import SheetImportError, parse_sheet, register
from bindery.sheets.registry import SampleRecord, SampleRegistry


@dataclass(frozen=True)
class DemoSample:
    key: str
    sample: SampleRecord


def ensure_demo_sample(registry: SampleRegistry, document: dict) -> DemoSample:
    key = document.get('key')
    if not isinstance(key, str) or not key or key.strip() != key:
        raise SheetImportError('样例须有稳定的登记键')
    payload = document.get('sheet')
    existing = registry.find_demo(key)
    if existing is None:
        return DemoSample(key, register(registry, payload, demo_key=key))
    recorded = (existing.imprint, existing.batch, existing.name, existing.specification)
    if parse_sheet(payload) != recorded:
        raise SheetImportError('样例键与原登记不一致')
    return DemoSample(key, existing)

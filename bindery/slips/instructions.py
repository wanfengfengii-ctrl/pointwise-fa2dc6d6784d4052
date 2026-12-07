from dataclasses import dataclass

from bindery.inspection.store import RoundRecord
from bindery.sheets.registry import SampleRecord


@dataclass(frozen=True)
class SlipObservation:
    sequence: int
    observation_id: int
    position: str
    code: int


@dataclass(frozen=True)
class SlipSnapshot:
    round_id: int
    edition_id: int
    sample_id: int
    sample_name: str
    imprint: str
    batch: str
    direction: str
    observations: tuple[SlipObservation, ...]
    number: int | None = None


def build_instructions(record: RoundRecord, sample: SampleRecord) -> SlipSnapshot:
    if record.state != 'decided' or not record.direction or not record.observations:
        raise ValueError('装订验样单须有定向结果和正式实见')
    if sample.id != record.sample_id:
        raise ValueError('指令来源样帖与验样轮不符')
    observations = tuple(SlipObservation(o.step, o.id, o.position, o.code)
                         for o in record.observations)
    return SlipSnapshot(record.id, record.edition_id, sample.id, sample.name, sample.imprint,
                        sample.batch, record.direction, observations)

from dataclasses import dataclass

from bindery.inspection.candidates import remaining_directions
from bindery.proofs.windows import ProofCondition


@dataclass(frozen=True)
class InspectionOutcome:
    state: str
    direction: str | None = None
    position: str | None = None
    reason: str | None = None


def determine_outcome(conditions: tuple[ProofCondition, ...], completed_step: int,
                      side_position: str | None) -> InspectionOutcome:
    if not conditions or completed_step not in (1, 2):
        raise ValueError('定向须基于已受理的相容实见')
    directions = remaining_directions(conditions)
    if len(directions) == 1:
        return InspectionOutcome('decided', direction=next(iter(directions)))
    if completed_step == 2:
        return InspectionOutcome('replace', reason='已开侧，仍有多个装订方向')
    if side_position is None:
        return InspectionOutcome('replace', reason='预置侧缺少判读依据')
    return InspectionOutcome('side', position=side_position)

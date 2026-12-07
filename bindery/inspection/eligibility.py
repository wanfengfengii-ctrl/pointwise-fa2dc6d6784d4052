from bindery.proofs.editions import ProofEdition
from bindery.proofs.windows import ProofCondition


def _readable(position: str, conditions: tuple[ProofCondition, ...]) -> bool:
    return bool(conditions) and all(condition.expected[position] is not None
                                    for condition in conditions)


def configured_first_position(edition: ProofEdition) -> str | None:
    return edition.first if _readable(edition.first, edition.conditions) else None


def configured_side_position(edition: ProofEdition, conditions: tuple[ProofCondition, ...],
                             completed_step: int) -> str | None:
    if completed_step != 1 or not _readable(edition.side, conditions):
        return None
    return edition.side

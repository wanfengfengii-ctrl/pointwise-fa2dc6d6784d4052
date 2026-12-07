from bindery.inspection.store import AcceptedObservation
from bindery.proofs.editions import ProofEdition
from bindery.proofs.windows import ProofCondition


def compatible_conditions(edition: ProofEdition,
                          observations: tuple[AcceptedObservation, ...]) -> tuple[ProofCondition, ...]:
    candidates = edition.conditions
    for observation in observations:
        candidates = tuple(condition for condition in candidates
                           if condition.expected.get(observation.position) == observation.code)
    return candidates


def remaining_directions(conditions: tuple[ProofCondition, ...]) -> frozenset[str]:
    return frozenset(condition.direction for condition in conditions)

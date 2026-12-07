from dataclasses import dataclass

from bindery.inspection.candidates import compatible_conditions
from bindery.inspection.eligibility import configured_side_position
from bindery.inspection.outcomes import determine_outcome
from bindery.inspection.store import AcceptedObservation, InspectionStore, RoundRecord
from bindery.proofs.editions import ProofEditions


@dataclass(frozen=True)
class ObservationResult:
    status: str
    round: RoundRecord
    observation: AcceptedObservation | None = None


def accept_observation(store: InspectionStore, editions: ProofEditions, round_id: int,
                       action_id: int, code: int) -> ObservationResult:
    with store.transaction():
        record = store.get_round(round_id)
        action = record.current_action
        if action is None or action.id != action_id:
            return ObservationResult('stale', record)
        if record.kind == 'clamp' and action.step == 2:
            # 夹台轮的开侧只能由夹台固定原采样后经送交采纳，手填一律 409，
            # 且不添加任何正式实见。
            return ObservationResult('clamp_side', record)
        if type(code) is not int:
            return ObservationResult('invalid', record)
        edition = editions.get(record.edition_id)
        current = compatible_conditions(edition, record.observations)
        compatible = tuple(condition for condition in current
                           if condition.expected[action.position] == code)
        if not compatible:
            return ObservationResult('invalid', record)
        side = configured_side_position(edition, compatible, action.step)
        outcome = determine_outcome(compatible, action.step, side)
        observation = store.add_observation(action, code)
        updated = store.save_round(round_id, outcome.state, direction=outcome.direction,
                                   reason=outcome.reason, position=outcome.position)
        return ObservationResult('accepted', updated, observation)


def get_observation(store: InspectionStore, observation_id: int) -> AcceptedObservation:
    return store.get_observation(observation_id)

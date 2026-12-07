from bindery.inspection.clamp_adoption import ClampLinkStore
from bindery.inspection.sessions import UnresolvedInspection as UnresolvedInspection
from bindery.inspection.sessions import get_completed_round
from bindery.inspection.store import InspectionStore
from bindery.sheets.registry import SampleRegistry
from bindery.slips.history import SlipHistory
from bindery.slips.instructions import SlipSnapshot, build_instructions


def issue(store: InspectionStore, registry: SampleRegistry, history: SlipHistory,
          round_id: int) -> SlipSnapshot:
    record = get_completed_round(store, round_id)
    sample = registry.get(record.sample_id)
    clamp = ClampLinkStore(store.connection).get_adoption_for_round(round_id)
    return history.issue_or_retrieve(build_instructions(record, sample, clamp))

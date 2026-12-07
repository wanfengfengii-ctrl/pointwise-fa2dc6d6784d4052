from bindery.clamp.wiring import CLAMP_SIDES
from bindery.inspection.eligibility import configured_first_position
from bindery.inspection.store import InspectionStore, RoundRecord
from bindery.proofs.editions import ProofEditions


class EditionMismatch(ValueError):
    pass


class UnresolvedInspection(ValueError):
    pass


class ClampProofUnsupported(ValueError):
    pass


def open_round(store: InspectionStore, editions: ProofEditions, sample_id: int,
               edition_id: int) -> RoundRecord:
    with store.transaction():
        editions.registry.get(sample_id)
        edition = editions.get(edition_id)
        if edition.sample_id != sample_id:
            raise EditionMismatch('该校样不属于请求的样帖')
        active = store.find_active(sample_id)
        if active is not None:
            return active
        previous = store.find_for_edition(sample_id, edition_id)
        if previous is not None:
            return previous
        position = configured_first_position(edition)
        reason = '预置首窗缺少判读依据' if position is None else None
        return store.create_round(sample_id, edition_id, position, reason)


def open_clamp_round(store: InspectionStore, editions: ProofEditions, sample_id: int,
                     edition_id: int) -> RoundRecord:
    """开夹台轮。归属与复领规则同普通开轮；新建轮只接受预置侧 L/R 的校样。

    已有在办轮或同样同版的历史轮时原样返回（含其原轮型），不改变旧轮。
    """
    with store.transaction():
        editions.registry.get(sample_id)
        edition = editions.get(edition_id)
        if edition.sample_id != sample_id:
            raise EditionMismatch('该校样不属于请求的样帖')
        active = store.find_active(sample_id)
        if active is not None:
            return active
        previous = store.find_for_edition(sample_id, edition_id)
        if previous is not None:
            return previous
        if edition.side not in CLAMP_SIDES:
            raise ClampProofUnsupported(
                f'夹台轮只支持预置侧为 L 或 R 的校样；当前校样预置侧为 {edition.side}')
        position = configured_first_position(edition)
        reason = '预置首窗缺少判读依据' if position is None else None
        return store.create_round(sample_id, edition_id, position, reason, kind='clamp')


def get_round(store: InspectionStore, round_id: int) -> RoundRecord:
    with store.transaction(write=False):
        return store.get_round(round_id)


def get_completed_round(store: InspectionStore, round_id: int) -> RoundRecord:
    record = get_round(store, round_id)
    if record.state != 'decided' or record.direction is None or not record.observations:
        raise UnresolvedInspection('验样尚未定向，不能领取装订验样单')
    return record

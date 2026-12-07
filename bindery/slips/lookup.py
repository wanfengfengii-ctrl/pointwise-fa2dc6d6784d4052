from bindery.slips.history import SlipHistory
from bindery.slips.instructions import SlipSnapshot


class SlipNotFound(KeyError):
    pass


def lookup(history: SlipHistory, number: int) -> SlipSnapshot:
    snapshot = history.get(number)
    if snapshot is None:
        raise SlipNotFound(f'未找到装订验样单 {number}')
    return snapshot

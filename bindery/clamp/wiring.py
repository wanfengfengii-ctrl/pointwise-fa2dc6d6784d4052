"""夹台接线板与核发观察位之间的固定接线关系。

两块板都接 A/B 两路接收器，但同一接收器端子在不同板上接到不同的
样帖观察侧。正式开侧只采用「实取当时」触点记录的实用板所对应的那一路。
"""

from __future__ import annotations

BOARDS: tuple[str, ...] = ('P-A', 'P-B')

#: 夹台轮只支持预置侧为 L 或 R 的固定校样。
CLAMP_SIDES: frozenset[str] = frozenset({'L', 'R'})

#: 触点接收器记录的触点号 -> 实装板（与 Rig.emit 的写入顺序一致）。
BOARD_BY_CONTACT: dict[int, str] = {0: 'P-A', 1: 'P-B'}

#: 各板上 A/B 端子分别接到的观察侧。
SIDE_BY_CHANNEL: dict[str, dict[str, str]] = {
    'P-A': {'A': 'L', 'B': 'R'},
    'P-B': {'A': 'R', 'B': 'L'},
}

#: 观察侧 -> 实取当时应采用的接收器端子。
CHANNEL_BY_SIDE: dict[str, dict[str, str]] = {
    board: {side: channel for channel, side in mapping.items()}
    for board, mapping in SIDE_BY_CHANNEL.items()
}


def board_for_contact(contact: int) -> str:
    try:
        return BOARD_BY_CONTACT[contact]
    except KeyError as error:
        raise ValueError(f'未知触点号 {contact}') from error


def channel_for_position(board: str, position: str) -> str:
    try:
        return CHANNEL_BY_SIDE[board][position]
    except KeyError as error:
        raise ValueError(f'板 {board} 没有接到观察位 {position}') from error


def read_position_code(board: str, position: str, raw_a: int, raw_b: int) -> tuple[str, int]:
    """按实取当时的实用板接线，取出核发观察位对应的原始读数。"""
    channel = channel_for_position(board, position)
    return channel, (raw_a if channel == 'A' else raw_b)

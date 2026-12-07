"""夹台办理流程：开轮核验、双路布防、换板、固定原采样与送交。"""

from __future__ import annotations

import sqlite3

from bindery.clamp.store import ClampCapture, ClampStore, MountEvent
from bindery.clamp.upstream import InspectionClient, UpstreamTransportError
from bindery.clamp.wiring import CLAMP_SIDES, board_for_contact, read_position_code
from bindery.workbench.http import RequestError


class ClampWorkflow:
    def __init__(self, store: ClampStore, rig, client: InspectionClient):
        self.store = store
        self.rig = rig
        self.client = client

    def start(self, round_id: int, action_id: int, capture_id: int) -> ClampCapture:
        try:
            existing = self.store.get_capture(capture_id)
        except KeyError:
            existing = None
        if existing is not None:
            # 同号同参可复领：直接回到原采样页，不重复布防、不重复实采。
            if (existing.round_id, existing.action_id) != (round_id, action_id):
                raise RequestError(
                    409, f'原采样号 {capture_id} 已归属轮 {existing.round_id} 动作 '
                         f'{existing.action_id}；同号改参拒绝办理')
            return existing

        same_action = self.store.find_by_action(round_id, action_id)
        if same_action is not None:
            raise RequestError(
                409, f'核发开侧动作 {action_id} 已用原采样号 {same_action.id} 实采一次；'
                     '同一开侧动作只准实采一次，请用原采样号复领')

        reply = self.client.fetch_round(round_id)
        if reply.status == 404:
            raise RequestError(404, str(reply.data.get('error') or f'未找到验样轮 {round_id}'))
        if not reply.ok:
            raise RequestError(
                409, f'归属欠证：验样台拒绝核验轮 {round_id}'
                     f'（{reply.data.get("error", reply.status)}）')
        round_data = reply.data
        if round_data.get('kind') != 'clamp':
            raise RequestError(409, '该验样轮是普通轮，不能在夹台按开侧动作采样')
        current = round_data.get('current_action')
        if not isinstance(current, dict) or current.get('id') != action_id \
                or current.get('step') != 2:
            raise RequestError(
                409, f'动作 {action_id} 不是轮 {round_id} 当前核发的开侧动作（串动作）')
        position = current.get('position')
        if position not in CLAMP_SIDES:
            raise RequestError(409, f'夹台开侧观察位须为 L 或 R，当前为 {position}')
        if round_data.get('state') != 'side':
            raise RequestError(409, f'验样轮当前状态为 {round_data.get("state")}，不能开始开侧采样')

        channel_receiver = self.rig.arm_channels()
        contact_receiver = self.rig.arm_contact()
        try:
            return self.store.create_armed(
                capture_id, round_id, action_id, position,
                channel_receiver, contact_receiver)
        except sqlite3.IntegrityError as error:
            raise RequestError(409, '该轮动作已有原采样，同一开侧动作只准实采一次') from error

    def mount(self, board: str, capture_id: int | None = None) -> MountEvent:
        if board not in ('P-A', 'P-B'):
            raise ValueError('未知接线板')
        self.rig.mount(board)  # 使指定板实际生效
        if capture_id is None:
            capture_id = self.store.latest_armed_capture_id()
        return self.store.add_mount_event(board, capture_id)

    def read(self, capture_id: int) -> ClampCapture:
        cap = self.store.get_capture(capture_id)
        if cap.stage == 'fixed':
            return cap  # 已固定：凭原号继续，不覆盖冻结出处
        channels = self.rig.read_channels(cap.channel_receiver)
        contact = self.rig.read_contact(cap.contact_receiver)
        if channels is None or contact is None:
            raise RequestError(
                409, f'实取未完：原采样 {capture_id} 的双路接收器尚无脉冲记录，'
                     '请先在试件控制页触发一次实取')
        if channels.pulse != contact.pulse:
            raise RequestError(
                409, f'双路脉冲号不一致（通道 {channels.pulse} / 触点 {contact.pulse}），归属待核')
        try:
            used_board = board_for_contact(contact.contact)
            channel, code = read_position_code(used_board, cap.position, channels.a, channels.b)
        except ValueError as error:
            raise RequestError(409, f'实取出处无法归位：{error}') from error
        return self.store.freeze(
            cap.id, pulse=channels.pulse, raw_a=channels.a, raw_b=channels.b,
            used_board=used_board, channel=channel, adopted_code=code)

    def send(self, round_id: int, action_id: int, capture_id: int
             ) -> tuple[int, ClampCapture, str]:
        cap = self.store.get_capture(capture_id)
        if cap.round_id != round_id or cap.action_id != action_id:
            raise RequestError(
                409, f'送交号码（轮 {round_id} / 动作 {action_id} / 采样 {capture_id}）'
                     '与夹台原采样归属不符')
        if cap.stage != 'fixed' or cap.used_board is None or cap.channel is None \
                or cap.adopted_code is None:
            raise RequestError(409, f'原采样 {capture_id} 尚未取回并固定，不能送交')
        payload = {
            'round': cap.round_id, 'action': cap.action_id, 'capture': cap.id,
            'pulse': cap.pulse, 'raw_a': cap.raw_a, 'raw_b': cap.raw_b,
            'board': cap.used_board, 'channel': cap.channel,
            'position': cap.position, 'code': cap.adopted_code,
        }
        try:
            reply = self.client.adopt_capture(payload)
        except UpstreamTransportError as error:
            cap = self.store.mark_delivery(cap.id, 'checking', str(error))
            return 200, cap, '送件未能确认，已反馈待核；验样台复联后可凭同一原采样号重投。'

        if reply.status == 200 and reply.data.get('status') == 'adopted':
            detail = f"验样台已采纳，轮状态 {reply.data.get('state')}，方向 {reply.data.get('direction') or '待后续'}".strip()
            cap = self.store.mark_delivery(cap.id, 'adopted', detail)
            return 200, cap, '原采样已送交并被验样台采纳（已采用）。'
        if reply.status == 422:
            detail = str(reply.data.get('error') or '归位读数不相容')
            cap = self.store.mark_delivery(cap.id, 'incompatible', detail)
            return 422, cap, detail
        if reply.status == 404:
            raise RequestError(404, str(reply.data.get('error') or '验样台轮或动作未知'))
        detail = str(reply.data.get('error') or f'验样台拒绝送交（HTTP {reply.status}）')
        self.store.mark_delivery(cap.id, 'conflict', detail)
        raise RequestError(409, detail)

import json
import shutil
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from bindery.clamp.store import ClampStore
from bindery.clampbench import ClampServer, Rig
from bindery.slips.lookup import lookup
from bindery.workbench.desk import Desk
from tests.http_fixture import Document, LiveDesk, sample_document

OPENER = build_opener(ProxyHandler({}))


class ClampHarness:
    """一台验样台（LiveDesk）加一台真实夹台 HTTP 服务，各自独立库文件。"""

    def __init__(self, case: unittest.TestCase):
        self.case = case
        self.site = LiveDesk(case)
        self.root = Path(tempfile.mkdtemp(prefix='clamp-test-'))
        case.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.cp_db = self.root / 'clamp.sqlite3'
        self.rig_db = self.root / 'rig.sqlite3'
        self.clamp = None
        self.thread = None
        self.start_clamp()

    def start_clamp(self):
        self.clamp = ClampServer(('127.0.0.1', 0), self.cp_db, self.rig_db, self.site.base)
        self.base = f'http://127.0.0.1:{self.clamp.server_port}'
        self.thread = Thread(target=self.clamp.serve_forever,
                            kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()

    def stop_clamp(self):
        if self.clamp is None:
            return
        self.clamp.shutdown()
        self.thread.join(timeout=5)
        self.clamp.server_close()
        self.case.assertFalse(self.thread.is_alive())
        self.clamp = None
        self.thread = None

    def restart_clamp(self):
        self.stop_clamp()
        self.start_clamp()

    def restart_workbench(self):
        self.site.restart()

    def raw_request(self, base: str, path: str, data: bytes | None = None):
        request = Request(base + path, data=data)
        try:
            response = OPENER.open(request, timeout=10)
            return response.status, response.read().decode('utf-8')
        except HTTPError as error:
            return error.code, error.read().decode('utf-8')

    def clamp_doc(self, path: str, data: bytes | None = None) -> Document:
        status, raw = self.raw_request(self.base, path, data)
        document = Document(status, raw)
        document.raw = raw
        return document

    def wb_raw(self, path: str, data: bytes | None = None):
        return self.raw_request(self.site.base, path, data)

    def open_clamp_round(self, sample_id: int, edition_id: int) -> Document:
        home = self.site.request('/')
        return self.site.submit(home.forms['clamp-open'],
                                sample=str(sample_id), edition=str(edition_id))

    def window_report(self, round_page: Document, code) -> Document:
        return self.site.submit(round_page.forms['report'], code=str(code))

    def side_action_id(self, round_id: int) -> int:
        record = self.site.read_round(round_id)
        self.case.assertIsNotNone(record.current_action)
        return record.current_action.id

    def clamp_start(self, round_id: int, action_id: int, capture: int) -> Document:
        return self.clamp_doc('/clamp/start', urlencode(
            {'round': round_id, 'action': action_id, 'capture': capture}).encode('ascii'))

    def pulse(self, left: int, right: int) -> Document:
        bench = self.clamp_doc('/bench')
        return self.clamp_doc(bench.forms['pulse'].action,
                              urlencode({'left': left, 'right': right}).encode('ascii'))

    def clamp_read(self, capture: int) -> Document:
        return self.clamp_doc('/clamp/read', urlencode({'capture': capture}).encode('ascii'))

    def clamp_mount(self, board: str, capture: int | None = None) -> Document:
        fields = {'board': board}
        if capture is not None:
            fields['capture'] = str(capture)
        return self.clamp_doc('/clamp/mount', urlencode(fields).encode('ascii'))

    def clamp_send(self, round_id: int, action_id: int, capture: int) -> Document:
        return self.clamp_doc('/clamp/send', urlencode(
            {'round': round_id, 'action': action_id, 'capture': capture}).encode('ascii'))

    def clamp_store(self) -> ClampStore:
        from bindery.workbench.http import connect
        return ClampStore(connect(self.cp_db))


class ClampFlowTests(unittest.TestCase):
    def setUp(self):
        self.h = ClampHarness(self)

    def tearDown(self):
        self.h.stop_clamp()

    def _south_edition_ids(self):
        return self.h.site.demo_ids()

    def test_canonical_south_freeze_then_switch_and_restart(self):
        """CLAMP.md 核对：P-B 实采 A=0 B=7（B 接 L），固定后换 P-A，
        两台重开，凭原采样号补送仍签南向，单上列原采样号/P-B/通道 B。"""
        h = self.h
        sample_id, edition_id = self._south_edition_ids()

        opened = h.open_clamp_round(sample_id, edition_id)
        self.assertEqual(opened.status, 200)
        self.assertEqual(opened.turn, '看窗 · W')
        round_id = opened.number('current-round')

        side_page = h.window_report(opened, 0)
        self.assertEqual(side_page.status, 200)
        self.assertNotIn('report', side_page.forms)
        self.assertIn('待送', side_page.text)
        record = h.site.read_round(round_id)
        self.assertEqual(record.kind, 'clamp')
        self.assertEqual(record.state, 'side')
        self.assertEqual((record.current_action.step, record.current_action.position), (2, 'L'))
        action_id = record.current_action.id

        started = h.clamp_start(round_id, action_id, 1)
        self.assertEqual(started.status, 200)
        self.assertIn('已按核发动作开始双路采样', started.text)

        pulsed = h.pulse(7, 0)
        self.assertEqual(pulsed.status, 200)
        self.assertIn('脉冲 1', pulsed.text)

        fixed = h.clamp_read(1)
        self.assertEqual(fixed.status, 200)
        self.assertIn('原始 A=0', fixed.raw)
        self.assertIn('原始 B=7', fixed.raw)
        self.assertIn('id="used-board">P-B<', fixed.raw)
        self.assertIn('id="adopted-channel">B → L = 7<', fixed.raw)
        self.assertIn('id="live-board">P-B<', fixed.raw)
        self.assertIn('换板状态', fixed.text)
        self.assertIn('何时可以换板', fixed.text)

        # 固定后换板：直接生效，但不改变冻结出处。
        mounted = h.clamp_mount('P-A', capture=1)
        self.assertEqual(mounted.status, 200)
        self.assertIn('id="live-board">P-A<', mounted.raw)
        self.assertIn('与实用板 P-B 不同', mounted.raw)
        self.assertIn('原采样仍按 P-B/B 采用', mounted.raw)

        # 两台分别重开，库与原接收记录保留。
        h.restart_workbench()
        h.restart_clamp()
        from bindery.workbench.http import connect
        with closing(connect(h.rig_db)) as rig_connection:
            rig = Rig(rig_connection)
            self.assertEqual(rig.current_board(), 'P-A')
            cap_before = h.clamp_store().get_capture(1)
            self.assertEqual((cap_before.stage, cap_before.used_board, cap_before.channel,
                              cap_before.adopted_code), ('fixed', 'P-B', 'B', 7))
            channels = rig.read_channels(cap_before.channel_receiver)
            contact = rig.read_contact(cap_before.contact_receiver)
            self.assertEqual((channels.pulse, channels.a, channels.b), (1, 0, 7))
            self.assertEqual((contact.pulse, contact.contact), (1, 1))

        # 复联后凭同一原采样补送。
        sent = h.clamp_send(round_id, action_id, 1)
        self.assertEqual(sent.status, 200)
        self.assertIn('id="capture-delivery-state">已采用<', sent.raw)

        round_page = h.site.request(f'/rounds/{round_id}')
        self.assertEqual(round_page.status, 200)
        self.assertIn('已采用', round_page.text)
        self.assertIn('P-B', round_page.text)
        self.assertIn('B（实取当时接到 L）', round_page.text)
        self.assertIn('issue', round_page.forms)
        status, raw_round = h.wb_raw(f'/rounds/{round_id}')
        self.assertIn('id="clamp-delivery-state">已采用<', raw_round)
        self.assertIn('id="round-clamp-capture">1<', raw_round)
        self.assertIn('id="round-clamp-board">P-B<', raw_round)
        self.assertIn('id="round-clamp-channel">B（实取当时接到 L）</dd>', raw_round)

        slip_page = h.site.submit(round_page.forms['issue'])
        self.assertEqual(slip_page.status, 200)
        self.assertIn('装订方向：南', slip_page.text)
        self.assertIn('第 2 步 · L = 7', slip_page.text)
        status, raw_slip = h.wb_raw(slip_page.links['slip-link'])
        self.assertEqual(status, 200)
        self.assertIn('id="clamp-capture">原采样号 1<', raw_slip)
        self.assertIn('id="clamp-board">P-B<', raw_slip)
        self.assertIn('id="clamp-channel">B<', raw_slip)
        self.assertIn('原始 A=0 · B=7', raw_slip)

        number = slip_page.number('slip-link')
        found = h.site.request(f'/slips/{number}')
        self.assertEqual(found.status, 200)
        with h.site.connection() as connection:
            snapshot = lookup(Desk(connection).history, number)
        self.assertEqual(snapshot.direction, '南')
        self.assertEqual((snapshot.capture_number, snapshot.used_board,
                          snapshot.adopted_channel, snapshot.raw_a, snapshot.raw_b),
                         (1, 'P-B', 'B', 0, 7))
        self.assertEqual([(o.position, o.code) for o in snapshot.observations],
                         [('W', 0), ('L', 7)])

        cap_after = h.clamp_store().get_capture(1)
        self.assertEqual(cap_after.delivery, 'adopted')
        counts = h.site.business_counts()
        self.assertEqual(counts['slips'], 1)
        self.assertEqual(counts['accepted_observations'], 2)

    def test_inflight_swap_records_pulse_board_and_channel(self):
        """另一轮：开始与实取之间换 P-A，按脉冲实装板核对 A/B，正式 L 仍 7。"""
        h = self.h
        sample_id, edition_id = self._south_edition_ids()
        opened = h.open_clamp_round(sample_id, edition_id)
        round_id = opened.number('current-round')
        side_page = h.window_report(opened, 0)
        action_id = h.side_action_id(round_id)

        self.assertEqual(h.clamp_mount('P-B').status, 200)  # 明确从初始板位出发
        started = h.clamp_start(round_id, action_id, 1)
        self.assertEqual(started.status, 200)
        swapped = h.clamp_mount('P-A', capture=1)
        self.assertEqual(swapped.status, 200)
        self.assertIn('id="live-board">P-A<', swapped.raw)

        pulsed = h.pulse(7, 0)
        self.assertIn('脉冲 1', pulsed.text)
        fixed = h.clamp_read(1)
        self.assertEqual(fixed.status, 200)
        self.assertIn('原始 A=7', fixed.raw)
        self.assertIn('原始 B=0', fixed.raw)
        self.assertIn('id="used-board">P-A<', fixed.raw)
        self.assertIn('id="adopted-channel">A → L = 7<', fixed.raw)

        sent = h.clamp_send(round_id, action_id, 1)
        self.assertEqual(sent.status, 200)
        round_page = h.site.request(f'/rounds/{round_id}')
        slip = h.site.submit(round_page.forms['issue'])
        self.assertEqual(slip.status, 200)
        self.assertIn('装订方向：南', slip.text)
        number = slip.number('slip-link')
        with h.site.connection() as connection:
            snapshot = lookup(Desk(connection).history, number)
        self.assertEqual((snapshot.direction, snapshot.capture_number,
                          snapshot.used_board, snapshot.adopted_channel),
                         ('南', 1, 'P-A', 'A'))

    def test_conflicts_409_422_once_rules_and_three_states(self):
        h = self.h
        sample_id, edition_id = self._south_edition_ids()
        document = sample_document()

        # 预置侧不是 L/R 的校样不能开夹台轮（409，且不建轮）。
        bad_proof = json.loads(json.dumps(document['proof']))
        bad_proof['side'] = 'U'
        published_bad = h.site.publish(sample_id, bad_proof)
        self.assertEqual(published_bad.status, 201)
        bad_edition = published_bad.number('proof-link')
        counts_before = h.site.business_counts()
        rejected_open = h.open_clamp_round(sample_id, bad_edition)
        self.assertEqual(rejected_open.status, 409)
        self.assertIn('只支持预置侧为 L 或 R', rejected_open.text)
        self.assertEqual(h.site.business_counts(), counts_before)

        # 正常夹台轮，首窗 0，得到核发 L 动作。
        opened = h.open_clamp_round(sample_id, edition_id)
        r1 = opened.number('current-round')
        side = h.window_report(opened, 0)
        a1 = h.side_action_id(r1)
        self.assertIn('待送', side.text)

        # 夹台轮手填开侧：409，不添正式实见。
        hand = h.site.request('/report', urlencode(
            {'round': r1, 'action': a1, 'code': '7'}).encode('ascii'))
        self.assertEqual(hand.status, 409)
        self.assertIn('不能手填', hand.text)
        self.assertEqual(h.site.business_counts()['accepted_observations'], 1)

        # 采纳原件前领单：409，不出单。
        unpaid = h.site.request('/issue', urlencode({'round': r1}).encode('ascii'))
        self.assertEqual(unpaid.status, 409)
        self.assertEqual(h.site.business_counts()['slips'], 0)

        # 实采并固定 P-B 上的 L=7（A=0 B=7，B 接 L）。
        self.assertEqual(h.clamp_start(r1, a1, 1).status, 200)
        self.assertEqual(h.pulse(7, 0).status, 200)
        self.assertEqual(h.clamp_read(1).status, 200)

        # 同号同参复领：200，不重复布防。
        repeat = h.clamp_start(r1, a1, 1)
        self.assertEqual(repeat.status, 200)
        from bindery.workbench.http import connect
        with closing(connect(h.rig_db)) as rig_connection:
            receiver_count = rig_connection.execute('SELECT count(*) FROM receivers').fetchone()[0]
        self.assertEqual(receiver_count, 2)  # 一路 channels + 一路 contact
        self.assertEqual(len(h.clamp_store().list_captures()), 1)

        # 改参（同号不同动作）、另号重采、串动作、未知号码、格式与板号错误。
        changed_params = h.clamp_doc('/clamp/start', urlencode(
            {'round': r1, 'action': 1, 'capture': 1}).encode('ascii'))
        self.assertEqual(changed_params.status, 409)
        self.assertEqual(h.clamp_start(r1, a1, 2).status, 409)
        self.assertEqual(h.clamp_start(r1, 1, 3).status, 409)
        self.assertEqual(h.clamp_start(999, a1, 4).status, 404)
        self.assertEqual(h.clamp_read(999).status, 404)
        self.assertEqual(h.clamp_mount('P-C').status, 400)
        bad_capture = h.clamp_doc('/clamp/read', urlencode({'capture': 'abc'}).encode('ascii'))
        self.assertEqual(bad_capture.status, 400)

        # 第一轮的合法原件先送交、采纳、领单（此后该样帖无在办轮）。
        sent = h.clamp_send(r1, a1, 1)
        self.assertEqual(sent.status, 200)
        self.assertIn('已采用', sent.text)
        r1_page = h.site.request(f'/rounds/{r1}')
        self.assertIn('已采用', r1_page.text)
        slip = h.site.submit(r1_page.forms['issue'])
        self.assertEqual(slip.status, 200)
        self.assertIn('装订方向：南', slip.text)
        self.assertEqual(h.site.business_counts()['slips'], 1)
        self.assertEqual(h.site.business_counts()['accepted_observations'], 2)

        # 归位读数不相容：另发一张同参校样开第二轮，实采 L=9 -> 422，原采样保留。
        proof2 = json.loads(json.dumps(document['proof']))
        published2 = h.site.publish(sample_id, proof2)
        edition2 = published2.number('proof-link')
        opened2 = h.open_clamp_round(sample_id, edition2)
        self.assertEqual(opened2.status, 200)
        r2 = opened2.number('current-round')
        self.assertNotEqual(r2, r1)
        side2 = h.window_report(opened2, 0)
        a2 = h.side_action_id(r2)
        self.assertEqual(h.clamp_start(r2, a2, 5).status, 200)
        self.assertEqual(h.pulse(9, 0).status, 200)  # 板仍为 P-B：A=0 B=9，B 接 L
        fixed2 = h.clamp_read(5)
        self.assertEqual(fixed2.status, 200)
        self.assertIn('原始 B=9', fixed2.raw)
        rejected = h.clamp_send(r2, a2, 5)
        self.assertEqual(rejected.status, 422)
        self.assertIn('归位读数不相容', rejected.text)
        preserved = h.clamp_doc('/clamp/captures/5')
        self.assertEqual(preserved.status, 200)
        self.assertIn('原始 B=9', preserved.raw)
        self.assertEqual(h.clamp_store().get_capture(5).stage, 'fixed')

        r2_page = h.site.request(f'/rounds/{r2}')
        self.assertIn('待核', r2_page.text)
        self.assertEqual(h.site.request('/issue', urlencode({'round': r2}).encode()).status, 409)
        self.assertEqual(h.site.request('/report', urlencode(
            {'round': r2, 'action': a2, 'code': '9'}).encode()).status, 409)
        # 两轮各只有首窗正式实见，第二轮的不相容开侧未添实见。
        self.assertEqual(h.site.business_counts()['accepted_observations'], 3)
        self.assertEqual(h.site.business_counts()['slips'], 1)

    def test_clamp_first_window_consensus_can_issue_directly(self):
        h = self.h
        sample_id, edition_id = self._south_edition_ids()
        opened = h.open_clamp_round(sample_id, edition_id)
        decided = h.window_report(opened, 4)  # W=4 -> N3/N4 均北
        self.assertEqual(decided.status, 200)
        self.assertIn('装订方向：北', decided.text)
        self.assertIn('issue', decided.forms)
        self.assertNotIn('report', decided.forms)
        status, raw = h.wb_raw(f'/rounds/{opened.number("current-round")}')
        self.assertEqual(status, 200)
        self.assertIn('首窗已定向', raw)
        slip = h.site.submit(decided.forms['issue'])
        self.assertEqual(slip.status, 200)
        self.assertIn('装订方向：北', slip.text)
        _, raw_slip = h.wb_raw(slip.links['slip-link'])
        self.assertNotIn('clamp-capture', raw_slip)

    def test_ordinary_round_north_and_existing_round_keeps_its_type(self):
        h = self.h
        # 普通轮：W=0 后另报 L=0，领北向单，单上没有夹台出处块。
        first = h.site.open_demo()
        side = h.window_report(first, 0)
        self.assertEqual(side.turn, '打开一侧 · L')
        done = h.window_report(side, 0)
        self.assertIn('装订方向：北', done.text)
        slip = h.site.submit(done.forms['issue'])
        self.assertEqual(slip.status, 200)
        self.assertIn('装订方向：北', slip.text)
        status, raw = h.wb_raw(slip.links['slip-link'])
        self.assertEqual(status, 200)
        self.assertNotIn('clamp-capture', raw)

        sample_id, edition_id = h.site.demo_ids()
        # 同一样帖同一校样的已决普通轮被夹台入口复领时，仍按原轮型办理。
        reopened = h.open_clamp_round(sample_id, edition_id)
        self.assertEqual(reopened.status, 200)
        self.assertNotIn('夹台原件状态', reopened.text)
        self.assertIn('装订方向：北', reopened.text)


class ClampPageDemo(unittest.TestCase):
    """运行清单 demo 入口：沿真实页面走完夹台送交到领单。"""

    def test_clamp_south_demo(self):
        h = ClampHarness(self)
        try:
            sample_id, edition_id = h.site.demo_ids()
            opened = h.open_clamp_round(sample_id, edition_id)
            round_id = opened.number('current-round')
            side_page = h.window_report(opened, 0)
            action_id = h.side_action_id(round_id)
            h.clamp_start(round_id, action_id, 1)
            h.pulse(7, 0)
            fixed = h.clamp_read(1)
            self.assertIn('id="used-board">P-B<', fixed.raw)
            h.clamp_mount('P-A', capture=1)
            h.restart_workbench()
            h.restart_clamp()
            sent = h.clamp_send(round_id, action_id, 1)
            self.assertEqual(sent.status, 200)
            round_page = h.site.request(f'/rounds/{round_id}')
            slip = h.site.submit(round_page.forms['issue'])
            self.assertEqual(slip.status, 200)
            number = slip.number('slip-link')
            with h.site.connection() as connection:
                snapshot = lookup(Desk(connection).history, number)
            scenario = {
                'case_id': 'v2.clamp_board_channel',
                'input': {'physical_raw': {'A': 0, 'B': 7}, 'board_at_capture': 'P-B',
                          'wiring': {'P-B': {'A': 'R', 'B': 'L'}}, 'issued_side': 'L'},
                'frozen': {'capture': 1, 'used_board': 'P-B', 'channel': 'B', 'code': 7},
                'post_fix_mount': 'P-A', 'restarted': True,
                'downstream_expected': {'direction': '南',
                                        'observations': [['W', 0], ['L', 7]],
                                        'capture_number': 1, 'used_board': 'P-B',
                                        'adopted_channel': 'B'},
                'downstream_actual': {'direction': snapshot.direction,
                                     'observations': [[o.position, o.code]
                                                      for o in snapshot.observations],
                                     'capture_number': snapshot.capture_number,
                                     'used_board': snapshot.used_board,
                                     'adopted_channel': snapshot.adopted_channel},
            }
            print('POINTWISE_CLAMP_SCENARIO ' + json.dumps(
                scenario, ensure_ascii=False, separators=(',', ':')))
            self.assertEqual(scenario['downstream_actual'], scenario['downstream_expected'])
        finally:
            h.stop_clamp()


if __name__ == '__main__':
    unittest.main(verbosity=2)

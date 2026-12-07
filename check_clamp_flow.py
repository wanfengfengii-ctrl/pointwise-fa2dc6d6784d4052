#!/usr/bin/env python3
"""夹台 -> 验样台 -> 固定单 的真机双进程页面验收。

从仓库根目录用 CLAMP.md 的原命令分别启动两台（各自独立 sqlite 库），
沿实际网页表单办理：开夹台轮、首窗报 0、夹台开始双路采样、台架触发实取、
取回固定、固定后换板、两台重开、复联送交、领单、查单；再补一轮
「开采与实取之间换板」核对实用板/通道。任一检查失败以非零退出。
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from tests.http_fixture import Document, sample_document  # noqa: E402

OPENER = build_opener(ProxyHandler({}))


def free_port() -> int:
    sock = socket.socket()
    try:
        sock.bind(('127.0.0.1', 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def http(url: str, data: bytes | None = None) -> tuple[int, str]:
    request = Request(url, data=data)
    try:
        with OPENER.open(request, timeout=15) as response:
            return response.status, response.read().decode('utf-8')
    except HTTPError as error:
        return error.code, error.read().decode('utf-8')


def page(base: str, path: str, data: bytes | None = None) -> Document:
    status, text = http(base + path, data)
    document = Document(status, text)
    document.raw = text
    return document


def form_body(fields: dict[str, str]) -> bytes:
    return urlencode(fields).encode('ascii')


def grab(document: Document, pattern: str) -> str | None:
    match = re.search(pattern, document.raw, re.S)
    return match.group(1).strip() if match else None


class CheckFailure(AssertionError):
    pass


def check(condition: bool, message: str):
    if not condition:
        raise CheckFailure(message)
    print(f'  ok - {message}', flush=True)


class Topology:
    def __init__(self, root: Path):
        self.root = root
        self.wb_db = root / 'workbench.sqlite3'
        self.cp_db = root / 'clamp.sqlite3'
        self.rig_db = root / 'rig.sqlite3'
        self.wb_port = free_port()
        self.cp_port = free_port()
        self.wb_base = f'http://127.0.0.1:{self.wb_port}'
        self.cp_base = f'http://127.0.0.1:{self.cp_port}'
        self.procs: list[subprocess.Popen] = []
        self.logs: list[Path] = []

    def _spawn(self, name: str, argv: list[str], log_name: str):
        log_path = self.root / log_name
        log_handle = log_path.open('wb')
        env = dict(os.environ)
        env['PYTHONPATH'] = str(ROOT) + os.pathsep + env.get('PYTHONPATH', '')
        process = subprocess.Popen(
            [sys.executable, '-B', *argv], cwd=str(ROOT), env=env,
            stdout=log_handle, stderr=subprocess.STDOUT)
        self.procs.append(process)
        self.logs.append(log_path)
        port = argv[argv.index('--port') + 1] if '--port' in argv else '-'
        print(f'  启动 {name} pid={process.pid} port={port}')

    def start(self):
        self._spawn('验样台', [
            '-m', 'bindery.workbench.http', '--db', str(self.wb_db),
            '--port', str(self.wb_port)], 'workbench.log')
        self._spawn('夹台', [
            '-m', 'bindery.clampbench', '--db', str(self.cp_db), '--rig', str(self.rig_db),
            '--port', str(self.cp_port), '--inspection-url', self.wb_base], 'clamp.log')
        self.wait_ready(self.wb_base, '/', '验样台')
        self.wait_ready(self.cp_base, '/bench', '夹台台架')

    @staticmethod
    def wait_ready(base: str, path: str, name: str, timeout: float = 25.0):
        deadline = time.time() + timeout
        last_error = None
        while time.time() < deadline:
            try:
                status, _ = http(base + path)
                if status == 200:
                    print(f'  {name} 就绪 {base}{path}')
                    return
            except (URLError, OSError) as error:
                last_error = error
            time.sleep(0.25)
        raise RuntimeError(f'{name} 未在 {timeout}s 内就绪：{last_error}')

    def stop(self):
        for process in self.procs:
            if process.poll() is None:
                process.terminate()
        for process in self.procs:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        self.procs.clear()

    def restart(self):
        print('  两台停止并以原库原路径重启 …')
        self.stop()
        self.start()

    def dump_logs(self):
        for log_path in self.logs:
            if log_path.exists():
                print(f'--- {log_path.name} 末尾 ---')
                print(log_path.read_text(encoding='utf-8', errors='replace')[-3000:])


def drive_canonical(topology: Topology, document: dict) -> dict:
    wb, cp = topology.wb_base, topology.cp_base
    print('[A] 原样帖 + 固定校样开夹台轮，首窗 W=0')
    demo = page(wb, '/demo')
    check(demo.status == 200, '验样台 /demo 可打开')
    sample_id = demo.forms['open'].fields['sample']
    edition_id = demo.forms['open'].fields['edition']
    check(sample_id and edition_id, f'普通样例稳定编号 sample={sample_id} edition={edition_id}')

    home = page(wb, '/')
    opened = page(wb, '/clamp/open', form_body(
        {'sample': sample_id, 'edition': edition_id}))
    check(opened.status == 200, 'POST /clamp/open 返回 200')
    check(opened.turn == '看窗 · W', f'首窗照办：{opened.turn!r}')
    round_id = opened.number('current-round')
    check(round_id > 0, f'取得原验样轮号 {round_id}')

    side = page(wb, opened.forms['report'].action,
                form_body(dict(opened.forms['report'].fields, code='0')))
    check(side.status == 200, '首窗手填 W=0 受理')
    check('report' not in side.forms, '夹台轮开侧页不提供手填表单')
    check('待送' in side.text, '验样页显示三态之一：待送')
    action_id = int(grab(side, r'id="clamp-action-id">(\d+)<'))
    position = grab(side, r'id="clamp-side-position">([^<]+)<')
    check(position == 'L', f'核发开侧动作 {action_id} 观察位 {position}')

    print('[B] 夹台开始双路采样；P-B 实采 L=7 R=0（A=0 B=7，B 接 L）')
    clamp_home = page(cp, '/')
    capture_id = int(clamp_home.forms['clamp-start'].fields.get('capture') or '1')
    started = page(cp, '/clamp/start', form_body(
        {'round': str(round_id), 'action': str(action_id), 'capture': str(capture_id)}))
    check(started.status == 200, 'POST /clamp/start 开始双路采样')
    check('已按核发动作开始双路采样' in started.text, '开始页说明已布防')

    bench = page(cp, '/bench')
    pulsed = page(cp, bench.forms['pulse'].action, form_body({'left': '7', 'right': '0'}))
    check(pulsed.status == 200 and '脉冲 1' in pulsed.text, '台架触发一次实取（脉冲 1）')

    fixed = page(cp, '/clamp/read', form_body({'capture': str(capture_id)}))
    check(fixed.status == 200, 'POST /clamp/read 取回并固定原采样')
    check('原始 A=0' in fixed.raw and '原始 B=7' in fixed.raw, '网页显示原始读数 A=0 B=7')
    check(grab(fixed, r'id="used-board">([^<]+)<') == 'P-B', '实用板冻结为 P-B')
    check(grab(fixed, r'id="adopted-channel">([^<]+)<') == 'B → L = 7', '采用通道 B 对应 L=7')
    check(grab(fixed, r'id="live-board">([^<]+)<') == 'P-B', '在用板初始 P-B')
    check('何时可以换板' in fixed.text, '页面说明何时可换板')

    print('[C] 固定后换 P-A，两台重开，复联送回原采样')
    mounted = page(cp, '/clamp/mount', form_body(
        {'board': 'P-A', 'capture': str(capture_id)}))
    check(mounted.status == 200, '固定后换板请求直接办理')
    check(grab(mounted, r'id="live-board">([^<]+)<') == 'P-A', '在用板变为 P-A')
    check('与实用板 P-B 不同' in mounted.raw, '换板状态标明实用板/在用板不同')

    topology.restart()

    sent = page(cp, '/clamp/send', form_body(
        {'round': str(round_id), 'action': str(action_id), 'capture': str(capture_id)}))
    check(sent.status == 200, '重开后 POST /clamp/send 凭原采样号送交成功')
    check(grab(sent, r'id="capture-delivery-state">([^<]+)<') == '已采用', '夹台回包状态：已采用')

    round_page = page(wb, f'/rounds/{round_id}')
    check(round_page.status == 200, '验样页沿用原轮号地址可查')
    check(grab(round_page, r'id="clamp-delivery-state">([^<]+)<') == '已采用', '验样页状态：已采用')
    check(grab(round_page, r'id="round-clamp-capture">([^<]+)<') == str(capture_id), '验样页列原采样号')
    check(grab(round_page, r'id="round-clamp-board">([^<]+)<') == 'P-B', '验样页列实用板 P-B')
    check('issue' in round_page.forms, '已定向并出现领单表单')

    slip = page(wb, round_page.forms['issue'].action, form_body(round_page.forms['issue'].fields))
    check(slip.status == 200, 'POST /issue 领取固定单')
    check('装订方向：南' in slip.text, '装订单方向为南向（未被换板误签北向）')
    check('第 2 步 · L = 7' in slip.text, '单上列正式 L=7')
    check(grab(slip, r'id="clamp-capture">([^<]+)<') == f'原采样号 {capture_id}', '单上列原采样号')
    check(grab(slip, r'id="clamp-board">([^<]+)<') == 'P-B', '单上列实用板 P-B')
    check(grab(slip, r'id="clamp-channel">([^<]+)<') == 'B', '单上列采用通道 B')
    check('原始 A=0 · B=7' in slip.raw, '单上保留台架原始读数出处')

    number = slip.number('slip-link')
    found = page(wb, f'/slips/{number}')
    check(found.status == 200 and '装订方向：南' in found.text, f'按单号 {number} 查回南向固定单')

    # 直接查验样台库，确认重开后快照与出处落库。
    from bindery.slips.lookup import lookup
    from bindery.workbench.desk import Desk
    from bindery.workbench.http import connect
    with connect(topology.wb_db) as connection:
        snapshot = lookup(Desk(connection).history, number)
    check((snapshot.direction, snapshot.capture_number, snapshot.used_board,
           snapshot.adopted_channel) == ('南', capture_id, 'P-B', 'B'),
          '落库快照：南 / 原采样号 / P-B / 通道 B')
    return {'round': round_id, 'action': action_id, 'capture': capture_id,
            'slip': number, 'snapshot': snapshot}


def drive_inflight_swap(topology: Topology, document: dict) -> dict:
    wb, cp = topology.wb_base, topology.cp_base
    print('[D] 另一轮：开采与实取之间换板，按脉冲实装板取路')
    sample_id = page(wb, '/demo').forms['open'].fields['sample']
    published = page(wb, '/publish', form_body(
        {'sample': sample_id,
         'proof': json.dumps(document['proof'], ensure_ascii=False)}))
    check(published.status == 201, '为同一样帖另发固定校样版')
    edition2 = published.number('proof-link')

    opened = page(wb, '/clamp/open', form_body({'sample': sample_id, 'edition': str(edition2)}))
    check(opened.status == 200, '第二轮夹台开轮 200')
    round2 = opened.number('current-round')
    side = page(wb, opened.forms['report'].action,
                form_body(dict(opened.forms['report'].fields, code='0')))
    action2 = int(grab(side, r'id="clamp-action-id">(\d+)<'))

    check(page(cp, '/clamp/mount', form_body({'board': 'P-B'})).status == 200,
          '开始前把台架置回 P-B')
    started = page(cp, '/clamp/start', form_body(
        {'round': str(round2), 'action': str(action2), 'capture': '2'}))
    check(started.status == 200, '第二轮开始双路采样（capture=2）')
    swapped = page(cp, '/clamp/mount', form_body({'board': 'P-A', 'capture': '2'}))
    check(swapped.status == 200 and grab(swapped, r'id="live-board">([^<]+)<') == 'P-A',
          '在途请求换至 P-A 且台架已实装')

    bench = page(cp, '/bench')
    pulsed = page(cp, bench.forms['pulse'].action, form_body({'left': '7', 'right': '0'}))
    check(pulsed.status == 200, '在 P-A 上触发实取 L=7 R=0')
    fixed = page(cp, '/clamp/read', form_body({'capture': '2'}))
    check('原始 A=7' in fixed.raw and '原始 B=0' in fixed.raw, '按实装板核对原始 A=7 B=0')
    check(grab(fixed, r'id="used-board">([^<]+)<') == 'P-A', '实用板以脉冲触点记录为 P-A')
    check(grab(fixed, r'id="adopted-channel">([^<]+)<') == 'A → L = 7', 'P-A 上 L 接 A，正式 L=7')

    sent = page(cp, '/clamp/send', form_body(
        {'round': str(round2), 'action': str(action2), 'capture': '2'}))
    check(sent.status == 200, '第二轮原采样送交成功')
    round_page = page(wb, f'/rounds/{round2}')
    slip = page(wb, round_page.forms['issue'].action, form_body(round_page.forms['issue'].fields))
    check(slip.status == 200 and '装订方向：南' in slip.text,
          '在途换板轮仍签南向')
    check(grab(slip, r'id="clamp-board">([^<]+)<') == 'P-A'
          and grab(slip, r'id="clamp-channel">([^<]+)<') == 'A',
          '单上出处为 P-A / 通道 A')
    number = slip.number('slip-link')
    from bindery.slips.lookup import lookup
    from bindery.workbench.desk import Desk
    from bindery.workbench.http import connect
    with connect(topology.wb_db) as connection:
        snapshot = lookup(Desk(connection).history, number)
    check((snapshot.direction, snapshot.used_board, snapshot.adopted_channel) == ('南', 'P-A', 'A'),
          '落库快照：南 / P-A / A')
    return {'round': round2, 'action': action2, 'capture': 2, 'slip': number}


def drive_negative_checks(topology: Topology):
    cp, wb = topology.cp_base, topology.wb_base
    print('[E] 号码与参数错误的状态码')
    check(page(cp, '/clamp/captures/999').status == 404, '未知原采样查页 404')
    check(page(cp, '/clamp/read', form_body({'capture': '999'})).status == 404,
          '未知采样读取 404')
    check(page(cp, '/clamp/mount', form_body({'board': 'P-C'})).status == 400,
          '未知接线板 400')
    check(page(cp, '/clamp/read', form_body({'capture': 'abc'})).status == 400,
          '采样号格式错误 400')
    check(page(cp, '/clamp/start', form_body(
        {'round': '999', 'action': '1', 'capture': '9'})).status == 404,
        '归属欠证：未知验样轮开始采样 404')
    # 验样台 JSON 归属接口对非夹台/错动作返回 409 的路径由单元测试覆盖；
    # 这里确认只读轮况接口可用。
    status, _ = http(wb + '/api/clamp/rounds/1')
    check(status == 200, '夹台归属核验接口 GET /api/clamp/rounds/1 = 200')


def main() -> int:
    document = sample_document()
    with tempfile.TemporaryDirectory(prefix='clamp-flow-') as directory:
        topology = Topology(Path(directory))
        try:
            topology.start()
            canonical = drive_canonical(topology, document)
            inflight = drive_inflight_swap(topology, document)
            drive_negative_checks(topology)
            summary = {
                'case_id': 'v2.clamp_two_machine_flow',
                'canonical': {k: (v if not hasattr(v, '__dataclass_fields__') else
                                  {'direction': v.direction, 'observations':
                                   [[o.position, o.code] for o in v.observations],
                                   'capture_number': v.capture_number,
                                   'used_board': v.used_board,
                                   'adopted_channel': v.adopted_channel})
                              for k, v in canonical.items()},
                'inflight': inflight,
                'result': 'PASS',
            }
            print('POINTWISE_CLAMP_FLOW ' + json.dumps(summary, ensure_ascii=False,
                                                       separators=(',', ':')))
            print('CLAMP FLOW CHECK PASS')
            return 0
        except Exception:
            traceback.print_exc()
            topology.dump_logs()
            print('CLAMP FLOW CHECK FAIL')
            return 1
        finally:
            topology.stop()


if __name__ == '__main__':
    raise SystemExit(main())

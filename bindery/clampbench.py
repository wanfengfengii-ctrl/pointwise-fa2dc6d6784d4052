import argparse
from contextlib import closing, contextmanager
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from bindery.clamp.pages import capture_page, clamp_home_page
from bindery.clamp.service import ClampWorkflow
from bindery.clamp.store import ClampStore
from bindery.clamp.upstream import InspectionClient
from bindery.clamp.wiring import BOARDS
from bindery.workbench.http import CSS_PATH, RequestError, WorkbenchHandler, connect
from bindery.workbench.report_form import field_value, positive_id
from bindery.workbench.status_page import html_text, notice, page


@dataclass(frozen=True)
class Channels:
    pulse: int
    a: int
    b: int


@dataclass(frozen=True)
class BoardSignal:
    pulse: int
    contact: int


class Rig:
    """Local test appliance, with independent channel and contact receivers."""

    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.executescript('''
            CREATE TABLE IF NOT EXISTS rig (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                board TEXT NOT NULL CHECK (board IN ('P-A', 'P-B')),
                pulse INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO rig VALUES (1, 'P-B', 0);
            CREATE TABLE IF NOT EXISTS receivers (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL CHECK (kind IN ('channels', 'contact')),
                pulse INTEGER,
                a TEXT,
                b TEXT,
                contact INTEGER
            );
        ''')

    def current_board(self):
        return self.connection.execute('SELECT board FROM rig WHERE singleton = 1').fetchone()[0]

    def mount(self, board):
        if board not in BOARDS:
            raise ValueError('未知接线板')
        self.connection.execute('UPDATE rig SET board = ? WHERE singleton = 1', (board,))

    def arm_channels(self):
        return self._arm('channels')

    def arm_contact(self):
        return self._arm('contact')

    def _arm(self, kind):
        return self.connection.execute('INSERT INTO receivers (kind) VALUES (?)', (kind,)).lastrowid

    def _receiver(self, number, kind):
        row = self.connection.execute('''
            SELECT pulse, a, b, contact FROM receivers WHERE id = ? AND kind = ?
        ''', (number, kind)).fetchone()
        if row is None:
            raise KeyError('未找到该路接收器')
        return row

    def read_channels(self, number):
        pulse, a, b, _ = self._receiver(number, 'channels')
        return None if pulse is None else Channels(pulse, int(a), int(b))

    def read_contact(self, number):
        pulse, _, _, contact = self._receiver(number, 'contact')
        return None if pulse is None else BoardSignal(pulse, contact)

    @contextmanager
    def _device_write(self):
        self.connection.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.connection.commit()
        except BaseException:
            self.connection.rollback()
            raise

    def emit(self, left, right):
        if type(left) is not int or type(right) is not int:
            raise ValueError('测试样帖的两处实读须为整数')
        with self._device_write():
            board, last = self.connection.execute('SELECT board, pulse FROM rig WHERE singleton = 1').fetchone()
            pulse = last + 1
            a, b = (left, right) if board == 'P-A' else (right, left)
            self.connection.execute('UPDATE rig SET pulse = ? WHERE singleton = 1', (pulse,))
            self.connection.execute('''
                UPDATE receivers SET pulse = ?, a = ?, b = ?
                WHERE kind = 'channels' AND pulse IS NULL
            ''', (pulse, str(a), str(b)))
            self.connection.execute('''
                UPDATE receivers SET pulse = ?, contact = ?
                WHERE kind = 'contact' AND pulse IS NULL
            ''', (pulse, BOARDS.index(board)))
        return pulse


def bench_page(rig, message=None):
    return page('夹台试件台架', notice(message) + f'''
<p><a href="/">返回夹台操作台</a></p>
<p>当前实装板 <strong id="bench-board">{html_text(rig.current_board())}</strong></p>
<form id="pulse" method="post" action="/bench/pulse">
<label for="left">试件 L</label><input id="left" name="left" required>
<label for="right">试件 R</label><input id="right" name="right" required>
<button>触发一次实取</button></form>''')


class ClampHandler(WorkbenchHandler):
    def do_GET(self):
        self._serve()

    def do_POST(self):
        self._serve()

    def _serve(self):
        try:
            url = urlsplit(self.path)
            if url.scheme or url.netloc:
                raise RequestError(400, '请求须使用本机夹台路径')
            if self.command == 'GET' and url.path == '/workbench.css':
                self._send(200, CSS_PATH.read_bytes(), 'text/css; charset=utf-8')
                return
            with closing(connect(self.server.db_path)) as biz_connection, \
                    closing(connect(self.server.rig_path)) as rig_connection:
                store = ClampStore(biz_connection)
                rig = Rig(rig_connection)
                workflow = ClampWorkflow(store, rig,
                                         InspectionClient(self.server.inspection_url))
                status, body = self.route(store, rig, workflow, url)
        except RequestError as error:
            status, body = error.status, self._error('请求有误', error)
        except (ValueError, KeyError) as error:
            status = 404 if isinstance(error, KeyError) else 400
            body = self._error('夹台请求有误', error)
        self._send(status, body.encode('utf-8'), 'text/html; charset=utf-8')

    def route(self, store: ClampStore, rig: Rig, workflow: ClampWorkflow, url) -> tuple[int, str]:
        path = url.path
        if self.command == 'GET' and path in ('/', '/clamp'):
            return 200, clamp_home_page(store, rig)
        if self.command == 'GET' and path == '/bench':
            return 200, bench_page(rig)
        if self.command == 'POST' and path == '/bench/pulse':
            fields = self._form()
            pulse = rig.emit(int(field_value(fields, 'left')), int(field_value(fields, 'right')))
            return 200, bench_page(rig, f'已实取，台架脉冲 {pulse}')

        parts = path.split('/')
        if self.command == 'GET' and len(parts) == 4 and parts[1] == 'clamp' and parts[2] == 'captures':
            capture_id = positive_id(parts[3])
            cap = store.get_capture(capture_id)
            return 200, capture_page(store, rig, self.server.inspection_url, cap)

        if self.command != 'POST':
            raise RequestError(404, '没有这个夹台入口')
        fields = self._form()

        if path == '/clamp/start':
            round_id = positive_id(field_value(fields, 'round'))
            action_id = positive_id(field_value(fields, 'action'))
            capture_id = positive_id(field_value(fields, 'capture'))
            cap = workflow.start(round_id, action_id, capture_id)
            return 200, capture_page(store, rig, self.server.inspection_url, cap,
                                     '已按核发动作开始双路采样；请在试件台架触发实取。')

        if path == '/clamp/mount':
            board = field_value(fields, 'board')
            raw_capture = fields.get('capture', [''])[0]
            capture_id = positive_id(raw_capture) if raw_capture.strip() else None
            event = workflow.mount(board, capture_id)
            if capture_id is not None:
                cap = store.get_capture(capture_id)
                return 200, capture_page(
                    store, rig, self.server.inspection_url, cap,
                    f'换板请求已办理：台架实装 {event.board}（事件 {event.id}）。')
            return 200, clamp_home_page(store, rig, f'换板请求已办理：台架实装 {event.board}。')

        if path == '/clamp/read':
            capture_id = positive_id(field_value(fields, 'capture'))
            cap = workflow.read(capture_id)
            return 200, capture_page(
                store, rig, self.server.inspection_url, cap,
                f'原采样 {cap.id} 已取回并固定：实用板 {cap.used_board}，'
                f'通道 {cap.channel}，{cap.position}={cap.adopted_code}。')

        if path == '/clamp/send':
            round_id = positive_id(field_value(fields, 'round'))
            action_id = positive_id(field_value(fields, 'action'))
            capture_id = positive_id(field_value(fields, 'capture'))
            status, cap, message = workflow.send(round_id, action_id, capture_id)
            return status, capture_page(store, rig, self.server.inspection_url, cap, message)

        raise RequestError(404, '没有这个夹台入口')


class ClampServer(ThreadingHTTPServer):
    def __init__(self, address, db_path, rig_path, inspection_url):
        if Path(db_path).resolve() == Path(rig_path).resolve():
            raise ValueError('夹台业务库须与台架库分开')
        self.db_path = db_path
        self.rig_path = rig_path
        self.inspection_url = inspection_url
        with closing(connect(rig_path)) as connection:
            Rig(connection).initialize()
        with closing(connect(db_path)) as connection:
            ClampStore(connection).initialize()
        super().__init__(address, ClampHandler)


def main():
    parser = argparse.ArgumentParser(description='启动本机夹台')
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--rig', required=True, type=Path)
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--inspection-url', default='http://127.0.0.1:8765')
    args = parser.parse_args()
    with ClampServer(('127.0.0.1', args.port), args.db, args.rig, args.inspection_url) as server:
        print(f'夹台：http://127.0.0.1:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()

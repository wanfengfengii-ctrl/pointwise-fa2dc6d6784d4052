import argparse
import json
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from bindery.inspection.clamp_adoption import AdoptionError, adopt_capture, round_json
from bindery.inspection.sessions import ClampProofUnsupported, EditionMismatch
from bindery.sheets.importing import register
from bindery.sheets.samples import ensure_demo_sample
from bindery.slips.issuing import UnresolvedInspection
from bindery.workbench import desk as pages
from bindery.workbench.report_form import field_value, positive_id
from bindery.workbench.status_page import html_text, page


ROOT = Path(__file__).resolve().parents[2]
DEMO_PATH = ROOT / 'data' / 'ordinary.json'
CSS_PATH = ROOT / 'assets' / 'workbench.css'
MAX_FORM_BYTES = 256 * 1024


def connect(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, isolation_level=None, timeout=10)
    connection.execute('PRAGMA foreign_keys = ON')
    return connection


def install_demo(desk: pages.Desk, document: dict):
    with desk.inspections.transaction():
        demo = ensure_demo_sample(desk.registry, document)
        edition = desk.editions.ensure_demo_edition(demo.sample.id, demo.key, document['proof'])
    return demo.sample, edition


class RequestError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class WorkbenchServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], db_path: str | Path, *, demo_document=None):
        self.db_path = db_path
        if demo_document is None:
            demo_document = json.loads(DEMO_PATH.read_text(encoding='utf-8'))
        with closing(connect(db_path)) as connection:
            desk = pages.Desk(connection)
            desk.initialize()
            self.demo = install_demo(desk, demo_document)
        super().__init__(address, WorkbenchHandler)


class WorkbenchHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._dispatch(self._get)

    def do_POST(self):
        self._dispatch(self._post)

    def _dispatch(self, route):
        try:
            url = urlsplit(self.path)
            if url.scheme or url.netloc:
                raise RequestError(400, '请求须使用本机工作台路径')
            if self.command == 'GET' and url.path == '/workbench.css':
                self._send(200, CSS_PATH.read_bytes(), 'text/css; charset=utf-8')
                return
            if url.path.startswith('/api/clamp/'):
                self._dispatch_clamp_api(url)
                return
            with closing(connect(self.server.db_path)) as connection:
                status, body = route(pages.Desk(connection), url)
        except RequestError as error:
            status, body = error.status, self._error('请求有误', error)
        except (EditionMismatch, UnresolvedInspection, ClampProofUnsupported) as error:
            status, body = 409, self._error('当前无法办理', error)
        except KeyError as error:
            status, body = 404, self._error('未找到', error.args[0])
        except ValueError as error:
            status, body = 400, self._error('输入有误', error)
        self._send(status, body.encode('utf-8'), 'text/html; charset=utf-8')

    def _send_json(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self._send(status, body, 'application/json; charset=utf-8')

    def _read_json_body(self) -> dict:
        lengths = self.headers.get_all('Content-Length') or []
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
            raise RequestError(400, 'JSON 请求长度无效')
        size = int(lengths[0])
        if len(lengths[0]) > 10 or size > MAX_FORM_BYTES:
            raise RequestError(413, '请求内容过长')
        data = self.rfile.read(size)
        if len(data) != size:
            raise RequestError(400, 'JSON 请求内容不完整')
        try:
            payload = json.loads(data.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise RequestError(400, '送交内容须为 JSON') from error
        if not isinstance(payload, dict):
            raise RequestError(400, '送交内容须为 JSON 对象')
        return payload

    def _dispatch_clamp_api(self, url):
        path = url.path
        try:
            with closing(connect(self.server.db_path)) as connection:
                desk = pages.Desk(connection)
                parts = path.split('/')
                if self.command == 'GET' and len(parts) == 5 \
                        and parts[1] == 'api' and parts[2] == 'clamp' and parts[3] == 'rounds':
                    round_id = positive_id(parts[4])
                    self._send_json(200, round_json(desk.inspections, round_id))
                    return
                if self.command == 'POST' and path == '/api/clamp/adopt':
                    payload = self._read_json_body()
                    result = adopt_capture(desk.inspections, desk.editions,
                                           desk.clamp_links, payload)
                    self._send_json(200, result)
                    return
                raise RequestError(404, '没有这个夹台接口')
        except RequestError as error:
            self._send_json(error.status, {'error': str(error)})
        except AdoptionError as error:
            self._send_json(error.status, {'error': str(error)})
        except KeyError as error:
            self._send_json(404, {'error': error.args[0]})
        except ValueError as error:
            self._send_json(400, {'error': str(error)})

    @staticmethod
    def _error(title: str, message: object) -> str:
        return page(title, f'<p>{html_text(message)}</p><p><a href="/">返回办理台</a></p>')

    def _send(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _get(self, desk: pages.Desk, url) -> tuple[int, str]:
        path = url.path
        if path == '/':
            return 200, pages.home_page()
        if path == '/demo':
            return 200, pages.demo_page(*self.server.demo)
        if path == '/lookup':
            query = parse_qs(url.query, keep_blank_values=True, max_num_fields=24)
            return 200, pages.lookup_page(desk, positive_id(field_value(query, 'number')))
        entries = {
            'samples': lambda number: pages.sample_page(desk.registry.get(number)),
            'proofs': lambda number: pages.proof_page(desk.editions.get(number)),
            'rounds': lambda number: pages.round_page(desk, number),
            'observations': lambda number: pages.observation_page(desk, number),
            'slips': lambda number: pages.lookup_page(desk, number),
        }
        parts = path.split('/')
        if len(parts) == 3 and parts[1] in entries:
            return 200, entries[parts[1]](positive_id(parts[2]))
        raise RequestError(404, '没有这个工作台入口')

    def _form(self) -> dict[str, list[str]]:
        if self.headers.get_content_type() != 'application/x-www-form-urlencoded':
            raise RequestError(415, '请使用工作台表单提交')
        lengths = self.headers.get_all('Content-Length') or []
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
            raise RequestError(400, '表单长度无效')
        if len(lengths[0]) > 10 or int(lengths[0]) > MAX_FORM_BYTES:
            raise RequestError(413, '表单内容过长')
        size = int(lengths[0])
        data = self.rfile.read(size)
        if len(data) != size:
            raise RequestError(400, '表单内容不完整')
        return parse_qs(data.decode('utf-8'), keep_blank_values=True, max_num_fields=24,
                        errors='strict')

    def _post(self, desk: pages.Desk, url) -> tuple[int, str]:
        path = url.path
        if path not in ('/register', '/publish', '/open', '/report', '/issue', '/clamp/open'):
            raise RequestError(404, '没有这个表单入口')
        fields = self._form()
        if path == '/report':
            return pages.report(desk, fields)
        if path == '/register':
            record = register(desk.registry, json.loads(field_value(fields, 'sheet')))
            return 201, pages.sample_page(record)
        if path == '/issue':
            return 200, pages.issue_page(desk, positive_id(field_value(fields, 'round')))
        sample_id = positive_id(field_value(fields, 'sample'))
        if path == '/publish':
            configuration = json.loads(field_value(fields, 'proof'))
            return 201, pages.proof_page(desk.editions.publish(sample_id, configuration))
        edition_id = positive_id(field_value(fields, 'edition'))
        if path == '/clamp/open':
            return 200, pages.open_clamp(desk, sample_id, edition_id)
        return 200, pages.open(desk, sample_id, edition_id)


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description='启动社区书艺工坊本机验样台')
    parser.add_argument('--db', required=True, type=Path, help='SQLite 数据库文件')
    parser.add_argument('--port', type=int, default=8765, help='本机监听端口')
    args = parser.parse_args(argv)
    with WorkbenchServer(('127.0.0.1', args.port), args.db) as server:
        host, port = server.server_address
        print(f'折帖验样台：http://{host}:{port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()

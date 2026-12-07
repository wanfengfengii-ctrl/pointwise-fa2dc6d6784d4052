import json
import tempfile
from contextlib import closing
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from bindery.workbench.desk import Desk
from bindery.workbench.http import DEMO_PATH, WorkbenchServer, connect


def sample_document() -> dict:
    return json.loads(DEMO_PATH.read_text(encoding='utf-8'))


@dataclass
class Form:
    action: str
    method: str
    fields: dict[str, str] = field(default_factory=dict)


class Document(HTMLParser):
    def __init__(self, status: int, source: str):
        super().__init__(convert_charrefs=True)
        self.status = status
        self.forms: dict[str, Form] = {}
        self.links: dict[str, str] = {}
        self.chunks = []
        self._form = None
        self._textarea = None
        self._in_turn = False
        self.turn = ''
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'form':
            self._form = Form(attrs['action'], attrs.get('method', 'get').lower())
            self.forms[attrs['id']] = self._form
        elif tag == 'input' and self._form is not None and 'name' in attrs:
            self._form.fields[attrs['name']] = attrs.get('value', '')
        elif tag == 'textarea' and self._form is not None:
            self._textarea = attrs['name']
            self._form.fields[self._textarea] = ''
        elif tag == 'a' and 'id' in attrs:
            self.links[attrs['id']] = attrs['href']
        elif tag == 'h2' and attrs.get('id') == 'turn':
            self._in_turn = True

    def handle_endtag(self, tag):
        if tag == 'form':
            self._form = None
        elif tag == 'textarea':
            self._textarea = None
        elif tag == 'h2':
            self._in_turn = False

    def handle_data(self, data):
        if self._textarea is not None:
            self._form.fields[self._textarea] += data
        if self._in_turn:
            self.turn += data
        if data.strip():
            self.chunks.append(data.strip())

    @property
    def text(self) -> str:
        return ' '.join(self.chunks)

    def number(self, link_id: str) -> int:
        return int(self.links[link_id].rsplit('/', 1)[1])


class LiveDesk:
    def __init__(self, case):
        directory = tempfile.TemporaryDirectory()
        case.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / 'workbench.sqlite3'
        self.case = case
        self.server = None
        self.thread = None
        case.addCleanup(self.stop)
        self.start()

    def start(self):
        self.server = WorkbenchServer(('127.0.0.1', 0), self.db)
        host, port = self.server.server_address
        self.base = f'http://{host}:{port}'
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()

    def stop(self):
        if self.server is None:
            return
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.case.assertFalse(self.thread.is_alive())
        self.server = self.thread = None

    def restart(self):
        self.stop()
        self.start()

    def connection(self):
        return closing(connect(self.db))

    def request(self, path: str, data: bytes | None = None) -> Document:
        self.case.assertTrue(path.startswith('/') and not path.startswith('//'))
        opener = build_opener(ProxyHandler({}))
        request = Request(self.base + path, data=data)
        try:
            response = opener.open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            return Document(response.status, response.read().decode('utf-8'))

    def submit(self, form: Form, **updates) -> Document:
        self.case.assertTrue(set(updates) <= set(form.fields))
        fields = form.fields | updates
        encoded = urlencode(fields)
        if form.method == 'get':
            return self.request(f'{form.action}?{encoded}')
        self.case.assertEqual(form.method, 'post')
        return self.request(form.action, encoded.encode('ascii'))

    def open_demo(self) -> Document:
        entry = self.request('/demo')
        self.case.assertEqual(entry.status, 200)
        return self.submit(entry.forms['open'])

    def register(self, sheet: dict) -> Document:
        return self.submit(self.request('/').forms['register'], sheet=json.dumps(sheet, ensure_ascii=False))

    def publish(self, sample: int, proof: dict) -> Document:
        return self.submit(self.request('/').forms['publish'], sample=sample,
                           proof=json.dumps(proof, ensure_ascii=False))

    def open_proof(self, proof: dict) -> Document:
        record = self.register(sample_document()['sheet'])
        self.case.assertEqual(record.status, 201)
        published = self.publish(record.number('sample-link'), proof)
        self.case.assertEqual(published.status, 201)
        return self.submit(published.forms['open'])

    def demo_ids(self) -> tuple[int, int]:
        fields = self.request('/demo').forms['open'].fields
        return int(fields['sample']), int(fields['edition'])

    def read_round(self, round_id: int):
        from bindery.inspection.sessions import get_round
        with self.connection() as connection:
            return get_round(Desk(connection).inspections, round_id)

    def business_counts(self):
        tables = ('samples', 'proof_editions', 'inspection_rounds', 'issued_actions',
                  'accepted_observations', 'slips', 'slip_claims')
        with self.connection() as connection:
            return {name: connection.execute(f'SELECT count(*) FROM {name}').fetchone()[0]
                    for name in tables}

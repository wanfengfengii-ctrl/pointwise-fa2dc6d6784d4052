import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from bindery.clampbench import BoardSignal, Channels, ClampServer, Rig
from bindery.workbench.http import connect
from tests.http_fixture import Document


@contextmanager
def running_clamp(root):
    with ClampServer(('127.0.0.1', 0), root / 'clamp.sqlite3', root / 'rig.sqlite3',
                     'http://127.0.0.1:8765') as server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        worker.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            worker.join(timeout=5)
            if worker.is_alive():
                raise RuntimeError('夹台未结束')


class ClampFixtureTests(unittest.TestCase):
    def test_independent_receivers_across_board_change(self):
        opener = build_opener(ProxyHandler({}))

        def expose(base, left, right):
            with opener.open(base + '/bench', timeout=5) as reply:
                document = Document(reply.status, reply.read().decode('utf-8'))
            form = document.forms['pulse']
            self.assertEqual(form.method, 'post')
            body = urlencode(dict(form.fields, left=left, right=right)).encode('ascii')
            with opener.open(base + form.action, data=body, timeout=5) as reply:
                self.assertEqual(reply.status, 200)
                return Document(reply.status, reply.read().decode('utf-8')).text

        with TemporaryDirectory() as directory:
            root = Path(directory)
            rig_db = root / 'rig.sqlite3'
            with running_clamp(root) as base:
                with closing(connect(rig_db)) as db:
                    rig = Rig(db)
                    early = rig.arm_channels()
                    self.assertIsNone(rig.read_channels(early))
                    self.assertIn('脉冲 1', expose(base, 7, 0))
                    self.assertEqual(rig.read_channels(early), Channels(1, 0, 7))
                    contact = rig.arm_contact()
                    late = rig.arm_channels()
                    rig.mount('P-A')
                    self.assertIn('脉冲 2', expose(base, 7, 0))
                    self.assertEqual(rig.read_channels(late), Channels(2, 7, 0))
                    self.assertEqual(rig.read_contact(contact), BoardSignal(2, 0))
            with running_clamp(root) as base:
                with opener.open(base + '/bench', timeout=5) as reply:
                    self.assertIn('P-A', reply.read().decode('utf-8'))
                with closing(connect(rig_db)) as db:
                    rig = Rig(db)
                    self.assertEqual(rig.read_channels(early), Channels(1, 0, 7))
                    self.assertEqual(rig.read_contact(contact), BoardSignal(2, 0))
        print('原始接收记录：脉冲 1 A=0 B=7；脉冲 2 A=7 B=0、触点 0')


if __name__ == '__main__':
    unittest.main(verbosity=2)

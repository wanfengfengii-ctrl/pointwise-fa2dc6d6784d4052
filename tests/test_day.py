import json
import unittest

from bindery.slips.lookup import lookup
from bindery.workbench.desk import Desk
from tests.http_fixture import LiveDesk, sample_document


class DayTests(unittest.TestCase):
    def test_shift(self):
        site = LiveDesk(self)
        document = sample_document()
        receipt = site.register(document['sheet'])
        self.assertEqual(receipt.status, 201)
        sample_id = receipt.number('sample-link')
        proof = site.publish(sample_id, document['proof'])
        self.assertEqual(proof.status, 201)
        edition_id = proof.number('proof-link')
        with site.connection() as connection:
            edition = Desk(connection).editions.get(edition_id)
        actual_window = [condition.expected['W'] for condition in edition.conditions]
        expected_window = [0, 0, 4, 4]
        self.assertEqual(actual_window, expected_window)
        signed_sample = {'W': 0, 'L': 7}
        first = site.submit(proof.forms['open'])
        self.assertEqual(first.status, 200)
        self.assertEqual(first.turn, '看窗 · W')
        side = site.submit(first.forms['report'], code=signed_sample[first.turn.rsplit(' ', 1)[1]])
        self.assertEqual(side.status, 200)
        self.assertEqual(side.turn, '打开一侧 · L')
        ready = site.submit(side.forms['report'], code=signed_sample[side.turn.rsplit(' ', 1)[1]])
        self.assertEqual(ready.status, 200)
        self.assertNotIn('report', ready.forms)
        claimed = site.submit(ready.forms['issue'])
        self.assertEqual(claimed.status, 200)
        number = claimed.number('slip-link')
        found = site.request(claimed.links['slip-link'])
        self.assertEqual(found.status, 200)
        self.assertIn('装订方向：南', found.text)
        self.assertIn('第 1 步 · W = 0', found.text)
        self.assertIn('第 2 步 · L = 7', found.text)
        with site.connection() as connection:
            snapshot = lookup(Desk(connection).history, number)
        self.assertEqual((snapshot.sample_id, snapshot.edition_id, snapshot.batch),
                         (sample_id, edition_id, '早班-01'))
        downstream = {'direction': snapshot.direction,
                      'observations': [[o.position, o.code] for o in snapshot.observations]}
        expected_slip = {'direction': '南', 'observations': [['W', 0], ['L', 7]]}
        self.assertEqual(downstream, expected_slip)
        scenario = {
            'case_id': 'v1.fold_projection',
            'input': {'sample': '普通夹持样帖', 'width_mm': 80, 'height_mm': 60,
                      'first_fold_x_mm': 40, 'physical_readings': signed_sample},
            'expected': {'W': expected_window}, 'actual': {'W': actual_window},
            'downstream_expected': expected_slip, 'downstream_actual': downstream,
            'code_paths': ['bindery/proofs/folding.py', 'bindery/proofs/visibility.py',
                           'bindery/proofs/windows.py', 'bindery/inspection/observations.py',
                           'bindery/workbench/turn_page.py', 'bindery/slips/issuing.py'],
            'oracle': '按折面手算 W。N1 读翻上来的 (66,10) 反面，N2 读未动的 (14,10) 正面。'
                      'N3、N4 再沿 y=30 翻转，分别露出 (14,50) 反面与 (66,50) 正面。'
                      '手查 W=0 留下 N1、N2，L=7 只与南向 N2 相容。',
        }
        print('POINTWISE_SCENARIO ' + json.dumps(scenario, ensure_ascii=False, separators=(',', ':')))


if __name__ == '__main__':
    unittest.main()

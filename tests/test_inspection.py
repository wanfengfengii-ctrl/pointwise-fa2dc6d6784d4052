import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

from bindery.inspection.candidates import compatible_conditions
from bindery.inspection.observations import get_observation
from bindery.workbench.desk import Desk
from tests.http_fixture import LiveDesk, sample_document


class InspectionTests(unittest.TestCase):
    def setUp(self):
        self.site = LiveDesk(self)

    def test_wrong_edition_owner_is_rejected_before_opening(self):
        _, edition = self.site.demo_ids()
        document = sample_document()
        other = self.site.register(document['sheet']).number('sample-link')
        form = self.site.request('/').forms['open']
        counts = self.site.business_counts()
        mismatch = self.site.submit(form, sample=other, edition=edition)
        self.assertEqual(mismatch.status, 409)
        self.assertIn('该校样不属于请求的样帖', mismatch.text)
        self.assertNotIn('report', mismatch.forms)
        self.assertEqual(self.site.business_counts(), counts)
        valid = self.site.publish(other, document['proof'])
        self.assertEqual(self.site.submit(valid.forms['open']).turn, '看窗 · W')

    def test_actual_form_stale_and_side_once(self):
        first = self.site.open_demo()
        self.assertEqual(first.status, 200)
        self.assertEqual(first.turn, '看窗 · W')
        first_form = first.forms['report']
        side = self.site.submit(first_form, code='0')
        self.assertEqual(side.status, 200)
        self.assertEqual(side.turn, '打开一侧 · L')
        self.assertIn('L 的实见报码', side.text)
        self.assertNotIn('issue', side.forms)
        round_id = side.number('current-round')
        pending = self.site.read_round(round_id)
        side_form = side.forms['report']
        self.assertEqual(pending.state, 'side')
        self.assertEqual(pending.current_action.id, int(side_form.fields['action']))
        self.assertEqual((pending.current_action.position, pending.current_action.step), ('L', 2))
        self.assertEqual([(o.position, o.code) for o in pending.observations], [('W', 0)])
        counts = self.site.business_counts()
        for code in ('0', '4'):
            stale = self.site.submit(first_form, code=code)
            self.assertEqual(stale.status, 409)
            self.assertIn('复领当前操作页', stale.text)
            self.assertNotIn('report', stale.forms)
            self.assertEqual(self.site.read_round(round_id), pending)
        self.assertEqual(self.site.business_counts(), counts)
        reopened = self.site.request(stale.links['current-round'])
        self.assertEqual(reopened.forms['report'].fields, side_form.fields)
        done = self.site.submit(reopened.forms['report'], code='7')
        self.assertEqual(done.status, 200)
        self.assertIn('装订方向：南', done.text)
        self.assertNotIn('report', done.forms)
        decided = self.site.read_round(round_id)
        self.assertEqual([(o.step, o.position, o.code) for o in decided.observations],
                         [(1, 'W', 0), (2, 'L', 7)])
        self.assertEqual(decided.observations[1].action_id, int(side_form.fields['action']))
        with self.site.connection() as connection:
            record = get_observation(Desk(connection).inspections, decided.observations[1].id)
            self.assertEqual(record, decided.observations[1])
        counts = self.site.business_counts()
        self.assertEqual(self.site.submit(side_form, code='0').status, 409)
        self.assertEqual(self.site.business_counts(), counts)
        self.assertEqual(self.site.read_round(round_id), decided)
        self.assertIn('issue', self.site.open_demo().forms)

    def test_blank_invalid_and_duplicate_fields_keep_the_current_form(self):
        first = self.site.open_demo()
        form = first.forms['report']
        pending = self.site.read_round(first.number('current-round'))
        counts = self.site.business_counts()
        for code, expected_status in (('', 400), ('1.0', 400), ('9', 422)):
            with self.subTest(code=code):
                failed = self.site.submit(form, code=code)
                self.assertEqual(failed.status, expected_status)
                self.assertEqual(failed.forms['report'].fields, form.fields)
                self.assertEqual(self.site.read_round(pending.id), pending)
        fields = list(form.fields.items()) + [('code', '0')]
        duplicate = self.site.request(form.action, urlencode(fields).encode('ascii'))
        self.assertEqual(duplicate.status, 400)
        self.assertEqual(duplicate.forms['report'].fields, form.fields)
        self.assertEqual(self.site.business_counts(), counts)
        success = self.site.submit(form, code='+0')
        self.assertEqual(success.turn, '打开一侧 · L')
        self.assertIn('W = 0', success.text)

    def test_action_cannot_report_for_another_round(self):
        first = self.site.open_demo()
        other = self.site.open_proof(sample_document()['proof'])
        original = self.site.read_round(first.number('current-round'))
        second = self.site.read_round(other.number('current-round'))
        counts = self.site.business_counts()
        misplaced = self.site.submit(first.forms['report'], round=second.id, code='0')
        self.assertEqual(misplaced.status, 409)
        self.assertEqual(self.site.business_counts(), counts)
        self.assertEqual(self.site.read_round(original.id), original)
        self.assertEqual(self.site.read_round(second.id), second)

    def test_unavailable_first_and_side_preserve_unused_opportunities(self):
        proof = sample_document()['proof']
        proof['positions'][0]['point'] = [17, 10]
        no_window = self.site.open_proof(proof)
        self.assertIn('需另取样', no_window.text)
        self.assertIn('预置首窗缺少判读依据', no_window.text)
        self.assertNotIn('report', no_window.forms)
        empty = self.site.read_round(no_window.number('current-round'))
        self.assertEqual(empty.observations, ())
        self.assertIsNone(empty.current_action)
        self.assertEqual(self.site.business_counts()['issued_actions'], 0)
        proof = sample_document()['proof']
        proof['side'] = 'U'
        first = self.site.open_proof(proof)
        no_side = self.site.submit(first.forms['report'], code='0')
        self.assertIn('预置侧缺少判读依据', no_side.text)
        self.assertNotIn('report', no_side.forms)
        record = self.site.read_round(no_side.number('current-round'))
        self.assertEqual([(o.position, o.code) for o in record.observations], [('W', 0)])
        self.assertIsNone(record.current_action)
        self.assertEqual(self.site.business_counts()['issued_actions'], 1)

    def test_exhausted_side_keeps_both_observations(self):
        proof = sample_document()['proof']
        proof['side'] = 'R'
        first = self.site.open_proof(proof)
        side = self.site.submit(first.forms['report'], code='0')
        self.assertEqual(side.turn, '打开一侧 · R')
        end = self.site.submit(side.forms['report'], code='0')
        self.assertIn('已开侧，仍有多个装订方向', end.text)
        self.assertNotIn('report', end.forms)
        self.assertNotIn('issue', end.forms)
        record = self.site.read_round(end.number('current-round'))
        self.assertEqual(record.state, 'replace')
        self.assertEqual([(o.position, o.code) for o in record.observations], [('W', 0), ('R', 0)])

    def test_first_turn_direction_consensus(self):
        first = self.site.open_demo()
        done = self.site.submit(first.forms['report'], code='4')
        self.assertIn('装订方向：北', done.text)
        self.assertIn('issue', done.forms)
        self.assertNotIn('report', done.forms)
        record = self.site.read_round(done.number('current-round'))
        self.assertEqual(record.state, 'decided')
        self.assertEqual(len(record.observations), 1)
        with self.site.connection() as connection:
            edition = Desk(connection).editions.get(record.edition_id)
        self.assertEqual([c.key for c in compatible_conditions(edition, record.observations)], ['N3', 'N4'])
        self.assertEqual(self.site.business_counts()['issued_actions'], 1)

    def test_concurrent_reports_spend_the_side_once(self):
        first = self.site.open_demo()
        side = self.site.submit(first.forms['report'], code='0')
        with ThreadPoolExecutor(max_workers=2) as pool:
            submissions = [pool.submit(self.site.submit, side.forms['report'], code='7') for _ in range(2)]
            self.assertEqual(sorted(item.result().status for item in submissions), [200, 409])
        record = self.site.read_round(side.number('current-round'))
        self.assertEqual(record.direction, '南')
        self.assertEqual([(o.position, o.code) for o in record.observations], [('W', 0), ('L', 7)])

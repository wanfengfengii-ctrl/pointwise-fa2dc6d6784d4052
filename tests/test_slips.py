import unittest
from concurrent.futures import ThreadPoolExecutor

from bindery.slips.lookup import lookup
from bindery.workbench.desk import Desk
from tests.http_fixture import LiveDesk, sample_document


class SlipTests(unittest.TestCase):
    def setUp(self):
        self.site = LiveDesk(self)

    def _pending(self):
        first = self.site.open_demo()
        return self.site.submit(first.forms['report'], code='0')

    def test_unresolved_issue_leaves_history_unchanged(self):
        side = self._pending()
        counts = self.site.business_counts()
        response = self.site.request('/issue', f'round={side.number("current-round")}'.encode('ascii'))
        self.assertEqual(response.status, 409)
        self.assertIn('验样尚未定向', response.text)
        self.assertEqual(self.site.business_counts(), counts)
        done = self.site.submit(side.forms['report'], code='7')
        self.assertIn('装订方向：南', done.text)
        self.assertEqual(self.site.submit(done.forms['issue']).status, 200)

    def test_original_snapshot_after_revision_and_restart(self):
        side = self._pending()
        done = self.site.submit(side.forms['report'], code='7')
        slip = self.site.submit(done.forms['issue'])
        sample, edition = self.site.demo_ids()
        number = slip.number('slip-link')
        with self.site.connection() as connection:
            original = lookup(Desk(connection).history, number)
        proof = sample_document()['proof']
        proof['conditions'][1]['direction'] = '东'
        self.assertNotEqual(self.site.publish(sample, proof).number('proof-link'), edition)
        self.site.restart()
        form = self.site.request('/').forms['lookup']
        found = self.site.submit(form, number=number)
        self.assertEqual(found.status, 200)
        self.assertIn('装订方向：南', found.text)
        self.assertIn('第 1 步 · W = 0', found.text)
        self.assertIn('第 2 步 · L = 7', found.text)
        self.assertIn('早班-01', found.text)
        with self.site.connection() as connection:
            history = Desk(connection).history
            self.assertEqual(lookup(history, number), original)
            self.assertEqual(original.edition_id, edition)
            self.assertEqual(len(history.claims(number)), 1)
        second = self.site.submit(done.forms['issue'])
        self.assertEqual(second.number('slip-link'), number)
        with self.site.connection() as connection:
            history = Desk(connection).history
            self.assertEqual(lookup(history, number), original)
            claims = history.claims(number)
            self.assertEqual(len(claims), 2)
            self.assertLess(*claims)
        self.assertEqual(self.site.business_counts()['slips'], 1)

    def test_unknown_numbers_do_not_add_history(self):
        counts = self.site.business_counts()
        page = self.site.submit(self.site.request('/').forms['lookup'], number=99999)
        self.assertEqual(page.status, 404)
        self.assertIn('未找到装订验样单 99999', page.text)
        self.assertEqual(self.site.request('/issue', b'round=99999').status, 404)
        self.assertEqual(self.site.business_counts(), counts)

    def test_concurrent_first_claims_share_one_slip(self):
        done = self.site.submit(self._pending().forms['report'], code='7')
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = [pool.submit(self.site.submit, done.forms['issue']) for _ in range(2)]
            pages = [result.result() for result in responses]
        self.assertEqual([page.status for page in pages], [200, 200])
        self.assertEqual(pages[0].number('slip-link'), pages[1].number('slip-link'))
        counts = self.site.business_counts()
        self.assertEqual((counts['slips'], counts['slip_claims']), (1, 2))

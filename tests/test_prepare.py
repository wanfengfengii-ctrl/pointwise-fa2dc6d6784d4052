import unittest

from bindery.proofs.folding import FoldStep, apply_folds, view_from_side
from bindery.proofs.imposition import build_imposition
from bindery.proofs.visibility import ReadPoint, read_visible_code
from bindery.sheets.importing import SheetImportError, register
from bindery.sheets.samples import ensure_demo_sample
from bindery.workbench.desk import Desk
from bindery.workbench.http import install_demo
from tests.http_fixture import LiveDesk, sample_document


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.site = LiveDesk(self)

    def test_register_and_read_edition(self):
        document = sample_document()
        receipt = self.site.register(document['sheet'])
        self.assertEqual(receipt.status, 201)
        self.assertIn('早班-01', receipt.text)
        sample_id = receipt.number('sample-link')
        published = self.site.publish(sample_id, document['proof'])
        self.assertEqual(published.status, 201)
        self.assertIn('预置首窗 W · 预置侧 L', published.text)
        with self.site.connection() as connection:
            desk = Desk(connection)
            sample = desk.registry.get(sample_id)
            edition = desk.editions.get(published.number('proof-link'))
        self.assertEqual((sample.imprint, sample.batch), ('溪桥小册试印', '早班-01'))
        self.assertEqual((sample.specification.width, sample.specification.height), (80, 60))
        self.assertEqual(edition.sample_id, sample.id)
        self.assertEqual([(c.key, c.direction, c.expected['W']) for c in edition.conditions],
                         [('N1', '北', 0), ('N2', '南', 0), ('N3', '北', 4), ('N4', '北', 4)])
        self.assertEqual([c.expected['L'] for c in edition.conditions[:2]], [0, 7])
        self.assertIsNone(edition.conditions[0].expected['U'])

    def test_fold_projection_and_occlusion(self):
        with self.site.connection() as connection:
            sample = Desk(connection).registry.get(self.site.demo_ids()[0])
        marks = [[66, 10, 'back', 17], [66, 10, 'front', 88], [14, 10, 'front', 99],
                 [15, 10, 'front', 8], [14, 50, 'back', 4]]
        panels = build_imposition(sample.specification, marks)
        vertical = FoldStep('x', 40, 'high', 'over')
        folded = apply_folds(panels, (vertical,))
        self.assertEqual(read_visible_code(view_from_side(folded, 'closed_top'), ReadPoint(14, 10)), 17)
        self.assertEqual(read_visible_code(view_from_side(folded, 'open_flap'), ReadPoint(14, 10)), 88)
        self.assertEqual(read_visible_code(view_from_side(folded, 'open_fixed'), ReadPoint(15, 10)), 8)
        self.assertIsNone(read_visible_code(view_from_side(folded, 'closed_top'), ReadPoint(15, 10)))
        both = apply_folds(panels, (vertical, FoldStep('y', 30, 'high', 'over')))
        self.assertEqual(read_visible_code(view_from_side(both, 'closed_top'), ReadPoint(14, 10)), 4)

    def test_fold_bounds_reject_without_registration(self):
        sheet = sample_document()['sheet']
        sample_id, edition_id = self.site.demo_ids()
        counts = self.site.business_counts()
        for position in (81, 80, 0, -1, True):
            with self.subTest(position=position):
                sheet['folds'] = [{'axis': 'x', 'at': position}]
                page = self.site.register(sheet)
                self.assertEqual(page.status, 400)
                self.assertEqual(self.site.business_counts(), counts)
        self.assertEqual(self.site.request(f'/samples/{sample_id}').status, 200)
        self.assertEqual(self.site.request(f'/proofs/{edition_id}').status, 200)

    def test_invalid_layouts_reject_without_publication(self):
        sample_id, original = self.site.demo_ids()
        cases = ('mark conflict', 'mark outside', 'unknown fold', 'read boundary', 'read outside')
        counts = self.site.business_counts()
        for case in cases:
            with self.subTest(case=case):
                proof = sample_document()['proof']
                if case == 'mark conflict':
                    proof['marks'].append([66, 10, 'back', 99])
                elif case == 'mark outside':
                    proof['marks'].append([81, 10, 'back', 99])
                elif case == 'unknown fold':
                    proof['conditions'][0]['steps'][0]['at'] = 39
                else:
                    proof['positions'][0]['point'] = [40 if case == 'read boundary' else 41, 10]
                self.assertEqual(self.site.publish(sample_id, proof).status, 400)
                self.assertEqual(self.site.business_counts(), counts)
        self.assertEqual(self.site.publish(sample_id + 100, sample_document()['proof']).status, 404)
        self.assertEqual(self.site.request(f'/proofs/{original}').status, 200)

    def test_demo_keeps_identity_revision_and_active_action(self):
        sample_id, edition_id = self.site.demo_ids()
        current = self.site.submit(self.site.open_demo().forms['report'], code='0')
        proof = sample_document()['proof']
        proof['conditions'][1]['direction'] = '东'
        revision = self.site.publish(sample_id, proof)
        new_edition = revision.number('proof-link')
        self.assertNotEqual(new_edition, edition_id)
        counts = self.site.business_counts()
        self.site.restart()
        self.assertEqual(self.site.demo_ids(), (sample_id, edition_id))
        reopened = self.site.open_demo()
        self.assertEqual(reopened.turn, '打开一侧 · L')
        self.assertEqual(reopened.forms['report'].fields, current.forms['report'].fields)
        through_new_edition = self.site.submit(revision.forms['open'])
        self.assertEqual(through_new_edition.forms['report'].fields, current.forms['report'].fields)
        record = self.site.read_round(reopened.number('current-round'))
        self.assertEqual(record.edition_id, edition_id)
        self.assertEqual([(o.position, o.code) for o in record.observations], [('W', 0)])
        self.assertEqual(self.site.business_counts(), counts)
        with self.site.connection() as connection:
            editions = Desk(connection).editions
            self.assertEqual(editions.get(edition_id).conditions[1].direction, '南')
            self.assertEqual(editions.get(new_edition).conditions[1].direction, '东')

    def test_demo_repairs_missing_edition_and_rejects_source_change(self):
        document = sample_document()
        document['key'] = 'afternoon-sample'
        with self.site.connection() as connection:
            desk = Desk(connection)
            only_sample = register(desk.registry, document['sheet'], demo_key=document['key'])
            sample, edition = install_demo(desk, document)
            self.assertEqual(sample.id, only_sample.id)
            self.assertEqual(edition.sample_id, sample.id)
            self.assertEqual(install_demo(desk, document)[1].id, edition.id)
            document['sheet']['batch'] = '另一批次'
            with self.assertRaises(SheetImportError):
                ensure_demo_sample(desk.registry, document)
            self.assertEqual(desk.registry.find_demo(document['key']), only_sample)

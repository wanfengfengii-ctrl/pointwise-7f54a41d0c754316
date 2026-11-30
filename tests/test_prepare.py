import unittest

from tests.support import Rig, example_lineup, scenario


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.rig = self.enterContext(Rig())

    def test_open_and_release(self):
        source = example_lineup()
        self.assertEqual(self.rig.open(lineup=source)['lineup'], source)
        draft = self.rig.register(text='东桥今晚关闭。')
        review = self.rig.approve(draft)
        preview = self.rig.desk('/preview', copy_id='notice', revision=1)['preview']
        expected = {'copy_id': 'notice', 'revision': 1, 'reviewer': '周老师', 'text': '东桥今晚关闭。'}
        self.assertEqual(preview, expected)
        self.assertEqual(review, {'copy_id': 'notice', 'revision': 1, 'reviewer': '周老师', 'approved': True})
        released = self.rig.release(draft)['copy']
        frozen = {**expected, 'programme': 'R', 'prompt_id': 'P'}
        self.assertEqual(released, frozen)
        self.assertEqual(self.rig.desk('/frozen', prompt_id='P')['copy'], frozen)
        accepted = self.rig.admit('A', 10)
        self.assertEqual((accepted['state'], accepted['beat']), ('accepted', 10))
        scenario('V1', {'lineup': source, 'draft': draft}, expected, preview, frozen, released,
                 ['programme/timeline.py', 'materials/preview.py', 'materials/release.py'],
                 '直接对照首次登记的原文、审核员和修订一，再检查冻结件的节目与提示号')

    def test_duplicate_beat(self):
        source = example_lineup()
        invalid = {**source, 'entries': source['entries'] + [{'beat': 10, 'title': '误录'}]}
        self.assertEqual(self.rig.open(lineup=invalid)['reason'], 'invalid_lineup')
        self.assertEqual(self.rig.desk('/lineup', programme='R')['state'], 'not_found')
        self.assertEqual(self.rig.open(lineup=source)['lineup'], source)
        altered = {**source, 'entries': [{'beat': 1, 'title': '替换'}]}
        self.assertEqual(self.rig.open(lineup=altered)['reason'], 'lineup_frozen')
        self.assertEqual(self.rig.walk(1, 10)[-1]['main'], '街坊连线')

    def test_invalid_segments(self):
        variants = [
            [{'start': 0, 'end': 2, 'title': '越界'}],
            [{'start': 4, 'end': 3, 'title': '反向'}],
            [{'start': 1, 'end': 5, 'title': '前段'}, {'start': 5, 'end': 9, 'title': '重叠'}],
        ]
        for segments in variants:
            with self.subTest(segments=segments):
                self.assertEqual(self.rig.open(lineup={**example_lineup(), 'segments': segments})['reason'],
                                 'invalid_lineup')
                self.assertEqual(self.rig.desk('/lineup', programme='R')['state'], 'not_found')

    def test_empty_missing_and_noninteger_entries(self):
        for entries in ([], [{'title': '缺拍'}], [{'beat': True, 'title': '非整数'}],
                        [{'beat': 1.5, 'title': '分拍'}]):
            with self.subTest(entries=entries):
                result = self.rig.open(lineup={**example_lineup(), 'entries': entries})
                self.assertEqual(result['reason'], 'invalid_lineup')
                self.assertEqual(self.rig.playout('/lineup', programme='R')['state'], 'not_found')

    def test_unreviewed_copy(self):
        self.rig.open()
        draft = self.rig.register()
        self.assertEqual(self.rig.release(draft)['reason'], 'unapproved_revision')
        self.assertEqual(self.rig.desk('/frozen', prompt_id='P')['state'], 'not_found')
        self.rig.approve(draft)
        self.assertEqual(self.rig.release(draft, programme='missing')['reason'], 'unknown_programme')
        self.assertEqual(self.rig.desk('/frozen', prompt_id='P')['state'], 'not_found')

    def test_approval_binds_exact_revision(self):
        self.rig.open()
        initial = self.rig.register()
        self.rig.approve(initial)
        edited = self.rig.register(text='西桥今晚关闭。')
        self.assertEqual(edited['revision'], 2)
        self.assertEqual(self.rig.release(edited, 'P2')['reason'], 'unapproved_revision')
        self.assertEqual(self.rig.desk('/frozen', prompt_id='P2')['state'], 'not_found')
        approved = self.rig.release(initial)['copy']
        self.rig.approve(edited)
        self.assertEqual(self.rig.release(edited, 'P2')['copy']['text'], '西桥今晚关闭。')
        self.assertEqual(self.rig.release(edited)['reason'], 'prompt_id_conflict')
        self.assertEqual(self.rig.desk('/frozen', prompt_id='P')['copy'], approved)

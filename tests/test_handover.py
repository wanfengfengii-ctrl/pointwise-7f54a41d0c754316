import unittest

from tests.support import Rig, scenario


class HandoverTests(unittest.TestCase):
    def setUp(self):
        self.rig = self.enterContext(Rig())
        self.copy = self.rig.prepare()

    def seal(self, report_id='end', programme='R'):
        return self.rig.desk('/seal', programme=programme, report_id=report_id)

    def read(self, report_id='end'):
        return self.rig.desk('/read_report', report_id=report_id)

    def two_airings(self):
        self.assertEqual(self.rig.admit('later', 15)['state'], 'accepted')
        self.assertEqual(self.rig.admit('earlier', 10)['state'], 'accepted')
        ticks = self.rig.walk(1, 20)
        return [airing for tick in ticks for airing in tick['aired']]

    def test_read_frozen_report(self):
        self.rig.admit('A', 10)
        ticks = self.rig.walk(1, 20)
        original = ticks[9]['aired'][0]
        sealed = self.seal()
        row = sealed['report']['airings'][0]
        self.assertEqual(row['receipt'], original)
        self.assertEqual(row['copy'], self.copy)
        edited = self.rig.register(text='东桥明晚关闭。')
        self.rig.approve(edited)
        self.assertEqual(self.rig.release(edited, 'P2')['state'], 'released')
        self.rig.restart_desk()
        self.rig.restart_playout()
        self.assertEqual(self.read(), sealed)
        self.assertEqual(self.seal(), sealed)
        self.rig.open('S')
        self.assertEqual(self.seal(programme='S')['reason'], 'report_id_conflict')
        self.assertEqual(self.read(), sealed)

    def test_unplayed_excluded(self):
        self.rig.admit('A', 10)
        self.rig.admit('X', 15)
        self.assertEqual(self.rig.desk('/withdraw', programme='R', request_id='X')['state'], 'withdrawn')
        self.rig.walk(1, 20)
        report = self.seal()['report']
        self.assertEqual(report['final_sequence'], 1)
        self.assertEqual([row['request_id'] for row in report['airings']], ['A'])

    def test_actual_order(self):
        originals = self.two_airings()
        actual = [item['beat'] for item in originals]
        self.assertEqual(actual, [10, 15])
        report = self.seal()['report']
        starts = [row['beat'] for row in report['airings']]
        self.assertEqual(starts, [10, 15])
        self.assertEqual([row['request_id'] for row in report['airings']], ['earlier', 'later'])
        self.assertEqual([row['receipt'] for row in report['airings']], originals)
        self.assertEqual([row['copy'] for row in report['airings']], [self.copy, self.copy])
        scenario('V7.actual_order', {'admitted_beats': [15, 10]}, [10, 15], actual, [10, 15], starts,
                 ['playout/receipts.py', 'handover/reconcile.py', 'handover/report.py', 'handover/history.py'],
                 '按确定拍钟从 1 到 20 顺推，第 10 拍先于第 15 拍，签报还须保留各自首执')

    def test_unknown_report(self):
        self.assertEqual(self.read('unknown'), {'state': 'not_found'})

    def test_early_close(self):
        self.rig.walk(1, 19)
        self.assertEqual(self.seal()['reason'], 'not_finished')
        self.assertEqual(self.read()['state'], 'not_found')
        self.assertTrue(self.rig.walk(20, 20)[-1]['finished'])
        self.assertEqual(self.seal()['state'], 'sealed')
        result = self.rig.playout('/tick', programme='R', beat=20)
        self.assertEqual((result['reason'], result['current']), ('shift_finished', 20))

    def test_incomplete_final_evidence(self):
        originals = self.two_airings()
        key = ('/evidence', 'R', None)
        self.rig.rules[key] = 'omit_last_receipt'
        self.assertEqual(self.seal(), {'state': 'pending', 'reason': 'incomplete_evidence'})
        self.assertEqual(self.read(), {'state': 'not_found'})
        del self.rig.rules[key]
        report = self.seal()['report']
        self.assertEqual(report['final_sequence'], 2)
        self.assertEqual([row['receipt'] for row in report['airings']], originals)

    def test_empty_finished_report(self):
        self.rig.walk(1, 20)
        evidence = self.rig.playout('/evidence', programme='R')
        self.assertEqual((evidence['state'], evidence['final_sequence'], evidence['receipts']), ('finished', 0, []))
        answer = self.seal()
        self.assertEqual(answer['state'], 'sealed')
        self.assertEqual((answer['report']['final_sequence'], answer['report']['airings']), (0, []))
        self.assertEqual(self.read(), answer)

import unittest

from tests.support import Rig, example_lineup


class RadioDayTests(unittest.TestCase):
    def test_public_day_from_lineup_to_reopened_report(self):
        with Rig() as rig:
            copy = rig.prepare()
            self.assertEqual(rig.admit('notice', 10)['state'], 'accepted')
            self.assertEqual(rig.admit('extra', 18)['state'], 'accepted')
            self.assertEqual(rig.desk('/withdraw', programme='R', request_id='extra')['state'], 'withdrawn')
            rig.stop_desk()
            ticks = rig.walk(1, 20)
            self.assertEqual(ticks[0]['main'], '开场')
            self.assertIsNone(ticks[1]['main'])
            self.assertEqual(ticks[1]['segment'], '当班开场')
            self.assertEqual(ticks[9]['main'], '街坊连线')
            self.assertEqual(ticks[-1]['main'], '交班音乐')
            aired = [item for tick in ticks for item in tick['aired']]
            self.assertEqual([(item['beat'], item['text']) for item in aired], [(10, '东桥今晚关闭。')])
            rig.restart_desk()
            self.assertEqual(rig.desk('/status', programme='R', request_id='notice')['receipt'], aired[0])
            sealed = rig.desk('/seal', programme='R', report_id='day')
            self.assertEqual(sealed['report']['lineup'], example_lineup())
            self.assertEqual(sealed['report']['airings'], [{
                'beat': 10, 'sequence': 1, 'request_id': 'notice', 'receipt': aired[0], 'copy': copy,
            }])
            rig.restart_desk()
            self.assertEqual(rig.desk('/read_report', report_id='day'), sealed)

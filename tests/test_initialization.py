import unittest

from tests.support import Rig, example_lineup


class InitializationTests(unittest.TestCase):
    def test_reopen_initialization(self):
        with Rig() as rig:
            first_copy = rig.prepare()
            user_edit = rig.register(text='值班员补充西桥入口。')
            rig.admit('A', 10)
            rig.walk(1, 4)
            for _ in range(2):
                rig.restart_playout()
                rig.restart_desk()
            shift = rig.desk('/lineup', programme='R')
            self.assertEqual((shift['lineup'], shift['current']), (example_lineup(), 4))
            self.assertEqual(rig.desk('/get_revision', copy_id='notice', revision=2)['revision'], user_edit)
            self.assertEqual(rig.desk('/frozen', prompt_id='P')['copy'], first_copy)
            self.assertEqual(rig.release(user_edit, 'P2')['reason'], 'unapproved_revision')
            self.assertEqual(rig.desk('/status', programme='R', request_id='A')['state'], 'accepted')
            self.assertEqual(rig.register(text='另存下一版。')['revision'], 3)
            self.assertEqual(rig.walk(5, 10)[-1]['aired'][0]['text'], first_copy['text'])

import unittest

from tests.support import Rig, scenario


class PlayoutTests(unittest.TestCase):
    def setUp(self):
        self.rig = self.enterContext(Rig())
        self.copy = self.rig.prepare()

    def status(self, request_id='A'):
        return self.rig.desk('/status', programme='R', request_id=request_id)

    def withdraw(self, request_id='A'):
        return self.rig.desk('/withdraw', programme='R', request_id=request_id)

    def test_offline_air(self):
        self.assertEqual(self.rig.admit('A', 10)['state'], 'accepted')
        self.rig.stop_desk()
        ticks = self.rig.walk(1, 11)
        aired = [receipt for tick in ticks for receipt in tick['aired']]
        self.assertEqual(len(aired), 1)
        original = aired[0]
        self.assertEqual((original['request_id'], original['beat'], original['sequence']), ('A', 10, 1))
        self.assertEqual(original['text'], self.copy['text'])
        self.rig.restart_playout()
        self.rig.restart_desk()
        self.assertEqual(self.status()['receipt'], original)
        self.assertEqual(self.rig.admit('A', 10)['receipt'], original)
        self.assertEqual(self.rig.admit('A', 11)['reason'], 'identity_mismatch')
        self.assertEqual(self.status()['receipt'], original)
        self.assertEqual(self.rig.walk(12, 20)[-1]['aired'], [])
        self.assertEqual(self.rig.playout('/evidence', programme='R')['receipts'], aired)

    def test_reject_skipped_beat(self):
        self.rig.admit('A', 10)
        self.rig.walk(1, 9)
        skipped = self.rig.playout('/tick', programme='R', beat=11)
        repeated = self.rig.playout('/tick', programme='R', beat=9)
        self.assertEqual((skipped['reason'], skipped['current'], skipped['next']), ('not_next_beat', 9, 10))
        self.assertEqual(repeated['reason'], 'not_next_beat')
        self.assertEqual(self.rig.playout('/lineup', programme='R')['current'], 9)
        self.assertEqual(self.status()['state'], 'accepted')
        ticks = self.rig.walk(10, 11)
        self.assertEqual([item['beat'] for tick in ticks for item in tick['aired']], [10])

    def test_expired_and_waiting_request_do_not_make_up_play(self):
        key = ('/lineup', 'R', None)
        self.rig.rules[key] = 'before'
        self.assertEqual(self.rig.admit('A', 10)['state'], 'pending')
        self.rig.walk(1, 10)
        del self.rig.rules[key]
        self.assertEqual(self.rig.admit('A', 10)['reason'], 'expired')
        self.assertEqual(self.rig.admit('B', 9)['reason'], 'expired')
        self.assertEqual(self.rig.admit('C', 21)['reason'], 'outside_lineup')
        self.rig.walk(11, 20)
        self.assertEqual(self.rig.playout('/evidence', programme='R')['receipts'], [])

    def test_replay_delivery_before_and_after_commit(self):
        for request_id, beat, mode, remote in (
            ('A', 5, 'before', 'missing'), ('B', 10, 'after', 'accepted'),
        ):
            with self.subTest(mode=mode):
                key = ('/receive', 'R', request_id)
                self.rig.rules[key] = mode
                self.assertEqual(self.rig.admit(request_id, beat)['state'], 'pending')
                self.assertEqual(self.rig.playout('/lookup', programme='R', request_id=request_id)['state'], remote)
                self.rig.restart_desk()
                del self.rig.rules[key]
                self.assertEqual(self.rig.admit(request_id, beat + 1)['reason'], 'identity_mismatch')
                self.assertEqual(self.rig.admit(request_id, beat)['state'], 'accepted')
        self.rig.walk(1, 20)
        self.assertEqual([item['beat'] for item in self.rig.playout('/evidence', programme='R')['receipts']], [5, 10])

    def test_unknown_status_and_programme_isolation(self):
        self.assertEqual(self.status('unknown')['state'], 'not_found')
        self.assertEqual(self.withdraw('unknown')['state'], 'not_found')
        self.rig.prepare('S', 'PS')
        self.assertEqual(self.rig.admit('A', 10)['state'], 'accepted')
        self.assertEqual(self.rig.admit('wrong', 10, 'P', 'S')['reason'], 'invalid_frozen_copy')
        self.assertEqual(self.rig.admit('A', 10, 'PS', 'S')['state'], 'accepted')
        self.assertEqual(self.rig.walk(1, 10, 'R')[-1]['aired'][0]['programme'], 'R')
        self.assertEqual(self.rig.walk(1, 10, 'S')[-1]['aired'][0]['prompt_id'], 'PS')

    def test_air_window(self):
        self.assertEqual(self.rig.admit('A', 10)['state'], 'accepted')
        first = self.rig.walk(1, 10)[-1]['aired'][0]
        self.assertEqual(self.status()['receipt'], first)
        blocked = self.rig.admit('B', 12)
        allowed = self.rig.admit('C', 15)
        decisions = [blocked['state'], allowed['state']]
        self.assertEqual(decisions, ['rejected', 'accepted'])
        self.assertEqual((blocked['reason'], blocked['conflicts']), ('window_conflict', [10]))
        self.rig.walk(11, 20)
        starts = [receipt['beat'] for receipt in self.rig.playout('/evidence', programme='R')['receipts']]
        self.assertEqual(starts, [10, 15])
        scenario('V5', {'existing_start': first['beat'], 'requested': [12, 15]},
                 ['rejected', 'accepted'], decisions, [10, 15], starts,
                 ['desk/windows.py', 'desk/admission.py', 'playout/clock.py', 'playout/receipts.py'],
                 '手算 12 与 10 相差两拍，15 与 10 相差五拍，查实播始于 10 和 15')

    def test_pending_commitment_on_other_side_of_target(self):
        self.assertEqual(self.rig.admit('C', 15)['state'], 'accepted')
        collision = self.rig.admit('B', 12)
        self.assertEqual((collision['reason'], collision['conflicts']), ('window_conflict', [15]))
        self.assertEqual(self.rig.admit('A', 10)['state'], 'accepted')
        self.rig.walk(1, 20)
        self.assertEqual([item['request_id'] for item in self.rig.playout('/evidence', programme='R')['receipts']],
                         ['A', 'C'])

    def test_withdraw_late_delivery(self):
        self.assertEqual(self.rig.admit('A', 10)['state'], 'accepted')
        old = self.rig.commands[('R', 'A')]
        self.assertEqual(self.withdraw()['state'], 'withdrawn')
        self.rig.restart_playout()
        self.rig.restart_desk()
        self.assertEqual(self.rig.playout('/receive', **old)['state'], 'withdrawn')
        self.assertEqual(self.status()['state'], 'withdrawn')
        self.assertEqual(self.rig.admit('A', 10)['state'], 'withdrawn')
        self.assertEqual(self.rig.admit('A', 11)['reason'], 'identity_mismatch')
        self.assertEqual(self.rig.walk(1, 10)[-1]['aired'], [])

    def test_unconfirmed_withdraw_keeps_occupancy(self):
        self.rig.admit('A', 10)
        self.rig.rules[('/withdraw-known', 'R', 'A')] = 'before'
        self.assertEqual(self.withdraw()['state'], 'pending')
        self.assertEqual(self.status()['state'], 'pending')
        self.assertEqual(self.rig.admit('other', 10)['reason'], 'window_pending')
        original = self.rig.walk(1, 10)[-1]['aired'][0]
        self.assertEqual(self.status()['receipt'], original)

    def test_withdraw_already_aired(self):
        self.rig.admit('A', 10)
        original = self.rig.walk(1, 10)[-1]['aired'][0]
        withdrawn = self.withdraw()
        self.assertEqual(withdrawn['state'], 'aired')
        self.assertEqual(withdrawn['receipt'], original)
        self.assertEqual(self.withdraw(), withdrawn)

    def test_confirmed_slot_reuse_and_lost_cancel_reply(self):
        self.rig.admit('A', 10)
        key = ('/withdraw-known', 'R', 'A')
        self.rig.rules[key] = 'after'
        self.assertEqual(self.withdraw()['state'], 'pending')
        self.rig.restart_playout()
        self.rig.restart_desk()
        self.assertEqual(self.status()['state'], 'withdrawn')
        self.assertEqual(self.rig.admit('B', 12)['state'], 'accepted')
        self.assertEqual(self.rig.playout('/receive', **self.rig.commands[('R', 'A')])['state'], 'withdrawn')
        self.rig.walk(1, 20)
        airings = self.rig.playout('/evidence', programme='R')['receipts']
        self.assertEqual([(item['request_id'], item['beat']) for item in airings], [('B', 12)])

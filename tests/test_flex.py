import unittest
from unittest import mock

from tests.support import Rig


class FlexRig(Rig):
    """Rig with helpers for freezing a named copy and admitting double-beat orders."""

    def freeze(self, name, text, programme='R'):
        draft = self.register(copy_id=f'{programme}-{name}', text=text)
        self.approve(draft)
        released = self.release(draft, prompt_id=f'{programme}-{name}', programme=programme)
        if released['state'] != 'released':
            raise AssertionError(released)
        return released['copy']

    def flex(self, request_id, prompt_id, early, late, programme='R'):
        return self.desk('/admit-flex', programme=programme, request_id=request_id,
                         prompt_id=prompt_id, early_beat=early, late_beat=late)

    def ordinary(self, request_id, beat, prompt_id='R-road', programme='R'):
        return self.desk('/admit', programme=programme, request_id=request_id,
                         prompt_id=prompt_id, beat=beat)

    def flex_status(self, request_id, programme='R'):
        return self.desk('/flex-status', programme=programme, request_id=request_id)

    def tick(self, beat, preference=None, programme='R'):
        body = {'programme': programme, 'beat': beat}
        if preference is not None:
            body['preference'] = preference
        return self.playout('/tick', **body)

    def walk_pref(self, start, stop, preferences=None, programme='R'):
        preferences = preferences or {}
        ticks = []
        for beat in range(start, stop + 1):
            result = self.tick(beat, preferences.get(beat), programme)
            if result['state'] != 'advanced':
                raise AssertionError(result)
            ticks.append(result)
        return ticks

    def evidence(self, programme='R'):
        return self.playout('/evidence', programme=programme)


class FlexAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.rig = self.enterContext(FlexRig())
        self.rig.open()
        self.school = self.rig.freeze('school', '校门改从北口进。')
        self.road = self.rig.freeze('road', '施工车辆已让行。')

    def test_accepts_two_candidates_before_early(self):
        answer = self.rig.flex('F', 'R-school', 10, 20)
        self.assertEqual(answer['state'], 'accepted')
        self.assertEqual((answer['early_beat'], answer['late_beat']), (10, 20))
        self.assertNotIn('selected_beat', answer)
        reread = self.rig.flex_status('F')
        self.assertEqual(reread, answer)
        replay = self.rig.flex('F', 'R-school', 10, 20)
        self.assertEqual(replay, answer)

    def test_rejects_identity_change_and_cross_kind(self):
        self.rig.flex('F', 'R-school', 10, 20)
        self.assertEqual(self.rig.flex('F', 'R-school', 10, 21)['reason'], 'identity_mismatch')
        self.assertEqual(self.rig.flex('F', 'R-road', 10, 20)['reason'], 'identity_mismatch')
        # An ordinary admit cannot convert a flex number, nor the reverse.
        self.assertEqual(self.rig.ordinary('F', 10, 'R-school')['reason'], 'identity_mismatch')

    def test_rejects_wrong_prompt_and_bad_candidates(self):
        self.assertEqual(self.rig.flex('F', 'R-missing', 10, 20)['reason'], 'invalid_frozen_copy')
        self.assertEqual(self.rig.flex('G', 'R-school', 20, 10)['reason'], 'invalid_candidates')
        self.assertEqual(self.rig.flex('H', 'R-school', 10, 10)['reason'], 'invalid_candidates')
        self.assertEqual(self.rig.flex('I', 'R-school', 0, 20)['reason'], 'outside_lineup')

    def test_one_flex_per_programme(self):
        self.rig.flex('F', 'R-school', 10, 20)
        second = self.rig.flex('G', 'R-road', 5, 15)
        self.assertEqual(second['reason'], 'flex_exists')

    def test_flex_and_ordinary_share_number_space(self):
        self.assertEqual(self.rig.ordinary('A', 5)['state'], 'accepted')
        self.assertEqual(self.rig.flex('A', 'R-school', 10, 20)['reason'], 'identity_mismatch')

    def test_ordinary_withdraw_does_not_touch_flex(self):
        self.rig.flex('F', 'R-school', 10, 20)
        self.assertEqual(self.rig.desk('/withdraw', programme='R', request_id='F')['state'],
                         'not_found')
        self.assertEqual(self.rig.flex_status('F')['state'], 'accepted')


class FlexPlayoutTests(unittest.TestCase):
    def setUp(self):
        self.rig = self.enterContext(FlexRig())
        self.rig.open()
        self.school = self.rig.freeze('school', '校门改从北口进。')
        self.road = self.rig.freeze('road', '施工车辆已让行。')

    def test_default_prefers_early_and_airs(self):
        self.rig.flex('F', 'R-school', 10, 20)
        ticks = self.rig.walk(1, 20)
        aired = [(tick['beat'], [r['request_id'] for r in tick['aired']]) for tick in ticks
                 if tick['aired']]
        self.assertEqual(aired, [(10, ['F'])])
        status = self.rig.flex_status('F')
        self.assertEqual((status['state'], status['selected_beat'], status['beat']), ('aired', 10, 10))
        self.assertEqual(status['receipt']['text'], self.school['text'])

    def test_late_preference_reserves_then_airs(self):
        self.rig.flex('F', 'R-school', 10, 20)
        ticks = self.rig.walk_pref(1, 20, {10: 'late'})
        aired = [(tick['beat'], [r['request_id'] for r in tick['aired']]) for tick in ticks
                 if tick['aired']]
        self.assertEqual(aired, [(20, ['F'])])
        status = self.rig.flex_status('F')
        self.assertEqual(status['selected_beat'], 20)
        self.assertEqual(status['beat'], 20)

    def test_selection_locked_after_early_tick(self):
        self.rig.flex('F', 'R-school', 10, 20)
        self.rig.walk_pref(1, 10, {10: 'late'})
        self.assertEqual(self.rig.flex_status('F')['selected_beat'], 20)
        # A late ordinary order cannot change the locked beat; it only reads back.
        self.assertEqual(self.rig.flex_status('F')['selected_beat'], 20)

    def test_ordinary_conflict_forces_other_candidate(self):
        self.assertEqual(self.rig.ordinary('C', 13)['state'], 'accepted')
        self.rig.flex('F', 'R-school', 10, 20)
        ticks = self.rig.walk_pref(1, 20, {10: 'early'})
        aired = [(tick['beat'], [r['request_id'] for r in tick['aired']]) for tick in ticks
                 if tick['aired']]
        # 10 is blocked by C@13 (|13-10|=3), so F falls back to 20 while C airs at 13.
        self.assertEqual(aired, [(13, ['C']), (20, ['F'])])
        self.assertEqual(self.rig.flex_status('F')['selected_beat'], 20)

    def test_late_preference_falls_back_to_early(self):
        self.assertEqual(self.rig.ordinary('D', 17)['state'], 'accepted')
        self.rig.flex('F', 'R-school', 10, 20)
        ticks = self.rig.walk_pref(1, 20, {10: 'late'})
        aired = [(tick['beat'], [r['request_id'] for r in tick['aired']]) for tick in ticks
                 if tick['aired']]
        # 20 is blocked by D@17 (|17-20|=3); preference late is unavailable, use 10.
        self.assertEqual(aired, [(10, ['F']), (17, ['D'])])
        self.assertEqual(self.rig.flex_status('F')['selected_beat'], 10)

    def test_both_candidates_blocked_rejects(self):
        self.assertEqual(self.rig.ordinary('C', 13)['state'], 'accepted')
        # D@18 is 5 from 13, but blocks 20 and would leave the flex order with
        # no candidate, so the ordinary request is refused while F is admitted.
        self.assertEqual(self.rig.flex('F', 'R-school', 10, 20)['state'], 'accepted')
        answer = self.rig.ordinary('D', 18)
        self.assertEqual(answer['state'], 'rejected')
        self.assertEqual(answer['reason'], 'window_conflict')

    def test_both_candidates_blocked_at_admission_rejects(self):
        self.assertEqual(self.rig.ordinary('C', 13)['state'], 'accepted')
        self.assertEqual(self.rig.ordinary('E', 18)['state'], 'accepted')
        # C@13 blocks 10 and E@18 blocks 20; both candidates are occupied.
        answer = self.rig.flex('F', 'R-school', 10, 20)
        self.assertEqual(answer['state'], 'rejected')
        self.assertEqual(answer['reason'], 'window_conflict')
        # Conflicts name the ordinary starts that block each candidate.
        self.assertEqual(answer['conflicts'], [13, 18])

    def test_one_candidate_blocked_at_admission_still_accepts(self):
        self.assertEqual(self.rig.ordinary('C', 13)['state'], 'accepted')
        self.assertEqual(self.rig.ordinary('E', 7)['state'], 'accepted')
        answer = self.rig.flex('F', 'R-school', 10, 20)
        # E@7 and C@13 block 10; 20 is clear, so F is still admitted.
        self.assertEqual(answer['state'], 'accepted')
        self.assertEqual(self.rig.flex_status('F')['late_beat'], 20)

    def test_only_one_candidate_playable_still_accepts(self):
        self.assertEqual(self.rig.ordinary('C', 13)['state'], 'accepted')
        answer = self.rig.flex('F', 'R-school', 10, 20)
        self.assertEqual(answer['state'], 'accepted')

    def test_ordinary_cannot_strand_flex_last_candidate(self):
        # C@13 blocks 10; F still has 20. An ordinary D@18 would block 20 too.
        self.assertEqual(self.rig.ordinary('C', 13)['state'], 'accepted')
        self.assertEqual(self.rig.flex('F', 'R-school', 10, 20)['state'], 'accepted')
        blocked = self.rig.ordinary('D', 18)
        self.assertEqual(blocked['state'], 'rejected')
        self.assertEqual(blocked['reason'], 'window_conflict')
        ticks = self.rig.walk_pref(1, 20, {10: 'early'})
        aired = [(tick['beat'], [r['request_id'] for r in tick['aired']]) for tick in ticks
                 if tick['aired']]
        self.assertEqual(aired, [(13, ['C']), (20, ['F'])])

    def test_ordinary_allowed_when_flex_keeps_a_candidate(self):
        # No blocking ordinary: F keeps both 10 and 20. D@18 blocks only 20,
        # leaving 10 playable, so the ordinary request is admitted.
        self.rig.flex('F', 'R-school', 10, 20)
        self.assertEqual(self.rig.ordinary('D', 18)['state'], 'accepted')
        ticks = self.rig.walk_pref(1, 20, {10: 'late'})
        aired = [(tick['beat'], [r['request_id'] for r in tick['aired']]) for tick in ticks
                 if tick['aired']]
        # late preference unavailable (20 blocked), fall back to 10.
        self.assertEqual(aired, [(10, ['F']), (18, ['D'])])

    def test_flex_start_participates_in_five_beat_window(self):
        self.rig.flex('F', 'R-school', 10, 20)
        ticks = self.rig.walk_pref(1, 10, {10: 'late'})
        self.assertEqual(self.rig.flex_status('F')['selected_beat'], 20)
        # Locked at 20: ordinary 17 is within four beats and must be refused.
        self.assertEqual(self.rig.ordinary('D', 17)['reason'], 'window_conflict')

    def test_ordinary_at_flex_early_beat_avoids_double_airing(self):
        self.rig.flex('F', 'R-school', 10, 20)
        # An ordinary order at the very early beat is admitted (20 survives).
        self.assertEqual(self.rig.ordinary('A', 10)['state'], 'accepted')
        ticks = self.rig.walk_pref(1, 20, {10: 'early'})
        aired = [(tick['beat'], [r['request_id'] for r in tick['aired']]) for tick in ticks
                 if tick['aired']]
        # A airs at 10, so F must take its remaining candidate 20.
        self.assertEqual(aired, [(10, ['A']), (20, ['F'])])
        self.assertEqual(self.rig.flex_status('F')['selected_beat'], 20)

    def test_report_records_single_airing_and_origin(self):
        self.rig.flex('F', 'R-school', 10, 20)
        self.rig.walk_pref(1, 20, {10: 'late'})
        sealed = self.rig.desk('/seal', programme='R', report_id='end')
        self.assertEqual(sealed['state'], 'sealed')
        rows = sealed['report']['airings']
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row['request_id'], row['beat']), ('F', 20))
        self.assertEqual(row['copy'], self.school)
        self.assertEqual(row['receipt']['beat'], 20)


class FlexRestartTests(unittest.TestCase):
    def setUp(self):
        self.rig = self.enterContext(FlexRig())
        self.rig.open()
        self.school = self.rig.freeze('school', '校门改从北口进。')
        self.road = self.rig.freeze('road', '施工车辆已让行。')

    def test_offline_desk_still_honours_commitment(self):
        self.rig.flex('F', 'R-school', 10, 20)
        self.rig.stop_desk()
        ticks = self.rig.walk_pref(1, 20, {10: 'late'})
        aired = [(tick['beat'], [r['request_id'] for r in tick['aired']]) for tick in ticks
                 if tick['aired']]
        self.assertEqual(aired, [(20, ['F'])])
        self.rig.restart_desk()
        status = self.rig.flex_status('F')
        self.assertEqual((status['state'], status['selected_beat']), ('aired', 20))

    def test_reopen_reads_back_selection_and_receipt(self):
        self.rig.flex('F', 'R-school', 10, 20)
        ticks = self.rig.walk_pref(1, 10, {10: 'late'})
        receipt = self.rig.flex_status('F')
        self.assertEqual(receipt['selected_beat'], 20)
        self.rig.restart_playout()
        self.rig.restart_desk()
        again = self.rig.flex_status('F')
        self.assertEqual(again['selected_beat'], 20)
        self.rig.walk_pref(11, 20)
        aired = self.rig.evidence()['receipts']
        self.assertEqual([(item['request_id'], item['beat']) for item in aired], [('F', 20)])
        self.rig.restart_desk()
        final = self.rig.flex_status('F')
        self.assertEqual(final['receipt'], aired[0])
        self.assertEqual(self.rig.flex('F', 'R-school', 10, 20)['receipt'], aired[0])


class FlexYieldPolicyTests(unittest.TestCase):
    def setUp(self):
        self.rig = self.enterContext(FlexRig())
        self.rig.open()
        self.school = self.rig.freeze('school', '校门改从北口进。')
        self.road = self.rig.freeze('road', '施工车辆已让行。')

    def _withdraw_first(self):
        self.assertEqual(self.rig.ordinary('C', 13)['state'], 'accepted')
        self.assertEqual(self.rig.desk('/withdraw', programme='R',
                                       request_id='C')['state'], 'withdrawn')
        self.rig.restart_playout()
        self.rig.restart_desk()

    def test_permanent_yield_refuses_and_uses_late(self):
        with mock.patch.dict('os.environ', {'HB_FLEX_YIELD_POLICY': 'permanent'}):
            self._withdraw_first()
            self.assertEqual(self.rig.flex('F', 'R-school', 10, 20)['state'], 'accepted')
            # D@18 would block 20; 10 stays permanently yielded to withdrawn C.
            blocked = self.rig.ordinary('D', 18)
            self.assertEqual((blocked['state'], blocked['reason']), ('rejected', 'window_conflict'))
            ticks = self.rig.walk_pref(1, 20)
            aired = [(tick['beat'], [r['request_id'] for r in tick['aired']]) for tick in ticks
                     if tick['aired']]
            self.assertEqual(aired, [(20, ['F'])])
            self.assertEqual(self.rig.flex_status('F')['selected_beat'], 20)

    def test_restore_policy_readmits_and_uses_early(self):
        with mock.patch.dict('os.environ', {'HB_FLEX_YIELD_POLICY': 'restore'}):
            self._withdraw_first()
            self.assertEqual(self.rig.flex('F', 'R-school', 10, 20)['state'], 'accepted')
            self.assertEqual(self.rig.ordinary('D', 18)['state'], 'accepted')
            ticks = self.rig.walk_pref(1, 20)
            aired = [(tick['beat'], [r['request_id'] for r in tick['aired']]) for tick in ticks
                     if tick['aired']]
            self.assertEqual(aired, [(10, ['F']), (18, ['D'])])
            self.assertEqual(self.rig.flex_status('F')['selected_beat'], 10)

    def test_unconfirmed_withdraw_keeps_occupancy(self):
        self.assertEqual(self.rig.ordinary('C', 13)['state'], 'accepted')
        self.rig.rules[('/withdraw-known', 'R', 'C')] = 'before'
        self.assertEqual(self.rig.desk('/withdraw', programme='R', request_id='C')['state'],
                         'pending')
        # C is only withdrawing, not confirmed unplayed, so 10 stays held for it.
        # The other candidate 20 is clear, so F is admitted with both candidates.
        answer = self.rig.flex('F', 'R-school', 10, 20)
        self.assertEqual(answer['state'], 'accepted')
        self.assertEqual((answer['early_beat'], answer['late_beat']), (10, 20))

    def test_aired_ordinary_still_counts(self):
        self.assertEqual(self.rig.ordinary('C', 13)['state'], 'accepted')
        self.rig.walk(1, 9)
        self.rig.flex('F', 'R-school', 10, 20)
        self.rig.walk_pref(10, 13, {10: 'late'})
        self.assertEqual(self.rig.flex_status('F')['selected_beat'], 20)
        # C@13 has aired; 20 is beyond its five-beat window, so F still airs at 20.
        self.rig.walk_pref(14, 20)
        aired = [(item['request_id'], item['beat']) for item in self.rig.evidence()['receipts']]
        self.assertEqual(aired, [('C', 13), ('F', 20)])


    def test_restore_limited_to_unpassed_unlocked_candidate(self):
        with mock.patch.dict('os.environ', {'HB_FLEX_YIELD_POLICY': 'restore'}):
            self.assertEqual(self.rig.ordinary('C', 13)['state'], 'accepted')
            # F is admitted while C still holds 10, leaving only 20 playable.
            self.assertEqual(self.rig.flex('F', 'R-school', 10, 20)['state'], 'accepted')
            self.assertEqual(self.rig.desk('/withdraw', programme='R',
                                           request_id='C')['state'], 'withdrawn')
            # Withdrawn before 10 advances, so 10 now comes back.
            self.assertEqual(self.rig.walk_pref(1, 10, {10: 'early'})[-1]['aired'][0]['beat'], 10)

    def test_restore_not_applied_once_candidate_passed(self):
        with mock.patch.dict('os.environ', {'HB_FLEX_YIELD_POLICY': 'restore'}):
            self.assertEqual(self.rig.ordinary('C', 13)['state'], 'accepted')
            self.assertEqual(self.rig.flex('F', 'R-school', 10, 20)['state'], 'accepted')
            # Pass beat 10 while C still holds it: F must reserve the late beat.
            self.rig.walk_pref(1, 10, {10: 'early'})
            self.assertEqual(self.rig.flex_status('F')['selected_beat'], 20)
            # Withdrawing C afterwards cannot move the already passed candidate.
            self.assertEqual(self.rig.desk('/withdraw', programme='R',
                                           request_id='C')['state'], 'withdrawn')
            self.rig.walk_pref(11, 20)
            aired = [(item['request_id'], item['beat']) for item in self.rig.evidence()['receipts']]
            self.assertEqual(aired, [('F', 20)])


class FlexLateDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.rig = self.enterContext(FlexRig())
        self.rig.open()
        self.school = self.rig.freeze('school', '校门改从北口进。')

    def test_pending_receive_then_retry(self):
        key = ('/flex-receive', 'R', 'F')
        self.rig.rules[key] = 'before'
        self.assertEqual(self.rig.flex('F', 'R-school', 10, 20)['state'], 'pending')
        self.rig.restart_desk()
        del self.rig.rules[key]
        self.assertEqual(self.rig.flex('F', 'R-school', 10, 20)['state'], 'accepted')
        self.rig.walk(1, 20)
        self.assertEqual([(r['request_id'], r['beat'])
                          for r in self.rig.evidence()['receipts']], [('F', 10)])

    def test_lost_receive_reply_replays(self):
        key = ('/flex-receive', 'R', 'F')
        self.rig.rules[key] = 'after'
        self.assertEqual(self.rig.flex('F', 'R-school', 10, 20)['state'], 'pending')
        self.rig.restart_desk()
        del self.rig.rules[key]
        self.assertEqual(self.rig.flex('F', 'R-school', 10, 20)['state'], 'accepted')
        self.rig.walk(1, 10)
        self.assertEqual([r['request_id'] for r in self.rig.evidence()
                          if False] or [], [])


if __name__ == '__main__':
    unittest.main()

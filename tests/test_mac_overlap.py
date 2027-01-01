"""Synthetic parsed rows only. No client or desktop access."""
import copy
import datetime as dt
import unittest

from mac_overlap import prepend_visible


def message(label, minute=0, second=None, sender='PRIVATE_SENDER'):
    stamp = dt.datetime(2026, 12, 31, 23, 59, tzinfo=dt.timezone.utc)
    stamp += dt.timedelta(minutes=minute, seconds=second or 0)
    return {'sender': sender, 'text': 'PRIVATE_BODY_' + label, 'time': stamp.isoformat(),
            'timestamp': int(stamp.timestamp() * 1000),
            'precision': 'minute' if second is None else 'second', 'isSelf': None}


def screen(labels):
    return [message(label) for label in labels]


class MacOverlapTests(unittest.TestCase):
    def reject(self, current, earlier):
        before = copy.deepcopy((current, earlier))
        with self.assertRaises(ValueError) as error:
            prepend_visible(current, earlier)
        self.assertEqual((current, earlier), before)
        self.assertNotIn('PRIVATE_', str(error.exception))
        self.assertIn('原窗口', str(error.exception))
        self.assertIn('保留原选段', str(error.exception))

    def test_keeps_screen_order_and_repeated_messages_outside_and_inside_seam(self):
        current, earlier = screen('AABBCCCB'), screen('DDAAB')
        before = copy.deepcopy((current, earlier))
        merged, overlap = prepend_visible(current, earlier)
        self.assertEqual((merged, overlap), (screen('DDAABBCCCB'), 3))
        self.assertEqual((current, earlier), before)
        self.assertIsNot(merged, current)
        self.assertIsNot(merged, earlier)
        self.assertEqual(prepend_visible(merged, screen('EEDDA')), (screen('EEDDAABBCCCB'), 3))

    def test_one_shared_message_is_not_an_alternative_two_message_seam(self):
        self.assertEqual(prepend_visible(screen('ABAC'), screen('XXABA')), (screen('XXABAC'), 3))
        self.assertEqual(prepend_visible(screen('AB'), screen('XAB')), (screen('XAB'), 2))
        a, b = message('收到'), message('收到', sender='PRIVATE_OTHER')
        self.assertEqual(prepend_visible([a, b], [message('新'), a, b])[1], 2)

    def test_requires_exact_suffix_and_prefix_not_a_gap_or_an_interior_match(self):
        for current, earlier in [('ABC', 'AB'), ('ABC', 'ABC'), ('ABC', 'XA'), ('ABC', 'XAC'),
                                 ('ABC', 'XABY'), ('CAB', 'XAB'), ('ABC', 'XBA'), ('ABC', 'XZY'),
                                 ('ABC', ''), ('', 'XAB'), ('A', 'XA')]:
            with self.subTest(current=current, earlier=earlier):
                self.reject(screen(current), screen(earlier))

    def test_rejects_ambiguous_length_repeated_anchors_and_monotone_screens(self):
        for current, earlier in [('ABABC', 'XABAB'), ('ABCAB', 'XAB'), ('ABC', 'YABXAB'),
                                 ('AABC', 'XAA'), ('AABC', 'XAAA'), ('AAA', 'AAAA')]:
            with self.subTest(current=current, earlier=earlier):
                self.reject(screen(current), screen(earlier))
        repeated = [message('收到', 0), message('收到', 1)]
        self.reject(repeated, [message('新', -1), *repeated])

    def test_every_field_must_match_even_when_timestamps_or_text_look_similar(self):
        current = screen('ABC')
        for changes in [{'sender': 'PRIVATE_OTHER'}, {'text': 'PRIVATE_BODY_A '},
                        {'timestamp': current[0]['timestamp'] + 1}, {'precision': 'second'},
                        {'time': '2026-12-31T23:59:00Z'}, {'isSelf': True}, {'isSelf': False},
                        {'extra': 'PRIVATE_EXTRA'}]:
            with self.subTest(fields=list(changes)):
                self.reject(current, [message('新'), dict(current[0], **changes), current[1]])
        invalid = dict(current[0], isSelf=1)
        self.reject([dict(current[0], isSelf=True), current[1]], [message('新'), invalid, current[1]])

    def test_minute_label_never_moves_a_known_second_or_masks_a_reversed_seam(self):
        a, b = screen('AB')
        early, late = message('早', second=10), message('晚', second=55)
        tomorrow = message('新日', minute=1)
        self.assertEqual(prepend_visible([a, b, late, tomorrow], [early, a, b]),
                         ([early, a, b, late, tomorrow], 2))
        self.reject([a, b, early], [late, a, b])
        self.reject([a, b, late, early], [a, a, b])
        self.reject([a, b, tomorrow], [tomorrow, a, b])
        self.reject([a, b, message('昨', -1)], [early, a, b])

    def test_long_repeated_prefix_and_long_bodies(self):
        # Two screens use distinct but equal long strings. Only the last
        # message of the 1,999-row overlap distinguishes it from shorter runs.
        a = message('长' * 8192 + '甲')
        b = message('长' * 8192 + '乙')
        current = [a.copy() for _ in range(1998)] + [b] + [message('尾')] * 6001
        other = dict(a, text=a['text'][:-1] + '甲')
        earlier = [message('新')] + [other.copy() for _ in range(1998)] + [b.copy()]
        merged, overlap = prepend_visible(current, earlier)
        self.assertEqual((len(merged), overlap), (8001, 1999))
        self.assertEqual(merged, [message('新'), *current])


if __name__ == '__main__':
    unittest.main()

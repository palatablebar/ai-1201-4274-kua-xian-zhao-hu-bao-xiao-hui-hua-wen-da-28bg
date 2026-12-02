from unittest import TestCase

from careclaimdocs.schema import ContractError
from careclaimdocs.claim_terms import thresholds as engine


class TestThresholdParsing(TestCase):
    def test_night_threshold_uses_unambiguous_night_unit(self):
        facts, spans = engine.parse_thresholds('夜间照护报销 最少3晚')
        self.assertEqual(facts, {'min_covered_nights': 3.0})
        self.assertEqual(spans, ('最少3晚',))

    def test_chinese_numeral_is_accepted(self):
        facts, _spans = engine.parse_thresholds('居家照护报销 至少两晚')
        self.assertEqual(facts, {'min_covered_nights': 2.0})

    def test_day_unit_requires_context_word_and_never_guesses(self):
        # 退款等待与票据时限都按天算：没有语境词的裸“10 天”不得认领任何门槛。
        self.assertEqual(engine.parse_thresholds('夜间照护报销 10天'), ({}, ()))
        self.assertEqual(engine.parse_thresholds('夜间照护报销 今天天气不错'), ({}, ()))

    def test_refund_wait_and_receipt_days_are_distinguished_by_context(self):
        facts, _spans = engine.parse_thresholds('夜间照护报销 退款等待不超过10天')
        self.assertEqual(facts, {'maximum_refund_wait': 10.0})
        facts, _spans = engine.parse_thresholds('夜间照护报销 票据时限7天内')
        self.assertEqual(facts, {'max_receipt_days': 7.0})
        facts, _spans = engine.parse_thresholds('夜间照护报销 票据30天')
        self.assertEqual(facts, {'max_receipt_days': 30.0})
        facts, _spans = engine.parse_thresholds('夜间照护报销 等待5天')
        self.assertEqual(facts, {'maximum_refund_wait': 5.0})

    def test_two_day_thresholds_in_one_query_keep_their_own_values(self):
        # 同句两个按天门槛不能跨句读错数值：票据 12 不能被读成退款的 7。
        facts, _spans = engine.parse_thresholds('夜间照护报销 退款等待7天 票据时限12天')
        self.assertEqual(facts, {'maximum_refund_wait': 7.0, 'max_receipt_days': 12.0})

    def test_night_family_is_split_by_specific_context_words(self):
        facts, _spans = engine.parse_thresholds('夜间照护报销 入住晚数至少5晚')
        self.assertEqual(facts, {'minimum_intake_nights': 5.0})
        facts, _spans = engine.parse_thresholds('夜间照护报销 核准晚数4晚')
        self.assertEqual(facts, {'min_approved_nights': 4.0})
        facts, _spans = engine.parse_thresholds('夜间照护报销 覆盖晚数至少6晚')
        self.assertEqual(facts, {'min_covered_nights': 6.0})

    def test_other_units_map_to_their_own_fields(self):
        self.assertEqual(engine.parse_thresholds('x 隐私审查达到4级')[0], {'min_privacy_review': 4.0})
        self.assertEqual(engine.parse_thresholds('x 覆盖县数3个')[0], {'min_supported_counties': 3.0})
        self.assertEqual(engine.parse_thresholds('x 票据张数至少3张')[0], {'minimum_receipt_count': 3.0})
        self.assertEqual(engine.parse_thresholds('x 证明时效不超过30天')[0], {'max_proof_age': 30.0})

    def test_project_identity_strips_threshold_wording(self):
        self.assertEqual(engine.project_identity('夜间照护报销 退款等待不超过10天'), ('夜间照护报销',))
        self.assertEqual(engine.project_identity('居家照护报销 至少两晚'), ('居家照护报销',))

    def test_different_benefit_projects_have_different_identity(self):
        self.assertNotEqual(engine.project_identity('夜间照护报销 最少2晚'),
                            engine.project_identity('居家照护报销 最少2晚'))

    def test_only_known_threshold_fields_are_carried(self):
        self.assertIn('min_covered_nights', engine.THRESHOLD_FIELDS)
        self.assertIn('maximum_refund_wait', engine.THRESHOLD_FIELDS)
        self.assertNotIn('county', engine.THRESHOLD_FIELDS)
        self.assertNotIn('expense_at', engine.THRESHOLD_FIELDS)

    def test_duplicate_threshold_in_one_query_is_rejected(self):
        with self.assertRaises(ContractError) as seen:
            engine.parse_thresholds('x 票据时限7天 票据时限9天')
        self.assertEqual(seen.exception.code, 'duplicate_query_measurement')

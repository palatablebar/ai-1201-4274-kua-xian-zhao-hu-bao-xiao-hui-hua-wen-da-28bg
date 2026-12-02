import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from careclaimdocs.cli import SAMPLES
from careclaimdocs.desk import BenefitsDesk
from careclaimdocs.schema import ContractError


class TestThreadThresholdLifecycle(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.filename = Path(root.name) / 'counter.sqlite'
        self.desk = BenefitsDesk(self.filename)
        self.sample = json.loads(SAMPLES.read_text(encoding='utf-8'))
        self.desk.publish(self.sample['seed'])

    def ask(self, query, at=20000, thread='thread-a', facts=None):
        body = {'query': query, 'at': at, 'actor': 'operator', 'scope': 'desk', 'limit': 5,
                'facts': facts or {'county': 'county-e', 'expense_at': 20000}, 'thread': thread}
        return self.desk.lookup(body)

    def test_first_turn_records_spoken_threshold_and_sources_text(self):
        reply = self.ask('夜间照护报销 最少2晚')
        self.assertEqual(reply['context']['thresholds']['spoken'], ['min_covered_nights'])
        self.assertTrue(reply['result'])
        evidence = reply['context']['threshold_evidence']
        self.assertTrue(evidence['complete'])
        self.assertEqual(evidence['missing_source'], [])
        self.assertIn('min_covered_nights', reply['result'][0]['criteria'])

    def test_followup_keeps_other_confirmed_thresholds_when_one_changes(self):
        first = self.ask('夜间照护报销 最少2晚')
        self.assertTrue(first['result'])
        second = self.ask('夜间照护报销 退款等待不超过7天', at=20001)
        # 本轮只报退款等待，但上一轮已确认的覆盖晚数仍参与检索筛选。
        self.assertEqual(second['context']['thresholds']['spoken'], ['maximum_refund_wait'])
        self.assertEqual(second['context']['thresholds']['retained'], ['min_covered_nights'])
        criteria = second['result'][0]['criteria']
        self.assertEqual(set(criteria), {'maximum_refund_wait', 'min_covered_nights'})

    def test_changing_one_threshold_does_not_drop_the_remaining_ones(self):
        self.ask('夜间照护报销 最少2晚')
        self.ask('夜间照护报销 退款等待不超过7天', at=20001)
        third = self.ask('夜间照护报销 票据时限12天内', at=20002)
        self.assertEqual(third['context']['thresholds']['spoken'], ['max_receipt_days'])
        self.assertEqual(set(third['context']['thresholds']['retained']),
                         {'min_covered_nights', 'maximum_refund_wait'})
        # 再把覆盖晚数改成 3 晚：退款等待和票据时限仍然保留。
        fourth = self.ask('夜间照护报销 最少3晚', at=20003)
        self.assertEqual(fourth['context']['thresholds']['spoken'], ['min_covered_nights'])
        self.assertEqual(set(fourth['context']['thresholds']['retained']),
                         {'maximum_refund_wait', 'max_receipt_days'})

    def test_switching_benefit_project_invalidates_old_thresholds(self):
        self.ask('夜间照护报销 最少2晚')
        other = self.ask('居家照护报销 票据时限10天内', at=20001)
        self.assertTrue(other['context']['thresholds']['reset'])
        self.assertEqual(other['context']['thresholds']['retained'], [])
        self.assertEqual(other['context']['thresholds']['spoken'], ['max_receipt_days'])
        self.assertEqual(other['context']['threshold_project_reset'], ['min_covered_nights'])
        # 回到原项目时，新项目的门槛也不会反向带过来。
        back = self.ask('夜间照护报销 最少2晚', at=20002)
        self.assertTrue(back['context']['thresholds']['reset'])
        self.assertEqual(back['context']['thresholds']['retained'], [])

    def test_day_thresholds_are_not_confused_in_filtering(self):
        reply = self.ask('夜间照护报销 退款等待7天 票据时限12天')
        criteria = reply['result'][0]['criteria']
        self.assertEqual(criteria['maximum_refund_wait']['field'], 'refund_wait')
        self.assertEqual(criteria['maximum_refund_wait']['request'], 7.0)
        self.assertEqual(criteria['max_receipt_days']['field'], 'receipt_days')
        self.assertEqual(criteria['max_receipt_days']['request'], 12.0)

    def test_missing_source_threshold_is_reported_not_silently_dropped(self):
        # 票据时限收紧到 1 天，所有可见条款都不达标：缺哪项门槛就说明哪项。
        reply = self.ask('夜间照护报销 票据时限1天内')
        self.assertEqual(reply['result'], [])
        self.assertEqual(reply['reasons'].get('receipt_days_constraint'), 2)
        self.assertEqual(reply['context']['evidence']['missing'], ['max_receipt_days'])
        self.assertFalse(reply['context']['threshold_evidence']['complete'])
        self.assertEqual(reply['context']['threshold_evidence']['missing_source'], ['max_receipt_days'])

    def test_thread_state_survives_process_restart(self):
        self.ask('夜间照护报销 最少2晚')
        reopened = BenefitsDesk(self.filename)
        reply = reopened.lookup({'query': '夜间照护报销 退款等待不超过7天', 'at': 20001,
                                 'actor': 'operator', 'scope': 'desk', 'limit': 5,
                                 'facts': {'county': 'county-e', 'expense_at': 20000}, 'thread': 'thread-a'})
        self.assertEqual(reply['context']['thresholds']['retained'], ['min_covered_nights'])

    def test_request_without_thread_does_not_carry_thresholds(self):
        reply = self.desk.lookup({'query': '夜间照护报销 最少2晚', 'at': 20000, 'actor': 'operator',
                                  'scope': 'desk', 'limit': 5,
                                  'facts': {'county': 'county-e', 'expense_at': 20000}})
        self.assertEqual(reply['context']['thresholds']['spoken'], ['min_covered_nights'])
        self.assertEqual(reply['context']['thresholds']['retained'], [])

    def test_conflicting_natural_language_and_fact_is_rejected(self):
        with self.assertRaises(ContractError) as seen:
            self.ask('夜间照护报销 最少5晚',
                     facts={'county': 'county-e', 'expense_at': 20000, 'min_covered_nights': 2.0})
        self.assertEqual(seen.exception.code, 'conflicting_query_measurement')

    def test_other_actor_thread_is_isolated(self):
        self.ask('夜间照护报销 最少2晚')
        foreign = self.desk.lookup({'query': '夜间照护报销 退款等待不超过7天', 'at': 20001,
                                    'actor': 'guest', 'scope': 'desk', 'limit': 5,
                                    'facts': {'county': 'county-e', 'expense_at': 20000},
                                    'thread': 'thread-a'})
        # 不同 actor 看不到 operator 的会话记忆，没有可继承门槛。
        self.assertEqual(foreign['context']['thresholds']['retained'], [])

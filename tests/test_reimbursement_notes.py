import json
from pathlib import Path
from unittest import TestCase

from careclaimdocs.schema import BenefitQuestion, BenefitClause, CountyReview
from careclaimdocs.reimbursement_notes import service
from careclaimdocs.reimbursement_notes import retrieval as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'cross_county_care_rules.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['reimbursement_notes']
BASE_FACTS = ('county', 'expense_at')
CLOCK = DATA['demand']['at']


def incoming(at=CLOCK, **claim_facts):
    request = DATA['demand'] | {'at': at, 'facts': {name: value for name, value in DATA['demand']['facts'].items()
                                                    if name in BASE_FACTS} | claim_facts}
    return CountyReview(BenefitQuestion.parse(request))


class TestBusinessRules(TestCase):
    def test_reject_duplicate_references(self):
        # TRAP-14: same sheet has two competing updates for a single business key.
        updates = [ROWS[0], ROWS[0]]
        stored, denied = service.apply_patch([], updates, 1)
        self.assertEqual(stored, [])
        self.assertEqual([row['code'] for row in denied], ['duplicate_patch_key'] * 2)

    def test_all_supplied_rows_round_trip(self):
        stored, denied = service.apply_patch([], ROWS, 1)
        self.assertEqual(denied, [])
        self.assertEqual(len(stored), len(ROWS))
        actual = [type(row['ref']) for row in stored]
        self.assertEqual(actual, [str] * len(ROWS))

    def test_tombstone_writes_one_record(self):
        stored, _ = service.apply_patch([], ROWS, 1)
        after, denied = service.apply_patch(stored, [{'ref': ROWS[0]['ref'], 'delete': True}], 2)
        self.assertEqual(denied, [])
        self.assertEqual(len(after), len(stored) - 1)
        self.assertNotIn(ROWS[0]['ref'], {row['ref'] for row in after})


    def test_visibility_clock(self):
        # TRAP-42: a future record cannot influence the current decision.
        frame = incoming()
        frame.benefit_terms = tuple(ROWS[0]['keywords'])
        frame.internal['grants'] = {entry.get('access_class') for entry in ROWS}
        frame.reimbursement_trace['rewritten'] = frame.demand.query
        service.evaluate(frame, ROWS)
        self.assertIn(ROWS[0]['ref'], frame.citeable_clauses)
        self.assertNotIn(ROWS[-1]['ref'], frame.citeable_clauses)
        frame.withdrawn.add(ROWS[0]['ref'])
        frame.citeable_clauses.clear()
        service.evaluate(frame, ROWS)
        self.assertNotIn(ROWS[0]['ref'], frame.citeable_clauses)

    def test_reciprocal_ranking(self):
        # TRAP-50: a higher raw-score scale does not alter rank fusion; ignore repeated keys.
        merged = engine.reciprocal(((2, ('b','a','a')), (1, ('a','b','c'))))
        bias = engine.RRF_OFFSET if hasattr(engine, 'RRF_OFFSET') else engine.rank_offset()
        self.assertAlmostEqual(merged['b'], 2 / (bias + 1) + 1 / (bias + 2))
        self.assertAlmostEqual(merged['a'], 2 / (bias + 2) + 1 / (bias + 1))
        self.assertLess(merged['c'], merged['a'])

    def test_index_emits_only_distinct_token_keys(self):
        pairs = list(service.index_rows(ROWS))
        self.assertEqual(len(set(pairs)), len(pairs))
        self.assertGreater(len(pairs), len(ROWS))

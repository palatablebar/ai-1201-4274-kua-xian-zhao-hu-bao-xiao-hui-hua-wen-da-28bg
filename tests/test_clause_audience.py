import json
from pathlib import Path
from unittest import TestCase

from careclaimdocs.schema import BenefitQuestion, BenefitClause, CountyReview
from careclaimdocs.clause_audience import service
from careclaimdocs.clause_audience import decisions as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'cross_county_care_rules.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['clause_audience']
BASE_FACTS = ('county', 'expense_at')
CLOCK = DATA['demand']['at']


def incoming(at=CLOCK, **claim_facts):
    request = DATA['demand'] | {'at': at, 'facts': {name: value for name, value in DATA['demand']['facts'].items()
                                                    if name in BASE_FACTS} | claim_facts}
    return CountyReview(BenefitQuestion.parse(request))



def ready(values, **request):
    frame = incoming(**request)
    frame.citeable_clauses['option'] = BenefitClause('option','candidate','north',values)
    return frame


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


    def test_wrong_identity_cannot_match(self):
        document = ready({'access_class':'unregistered'})
        service.evaluate(document, ROWS)
        self.assertEqual(document.benefit_exclusions['benefit_acl'], 1)

    def test_deny_overrides_old_allow(self):
        document = ready({'access_class':ROWS[0]['target']})
        deny = dict(ROWS[0], ref='revoke', allowed=False)
        service.evaluate(document, [*ROWS, deny])
        self.assertEqual(document.benefit_exclusions['benefit_acl'], 1)

    def test_valid_person_can_receive_current_clause(self):
        frame = ready({'access_class':ROWS[0]['target']})
        service.evaluate(frame, ROWS)
        self.assertIn('option', frame.citeable_clauses)

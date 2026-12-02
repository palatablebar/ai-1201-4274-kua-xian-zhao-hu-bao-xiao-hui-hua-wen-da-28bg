import json
from pathlib import Path
from unittest import TestCase

from careclaimdocs.schema import BenefitQuestion, BenefitClause, CountyReview
from careclaimdocs.benefit_evidence import service
from careclaimdocs.benefit_evidence import decisions as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'cross_county_care_rules.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['benefit_evidence']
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


    def test_source_character_offsets(self):
        # TRAP-45: character offsets use original text, including full width and astral characters.
        original = '  📋 ＫＯＺＯ 重量。第二条与旧政策无关。'
        county_citations = engine.quotes(original, {'kozo'}, ROWS[0])[0]
        hits, start, end, excerpt = county_citations
        self.assertEqual(hits, 1)
        self.assertEqual((start, excerpt), (2, '📋 ＫＯＺＯ 重量。'))
        self.assertEqual(original[start:end], excerpt)

    def test_missing_relevant_content_removes_passage(self):
        absent = ready({'benefit_version':'issue-41','field':'nothing close'})
        service.evaluate(absent, ROWS)
        self.assertEqual(absent.benefit_exclusions['no_benefit_evidence'], 1)

    def test_output_span_is_tied_to_version(self):
        snippet = '。'.join([DATA['demand']['query'], 'current end'])
        found = ready({'benefit_version':'issue-51','field':snippet})
        service.evaluate(found, ROWS)
        citation = found.citeable_clauses['option'].claim_facts['citations'][0]
        self.assertEqual((citation['version'],citation['excerpt']), ('issue-51', DATA['demand']['query'] + '。'))

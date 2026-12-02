from collections import Counter, defaultdict
from math import log1p
import re

from ..schema import BenefitClause, active, instant, number, phrase, terms

class Shelf:
    def __init__(self, listings):
        self.listings = tuple(listings)

    def lexical(self, frame, eligible):
        wanted = tuple(dict.fromkeys(frame.benefit_terms))
        keys = set(wanted)
        phrase_tokens = tuple(terms(frame.demand.query))
        for ref, listing in eligible.items():
            if frame.indexed is not None and ref not in frame.indexed:
                continue
            description = listing.token_weights()
            active = keys & description.keys()
            if not active:
                continue
            text_chain = tuple(terms(listing.label+' '+listing.field))
            passages = {pair for pair in zip(text_chain,text_chain[1:])}
            aligned = sum(pair in passages for pair in zip(phrase_tokens,phrase_tokens[1:]))
            weights = {word:description[word] / (1 + wanted.index(word)/9) for word in active}
            strength = sum(weights.values()) / (1 + max(0,len(wanted)-len(active))/4)
            tie_breaker = .15*listing.quality / (1 + len(text_chain)/55)
            yield listing, strength + min(1., aligned / 4) + tie_breaker, weights


def lexical_candidates(frame, rows):
    shelf = Shelf(rows)
    visible = {}
    for row in shelf.listings:
        if row.ref in frame.withdrawn or not active(row, frame.demand.at):
            continue
        if permitted(frame, row):
            visible[row.ref] = row
    current = authoritative_policy_rows(frame, [row for row in shelf.listings if active(row, frame.demand.at)])
    visible = {ref: row for ref, row in visible.items() if ref in current}
    scores = list(shelf.lexical(frame, visible))
    for row, weight, hits in scores:
        claim_facts = row.claim_facts | {'starts': row.starts, 'ends': row.ends, 'field': row.field,
                             'keywords': row.keywords, 'matched': sorted(hits)}
        frame.citeable_clauses[row.ref] = BenefitClause(row.ref, row.label, row.group, claim_facts).vote('lexical', weight)
    augment(frame, visible)
    operational_constraints(frame)


def permitted(frame, row):
    return row.claim_facts.get('access_class') in frame.internal.get('grants', set()) and row.claim_facts.get('effective_at', 2**63) <= min(frame.demand.at, instant(frame.demand.claim_facts.get('expense_at', frame.demand.at), 'expense_at'))
RRF_OFFSET = 12
LEXICAL_WEIGHT = 1.2
DOMAIN_WEIGHT = 0.55
DOMAIN_LABEL = 'county_context'

def domain_lane(frame, inventory):
    county = frame.demand.claim_facts.get('county')
    if not isinstance(county, str):
        return ()
    return ordered((row.claim_facts.get('effective_at', 0) / max(1, frame.demand.at), ref)
                   for ref, row in inventory.items() if county in row.claim_facts.get('counties', ()))


def ordered(scored):
    above_zero = (pair for pair in scored if pair[0] > 0)
    return tuple(ref for _, ref in sorted(above_zero, key=lambda pair: (-pair[0], pair[1]))[:120])


def reciprocal(lanes):
    sums = defaultdict(float)
    for weight, ranking in lanes:
        for position, ref in enumerate(dict.fromkeys(ranking), 1):
            sums[ref] += weight / (RRF_OFFSET + position)
    return dict(sums)


def augment(frame, visible):
    rank_based = tuple(item.ref for item in frame.ordered())
    policy_based = domain_lane(frame, visible)
    fused = reciprocal(((LEXICAL_WEIGHT, rank_based), (DOMAIN_WEIGHT, policy_based)))
    for ref, normal in fused.items():
        previous = frame.citeable_clauses.get(ref)
        listing = visible[ref]
        if previous is None:
            claim_facts = listing.claim_facts | {'starts': listing.starts, 'ends': listing.ends, 'field': listing.field,
                                     'keywords': listing.keywords, 'matched': []}
        else:
            claim_facts = previous.claim_facts
        methods = tuple(method for method, ordering in (('term', rank_based), (DOMAIN_LABEL, policy_based)) if ref in ordering)
        frame.citeable_clauses[ref] = BenefitClause(ref, listing.label, listing.group, claim_facts | {'recall': methods}).vote('rank_fusion', normal * RRF_OFFSET)
    frame.reimbursement_trace['recall'] = {'terms': len(rank_based), DOMAIN_LABEL: len(policy_based)}


def check_covered_nights(record, minimum):
    measured = record.claim_facts.get('covered_nights')
    if measured is None:
        return None
    minimum = number(minimum, 'min_covered_nights', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (3.0 + clearance)
    return 0.3 * ratio, {'units': '晚', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_refund_wait(record, maximum):
    measured = record.claim_facts.get('refund_wait')
    if measured is None:
        return None
    maximum = number(maximum, 'maximum_refund_wait', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (6.0 + clearance)
    return 0.37 * ratio, {'units': 'days', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_receipts_recent(record, minimum):
    measured = record.claim_facts.get('receipts_recent')
    if measured is None:
        return None
    minimum = number(minimum, 'minimum_receipt_count', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.36 * ratio, {'units': '张', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}


def operational_constraints(frame):
    checks = (
        ('min_covered_nights', check_covered_nights, 'covered_nights'),
        ('maximum_refund_wait', check_refund_wait, 'refund_wait'),
        ('minimum_receipt_count', check_receipts_recent, 'receipts_recent'),
    )
    filtered = [(field, evaluator, metric, frame.demand.claim_facts[field]) for field, evaluator, metric in checks
                if field in frame.demand.claim_facts]
    if not filtered:
        return
    for ref, entry in list(frame.citeable_clauses.items()):
        explanations = dict(entry.claim_facts.get('criteria', {}))
        credibility = []
        for field, verify, metric, value in filtered:
            admissible = verify(entry, value)
            if admissible is None:
                frame.reject(ref, metric + '_constraint')
                break
            weight, proof = admissible
            explanations[field] = proof | {'field': metric, 'stage': 'reimbursement_notes'}
            credibility.append(weight)
        else:
            frame.citeable_clauses[ref] = entry.vote('reimbursement_notes_measurements', sum(credibility), criteria=explanations)



def authoritative_policy_rows(frame, releases):
    effective = frame.demand.claim_facts.get('expense_at',frame.demand.at)
    clock = min(effective,frame.demand.at)
    county = frame.demand.claim_facts.get('county')
    requested_counties = {county} if isinstance(county,str) else set(county or ())
    by_series = {}
    for release in releases:
        rule_date = release.claim_facts.get('effective_at')
        family_id = release.claim_facts.get('benefit_family')
        geography = set(release.claim_facts.get('counties',()))
        if not family_id or rule_date is None or rule_date>clock:
            continue
        if requested_counties and not requested_counties.issubset(geography):
            continue
        marker = (rule_date,release.ref)
        by_series[family_id] = max(marker,by_series.get(family_id,(-1,'')))
    return {ref for _,ref in by_series.values()}

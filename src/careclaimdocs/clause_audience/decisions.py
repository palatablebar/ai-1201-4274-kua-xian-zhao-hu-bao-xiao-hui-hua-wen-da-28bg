from collections import defaultdict

from ..schema import number
from .contracts import applicable


def authorizations(frame, policies):
    by_class = defaultdict(list)
    principal = frame.demand.actor
    for lease in applicable(frame, policies):
        if principal in lease.values['actors'] or '*' in lease.values['actors']:
            by_class[lease.values['target']].append(lease)
    allow = set()
    for target, matches in by_class.items():
        if all(lease.values['allowed'] for lease in matches):
            allow.add(target)
    return allow


def evaluate_audience(frame, policies):
    permitted = authorizations(frame, policies)
    for reference, option in list(frame.citeable_clauses.items()):
        bracket = option.claim_facts.get('access_class')
        if bracket not in permitted:
            frame.reject(reference, 'benefit_acl')
            continue
        frame.citeable_clauses[reference] = option.vote('benefit_permission', .08)




def check_intake_nights(record, minimum):
    measured = record.claim_facts.get('intake_nights')
    if measured is None:
        return None
    minimum = number(minimum, 'minimum_intake_nights', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.31 * ratio, {'units': '晚', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_privacy_depth(record, minimum):
    measured = record.claim_facts.get('privacy_depth')
    if measured is None:
        return None
    minimum = number(minimum, 'min_privacy_review', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.35 * ratio, {'units': 'grade', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_external_receipts(record, maximum):
    measured = record.claim_facts.get('external_receipts')
    if measured is None:
        return None
    maximum = number(maximum, 'max_external_receipts', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (3.0 + clearance)
    return 0.28 * ratio, {'units': '张', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_signature_delta(record, maximum):
    measured = record.claim_facts.get('signature_delta')
    if measured is None:
        return None
    maximum = number(maximum, 'max_signature_delta', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (4.0 + clearance)
    return 0.29 * ratio, {'units': 'days', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}


def operational_constraints(frame):
    checks = (
        ('minimum_intake_nights', check_intake_nights, 'intake_nights'),
        ('min_privacy_review', check_privacy_depth, 'privacy_depth'),
        ('max_external_receipts', check_external_receipts, 'external_receipts'),
        ('max_signature_delta', check_signature_delta, 'signature_delta'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'clause_audience'}
            credibility.append(weight)
        else:
            frame.citeable_clauses[ref] = entry.vote('clause_audience_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_audience(frame, policies)

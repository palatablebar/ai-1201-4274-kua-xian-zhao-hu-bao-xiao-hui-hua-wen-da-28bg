from collections import defaultdict

from ..schema import instant
from ..schema import number
from .contracts import applicable


def evaluate_editions(frame, policies):
    settings = applicable(frame, policies)
    if not settings:
        return
    rule = settings[0]
    requested_at = instant(frame.demand.claim_facts.get('expense_at', frame.demand.at), 'expense_at')
    reference_time = min(requested_at, frame.demand.at, rule.values['ceiling'])
    group_versions = defaultdict(list)
    for ref, entry in list(frame.citeable_clauses.items()):
        issue = entry.claim_facts.get(rule.values['field'])
        family = entry.claim_facts.get('benefit_family', '')
        if not family or type(issue) is not int or issue > reference_time:
            frame.reject(ref, 'benefit_superseded')
        else:
            group_versions[family].append((issue, ref))
    for revisions in group_versions.values():
        latest = max(issue for issue, _ in revisions)
        for index, (issue, ref) in enumerate(sorted(revisions, key=lambda item: (-item[0], item[1]))):
            if index >= rule.values['tenure']:
                frame.reject(ref, 'benefit_superseded')
                continue
            penalty = (latest - issue) / max(1, reference_time - issue)
            frame.citeable_clauses[ref] = frame.citeable_clauses[ref].vote('benefit_timeline', rule.weight * (1 - penalty),
                                                           edition_stamp=issue)




def check_transition_days(record, maximum):
    measured = record.claim_facts.get('transition_days')
    if measured is None:
        return None
    maximum = number(maximum, 'max_transition_days', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (10.0 + clearance)
    return 0.33 * ratio, {'units': 'days', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_reimbursement_floor(record, minimum):
    measured = record.claim_facts.get('reimbursement_floor')
    if measured is None:
        return None
    minimum = number(minimum, 'min_benefit_floor', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (18.0 + clearance)
    return 0.33 * ratio, {'units': '元', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_form_revision_gap(record, maximum):
    measured = record.claim_facts.get('form_revision_gap')
    if measured is None:
        return None
    maximum = number(maximum, 'max_form_gap', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (6.0 + clearance)
    return 0.32 * ratio, {'units': 'days', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_approved_nights(record, minimum):
    measured = record.claim_facts.get('approved_nights')
    if measured is None:
        return None
    minimum = number(minimum, 'min_approved_nights', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.29 * ratio, {'units': '晚', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}


def operational_constraints(frame):
    checks = (
        ('max_transition_days', check_transition_days, 'transition_days'),
        ('min_benefit_floor', check_reimbursement_floor, 'reimbursement_floor'),
        ('max_form_gap', check_form_revision_gap, 'form_revision_gap'),
        ('min_approved_nights', check_approved_nights, 'approved_nights'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'policy_transition'}
            credibility.append(weight)
        else:
            frame.citeable_clauses[ref] = entry.vote('policy_transition_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_editions(frame, policies)

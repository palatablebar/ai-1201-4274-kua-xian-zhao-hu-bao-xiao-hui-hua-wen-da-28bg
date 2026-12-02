from ..schema import phrase, strings, text
from ..schema import number
from .contracts import applicable


def evaluate_eligibility(frame, policies):
    settings = applicable(frame, policies)
    if not settings:
        return
    county_citations = settings[0]
    for reference, entry in list(frame.citeable_clauses.items()):
        offered = set(county_citations.values['offers'])
        defaults = county_citations.values['requires']
        requested = frame.demand.claim_facts.get('county', defaults)
        if isinstance(requested, str):
            requested = (requested,)
        needed = set(strings(requested, 'county', lambda value, name: phrase(text(value, name))))
        supported = set(entry.claim_facts.get('counties', ())) & offered
        absent = sorted(needed - supported)
        if absent:
            if supported or not county_citations.values['unknown']:
                frame.reject(reference, 'county_not_covered')
                continue
            frame.benefit_exclusions['unverified_capability'] += 1
        points = len(needed & supported) / max(1, len(needed))
        frame.citeable_clauses[reference] = entry.vote('county_fit', points * county_citations.weight,
                                              eligibility=sorted(needed & supported))




def check_supported_counties(record, minimum):
    measured = record.claim_facts.get('supported_counties')
    if measured is None:
        return None
    minimum = number(minimum, 'min_supported_counties', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.28 * ratio, {'units': 'count', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_service_distance(record, maximum):
    measured = record.claim_facts.get('service_distance')
    if measured is None:
        return None
    maximum = number(maximum, 'county_distance_cap', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (25.0 + clearance)
    return 0.33 * ratio, {'units': 'km', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_receipt_days(record, maximum):
    measured = record.claim_facts.get('receipt_days')
    if measured is None:
        return None
    maximum = number(maximum, 'max_receipt_days', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (8.0 + clearance)
    return 0.38 * ratio, {'units': 'days', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_eligible_minutes(record, minimum):
    measured = record.claim_facts.get('eligible_minutes')
    if measured is None:
        return None
    minimum = number(minimum, 'min_care_minutes', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (16.0 + clearance)
    return 0.3 * ratio, {'units': 'min', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}


def operational_constraints(frame):
    checks = (
        ('min_supported_counties', check_supported_counties, 'supported_counties'),
        ('county_distance_cap', check_service_distance, 'service_distance'),
        ('max_receipt_days', check_receipt_days, 'receipt_days'),
        ('min_care_minutes', check_eligible_minutes, 'eligible_minutes'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'county_context'}
            credibility.append(weight)
        else:
            frame.citeable_clauses[ref] = entry.vote('county_context_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_eligibility(frame, policies)

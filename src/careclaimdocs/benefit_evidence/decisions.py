import re

from ..schema import phrase, strings, terms
from ..schema import number
from .contracts import applicable


def quotes(field, benefit_terms, settings):
    candidates = []
    for segment in re.finditer(SENTENCE_PATTERN, field):
        raw = segment.group()
        content = raw.strip()
        if not content:
            continue
        offset = segment.start() + len(raw) - len(raw.lstrip())
        snippet = content[:settings['limit']].rstrip()
        intersections = set(terms(snippet)) & benefit_terms
        if len(intersections) < settings['minimum']:
            continue
        candidates.append((len(intersections), offset, offset + len(snippet), snippet))
    return sorted(candidates, key=lambda quote: (-quote[0], quote[1]))[:settings['sentences']]


def evaluate_citations(frame, policies):
    rules = applicable(frame, policies)
    if not rules:
        for ref in tuple(frame.citeable_clauses):
            frame.reject(ref, 'no_benefit_evidence')
        return
    cited = rules[0]
    additional = strings(frame.demand.claim_facts.get('evidence_terms', []), 'evidence_terms')
    cues = set(frame.benefit_terms) | {word for text in additional for word in terms(text)}
    for ref, passage in list(frame.citeable_clauses.items()):
        version = passage.claim_facts.get('benefit_version')
        fragments = quotes(passage.claim_facts.get('field', ''), cues, cited.values)
        if not fragments or not version:
            frame.reject(ref, 'no_benefit_evidence')
            continue
        citations = [dict(source=ref, version=version, start=start, end=end, excerpt=excerpt)
                     for _, start, end, excerpt in fragments]
        weight = sum(coverage for coverage, _, _, _ in fragments) / max(1, len(cues))
        frame.citeable_clauses[ref] = passage.vote('benefit_evidence', cited.weight * weight, citations=citations)


SENTENCE_PATTERN = '[^。！？;；\\n]+[。！？;；]?'

def check_evidence_lines(record, minimum):
    measured = record.claim_facts.get('evidence_lines')
    if measured is None:
        return None
    minimum = number(minimum, 'min_evidence_lines', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.32 * ratio, {'units': '行', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_reference_stability(record, minimum):
    measured = record.claim_facts.get('reference_stability')
    if measured is None:
        return None
    minimum = number(minimum, 'min_reference_stability', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (24.0 + clearance)
    return 0.31 * ratio, {'units': 'percent', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_exemption_count(record, maximum):
    measured = record.claim_facts.get('exemption_count')
    if measured is None:
        return None
    maximum = number(maximum, 'max_exemptions', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (2.0 + clearance)
    return 0.27 * ratio, {'units': 'count', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_proof_age(record, maximum):
    measured = record.claim_facts.get('proof_age')
    if measured is None:
        return None
    maximum = number(maximum, 'max_proof_age', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (8.0 + clearance)
    return 0.3 * ratio, {'units': 'days', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}


def operational_constraints(frame):
    checks = (
        ('min_evidence_lines', check_evidence_lines, 'evidence_lines'),
        ('min_reference_stability', check_reference_stability, 'reference_stability'),
        ('max_exemptions', check_exemption_count, 'exemption_count'),
        ('max_proof_age', check_proof_age, 'proof_age'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'benefit_evidence'}
            credibility.append(weight)
        else:
            frame.citeable_clauses[ref] = entry.vote('benefit_evidence_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_citations(frame, policies)

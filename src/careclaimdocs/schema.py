from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
import hashlib
import json
import math
import re
import time
import unicodedata


class ContractError(ValueError):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def checksum(value):
    return hashlib.sha256(encode(value).encode('utf-8')).hexdigest()


def phrase(value):
    normalized = unicodedata.normalize('NFKC', value).casefold()
    return ' '.join(normalized.split())


def terms(value):
    return tuple(dict.fromkeys(re.findall(r'[^\W_]+', phrase(value))))


def text(value, field, limit=200):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ContractError('invalid_text', field)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ContractError('invalid_text', field)
    return value.strip()


def key(value, name='key'):
    value = text(value, name, 96)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,95}', value):
        raise ContractError('invalid_key', name)
    return value


def integer(value, name, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ContractError('invalid_integer', name)
    return value


def number(value, name, lower, upper):
    if type(value) not in (float, int) or not lower <= value <= upper:
        raise ContractError('invalid_number', name)
    return float(value)


def choices(value, name, allowed):
    if not isinstance(value, str) or value not in allowed:
        raise ContractError('invalid_choice', name)
    return value


def boolean(value, name):
    if type(value) is not bool:
        raise ContractError('invalid_boolean', name)
    return value


def strings(value, name, normalizer=text):
    if not isinstance(value, (list, tuple)) or len(value) > 32:
        raise ContractError('invalid_list', name)
    return tuple(dict.fromkeys(normalizer(item, name) for item in value))


def instant(value, name):
    return integer(value, name, 0, 32_503_680_000)


def temporal(row):
    begin = instant(row.get('starts', 0), 'starts')
    end = row.get('ends')
    if end is not None and instant(end, 'ends') <= begin:
        raise ContractError('invalid_window', 'ends must be strictly later than starts')
    return begin, end


@dataclass(frozen=True, slots=True)
class BenefitQuestion:
    query: str
    at: int
    actor: str
    scope: str
    limit: int
    claim_facts: dict
    thread: str | None

    @classmethod
    def parse(cls, raw, actor=None):
        unknown = raw.keys() - {'query', 'at', 'actor', 'scope', 'limit', 'facts', 'thread'}
        if unknown:
            raise ContractError('unknown_request_field', min(unknown))
        claim_facts = raw.get('facts', {})
        if not isinstance(claim_facts, dict) or len(claim_facts) > 24:
            raise ContractError('invalid_facts', 'facts must be an object with at most 24 fields')
        claimed_actor = raw.get('actor', actor or 'operator')
        if actor is not None and claimed_actor != actor:
            raise ContractError('actor_mismatch', 'the request actor is determined by the gateway')
        return cls(
            text(raw.get('query'), 'query', 480),
            instant(raw.get('at', int(time.time())), 'at'),
            key(claimed_actor, 'actor'),
            key(raw.get('scope', 'desk'), 'scope'),
            integer(raw.get('limit', 5), 'limit', 1, 20),
            validate_request_filters(claim_facts),
            key(raw['thread'], 'thread') if raw.get('thread') is not None else None,
        )


@dataclass(frozen=True, slots=True)
class BenefitClause:
    ref: str
    label: str
    group: str
    claim_facts: dict
    votes: tuple[tuple[str, float], ...] = ()

    @property
    def score(self):
        return math.fsum(weight for _, weight in self.votes)

    def vote(self, name, amount, **updates):
        return replace(self, votes=(*self.votes, (name, amount)), claim_facts=self.claim_facts | updates)

    def deliver(self, fields):
        result = {'ref': self.ref, 'label': self.label, 'group': self.group, 'score': round(self.score, 8),
                  'signals': {key: round(weight, 8) for key, weight in self.votes}}
        result.update({name: self.claim_facts[name] for name in fields if name in self.claim_facts})
        return result


@dataclass(slots=True)
class CountyReview:
    demand: BenefitQuestion
    benefit_terms: tuple[str, ...] = ()
    citeable_clauses: dict[str, BenefitClause] = field(default_factory=dict)
    benefit_exclusions: Counter = field(default_factory=Counter)
    policy_versions: dict = field(default_factory=dict)
    previous_question: dict = field(default_factory=dict)
    feedback: dict = field(default_factory=dict)
    internal: dict = field(default_factory=dict)
    indexed: set[str] | None = None
    withdrawn: set[str] = field(default_factory=set)
    reimbursement_trace: dict = field(default_factory=dict)
    county_citations: list[dict] = field(default_factory=list)

    def __post_init__(self):
        self.benefit_terms = self.benefit_terms or terms(self.demand.query)

    def reject(self, reference, reason):
        if self.citeable_clauses.pop(reference, None) is not None:
            self.benefit_exclusions[reason] += 1

    def ordered(self):
        return sorted(self.citeable_clauses.values(), key=lambda entry: (-entry.score, entry.ref))


def active(row, at):
    return row.starts <= at and (row.ends is None or at < row.ends)



def amount(raw, label, minimum, maximum, precision):
    measurement = number(raw, label, minimum, maximum)
    quantized = round(measurement, precision)
    if abs(quantized - measurement) > 1e-9:
        raise ContractError('invalid_precision', label)
    return quantized


def measurements(raw, name):
    if not isinstance(raw, (list,tuple)) or len(raw) != 3:
        raise ContractError('invalid_dimensions', name)
    return tuple(amount(edge, name, .1, 2000, 2) for edge in raw)


def validate_request_filters(submitted):
    checked = {}
    if 'county' in submitted:
        county = submitted['county']
        checked['county'] = (text(county, 'county', 96) if isinstance(county, str) else strings(county, 'county'))
    if 'expense_at' in submitted:
        expense_at = submitted['expense_at']
        checked['expense_at'] = instant(expense_at, 'expense_at')
    if 'audience_code' in submitted:
        audience_code = submitted['audience_code']
        checked['audience_code'] = text(audience_code, 'audience_code', 120)
    if 'evidence_terms' in submitted:
        evidence_terms = submitted['evidence_terms']
        checked['evidence_terms'] = strings(evidence_terms, 'evidence_terms')
    if 'min_covered_nights' in submitted:
        min_covered_nights = submitted['min_covered_nights']
        checked['min_covered_nights'] = amount(min_covered_nights, 'min_covered_nights', 0, 3650, 0)
    if 'maximum_refund_wait' in submitted:
        maximum_refund_wait = submitted['maximum_refund_wait']
        checked['maximum_refund_wait'] = amount(maximum_refund_wait, 'maximum_refund_wait', 0, 18250, 0)
    if 'minimum_receipt_count' in submitted:
        minimum_receipt_count = submitted['minimum_receipt_count']
        checked['minimum_receipt_count'] = amount(minimum_receipt_count, 'minimum_receipt_count', 0, 10000, 0)
    if 'min_supported_counties' in submitted:
        min_supported_counties = submitted['min_supported_counties']
        checked['min_supported_counties'] = amount(min_supported_counties, 'min_supported_counties', 0, 10000, 0)
    if 'county_distance_cap' in submitted:
        county_distance_cap = submitted['county_distance_cap']
        checked['county_distance_cap'] = amount(county_distance_cap, 'county_distance_cap', 0, 25000, 3)
    if 'max_receipt_days' in submitted:
        max_receipt_days = submitted['max_receipt_days']
        checked['max_receipt_days'] = amount(max_receipt_days, 'max_receipt_days', 0, 18250, 0)
    if 'min_care_minutes' in submitted:
        min_care_minutes = submitted['min_care_minutes']
        checked['min_care_minutes'] = amount(min_care_minutes, 'min_care_minutes', 0, 10000, 2)
    if 'minimum_intake_nights' in submitted:
        minimum_intake_nights = submitted['minimum_intake_nights']
        checked['minimum_intake_nights'] = amount(minimum_intake_nights, 'minimum_intake_nights', 0, 3650, 0)
    if 'min_privacy_review' in submitted:
        min_privacy_review = submitted['min_privacy_review']
        checked['min_privacy_review'] = amount(min_privacy_review, 'min_privacy_review', 0, 10, 0)
    if 'max_external_receipts' in submitted:
        max_external_receipts = submitted['max_external_receipts']
        checked['max_external_receipts'] = amount(max_external_receipts, 'max_external_receipts', 0, 10000, 0)
    if 'max_signature_delta' in submitted:
        max_signature_delta = submitted['max_signature_delta']
        checked['max_signature_delta'] = amount(max_signature_delta, 'max_signature_delta', 0, 18250, 0)
    if 'max_transition_days' in submitted:
        max_transition_days = submitted['max_transition_days']
        checked['max_transition_days'] = amount(max_transition_days, 'max_transition_days', 0, 18250, 0)
    if 'min_benefit_floor' in submitted:
        min_benefit_floor = submitted['min_benefit_floor']
        checked['min_benefit_floor'] = amount(min_benefit_floor, 'min_benefit_floor', 0, 100000, 2)
    if 'max_form_gap' in submitted:
        max_form_gap = submitted['max_form_gap']
        checked['max_form_gap'] = amount(max_form_gap, 'max_form_gap', 0, 18250, 0)
    if 'min_approved_nights' in submitted:
        min_approved_nights = submitted['min_approved_nights']
        checked['min_approved_nights'] = amount(min_approved_nights, 'min_approved_nights', 0, 3650, 0)
    if 'min_evidence_lines' in submitted:
        min_evidence_lines = submitted['min_evidence_lines']
        checked['min_evidence_lines'] = amount(min_evidence_lines, 'min_evidence_lines', 0, 10000, 0)
    if 'min_reference_stability' in submitted:
        min_reference_stability = submitted['min_reference_stability']
        checked['min_reference_stability'] = amount(min_reference_stability, 'min_reference_stability', 0, 100, 3)
    if 'max_exemptions' in submitted:
        max_exemptions = submitted['max_exemptions']
        checked['max_exemptions'] = amount(max_exemptions, 'max_exemptions', 0, 10000, 0)
    if 'max_proof_age' in submitted:
        max_proof_age = submitted['max_proof_age']
        checked['max_proof_age'] = amount(max_proof_age, 'max_proof_age', 0, 18250, 0)
    extras = submitted.keys() - checked.keys()
    if extras:
        raise ContractError('unknown_business_field', min(extras))
    return checked

def extract_measurements(row):
    resolved = {}
    if 'covered_nights' in row:
        covered_nights = row['covered_nights']
        resolved['covered_nights'] = amount(covered_nights, 'covered_nights', 0, 3650, 0)
    if 'refund_wait' in row:
        refund_wait = row['refund_wait']
        resolved['refund_wait'] = amount(refund_wait, 'refund_wait', 0, 18250, 0)
    if 'receipts_recent' in row:
        receipts_recent = row['receipts_recent']
        resolved['receipts_recent'] = amount(receipts_recent, 'receipts_recent', 0, 10000, 0)
    if 'supported_counties' in row:
        supported_counties = row['supported_counties']
        resolved['supported_counties'] = amount(supported_counties, 'supported_counties', 0, 10000, 0)
    if 'service_distance' in row:
        service_distance = row['service_distance']
        resolved['service_distance'] = amount(service_distance, 'service_distance', 0, 25000, 3)
    if 'receipt_days' in row:
        receipt_days = row['receipt_days']
        resolved['receipt_days'] = amount(receipt_days, 'receipt_days', 0, 18250, 0)
    if 'eligible_minutes' in row:
        eligible_minutes = row['eligible_minutes']
        resolved['eligible_minutes'] = amount(eligible_minutes, 'eligible_minutes', 0, 10000, 2)
    if 'intake_nights' in row:
        intake_nights = row['intake_nights']
        resolved['intake_nights'] = amount(intake_nights, 'intake_nights', 0, 3650, 0)
    if 'privacy_depth' in row:
        privacy_depth = row['privacy_depth']
        resolved['privacy_depth'] = amount(privacy_depth, 'privacy_depth', 0, 10, 0)
    if 'external_receipts' in row:
        external_receipts = row['external_receipts']
        resolved['external_receipts'] = amount(external_receipts, 'external_receipts', 0, 10000, 0)
    if 'signature_delta' in row:
        signature_delta = row['signature_delta']
        resolved['signature_delta'] = amount(signature_delta, 'signature_delta', 0, 18250, 0)
    if 'transition_days' in row:
        transition_days = row['transition_days']
        resolved['transition_days'] = amount(transition_days, 'transition_days', 0, 18250, 0)
    if 'reimbursement_floor' in row:
        reimbursement_floor = row['reimbursement_floor']
        resolved['reimbursement_floor'] = amount(reimbursement_floor, 'reimbursement_floor', 0, 100000, 2)
    if 'form_revision_gap' in row:
        form_revision_gap = row['form_revision_gap']
        resolved['form_revision_gap'] = amount(form_revision_gap, 'form_revision_gap', 0, 18250, 0)
    if 'approved_nights' in row:
        approved_nights = row['approved_nights']
        resolved['approved_nights'] = amount(approved_nights, 'approved_nights', 0, 3650, 0)
    if 'evidence_lines' in row:
        evidence_lines = row['evidence_lines']
        resolved['evidence_lines'] = amount(evidence_lines, 'evidence_lines', 0, 10000, 0)
    if 'reference_stability' in row:
        reference_stability = row['reference_stability']
        resolved['reference_stability'] = amount(reference_stability, 'reference_stability', 0, 100, 3)
    if 'exemption_count' in row:
        exemption_count = row['exemption_count']
        resolved['exemption_count'] = amount(exemption_count, 'exemption_count', 0, 10000, 0)
    if 'proof_age' in row:
        proof_age = row['proof_age']
        resolved['proof_age'] = amount(proof_age, 'proof_age', 0, 18250, 0)
    return resolved

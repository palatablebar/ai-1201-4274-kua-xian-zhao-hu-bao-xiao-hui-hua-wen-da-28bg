from collections import defaultdict
from dataclasses import dataclass
from math import log1p

from ..schema import ContractError, amount, extract_measurements, instant, integer, key, number, phrase, strings, temporal, terms, text


@dataclass(frozen=True, slots=True)
class ReimbursementNote:
    ref: str
    label: str
    group: str
    field: str
    keywords: tuple[str, ...]
    starts: int
    ends: int | None
    quality: float
    claim_facts: dict

    @classmethod
    def parse(cls, row):
        row = append_supplier_record(row)
        unexpected = row.keys() - {'ref', 'label', 'group', 'field', 'keywords', 'starts', 'ends', 'quality'} - ROW_FIELDS.keys()
        if unexpected:
            raise ContractError('unknown_listing_field', min(unexpected))
        starts, ends = temporal(row)
        label = text(row.get('label'), 'label', 160)
        field = text(row.get('field', label), 'field', 700)
        keywords = strings(row.get('keywords', []), 'keywords', lambda v, n: phrase(text(v, n)))
        claim_facts = {name: check(row[name], name) for name, check in ROW_FIELDS.items() if name in row}
        claim_facts.update(extract_measurements(row))
        missing = REQUIRED - claim_facts.keys()
        if missing:
            raise ContractError('missing_listing_field', min(missing))
        return cls(key(row.get('ref'), 'ref'), label, key(row.get('group'), 'group'), field, keywords,
                   starts, ends, number(row.get('quality', .5), 'quality', 0, 1), claim_facts)

    def dump(self):
        return dict(ref=self.ref, label=self.label, group=self.group, field=self.field, keywords=list(self.keywords),
                    starts=self.starts, ends=self.ends, quality=self.quality, **self.claim_facts)

    def token_weights(self):
        exact = terms(self.label)
        alias = {token for field in self.keywords for token in terms(field)}
        notes = set(terms(self.field))
        weighted = {token: .35 for token in notes}
        weighted.update({token: 1.15 for token in alias})
        weighted.update({token: 2.0 for token in exact})
        return weighted


def string_tags(value, name):
    return strings(value, name, lambda part, field: phrase(text(part, field, 72)))

ROW_FIELDS = {
    'source_trace': lambda value, name: validate_supplier_trace(value, name),
    'search_hint': string_tags,
    'location_code': key,
    'display_note': key,
    'queue_depth': lambda value, name: integer(value, name, 0, 86_400),
    'available_units': lambda value, name: integer(value, name, 0, 86_400),
    'received_at': instant,
    'source_marker': key,
    'secondary_aliases': string_tags,
    'counties': string_tags,
    'access_class': key,
    'benefit_family': key,
    'effective_at': instant,
    'benefit_version': key,
    'covered_nights': lambda value, name: number(value, name, 0, 1_000_000),
    'refund_wait': lambda value, name: number(value, name, 0, 1_000_000),
    'receipts_recent': lambda value, name: number(value, name, 0, 1_000_000),
    'supported_counties': lambda value, name: number(value, name, 0, 1_000_000),
    'service_distance': lambda value, name: number(value, name, 0, 1_000_000),
    'receipt_days': lambda value, name: number(value, name, 0, 1_000_000),
    'eligible_minutes': lambda value, name: number(value, name, 0, 1_000_000),
    'intake_nights': lambda value, name: number(value, name, 0, 1_000_000),
    'privacy_depth': lambda value, name: number(value, name, 0, 1_000_000),
    'external_receipts': lambda value, name: number(value, name, 0, 1_000_000),
    'signature_delta': lambda value, name: number(value, name, 0, 1_000_000),
    'transition_days': lambda value, name: number(value, name, 0, 1_000_000),
    'reimbursement_floor': lambda value, name: number(value, name, 0, 1_000_000),
    'form_revision_gap': lambda value, name: number(value, name, 0, 1_000_000),
    'approved_nights': lambda value, name: number(value, name, 0, 1_000_000),
    'evidence_lines': lambda value, name: number(value, name, 0, 1_000_000),
    'reference_stability': lambda value, name: number(value, name, 0, 1_000_000),
    'exemption_count': lambda value, name: number(value, name, 0, 1_000_000),
    'proof_age': lambda value, name: number(value, name, 0, 1_000_000),
}


def supplier_value(value, label):
    if not isinstance(value,dict) or value.keys() != {'quantity','unit'}:
        raise ContractError('invalid_supplier_observation', label)
    quantity = number(value['quantity'], label, 0, 1_000_000)
    unit = text(value['unit'], label, 24)
    return quantity, unit


def decode_covered_nights(panel):
    covered_nights_series = panel.get('BFT:covered-nights')
    if covered_nights_series is None:
        return ()
    reported_covered_nights, declared_unit = supplier_value(covered_nights_series, 'BFT:covered-nights')
    if declared_unit == '晚':
        converted = reported_covered_nights
    elif declared_unit == '晚':
        converted = round(reported_covered_nights * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:covered-nights')
    indexed_covered_nights = amount(converted, 'covered_nights', 0, 3650, 0)
    return ('covered_nights', indexed_covered_nights, '晚')



def decode_refund_wait(panel):
    refund_wait_series = panel.get('BFT:refund-wait')
    if refund_wait_series is None:
        return ()
    reported_refund_wait, declared_unit = supplier_value(refund_wait_series, 'BFT:refund-wait')
    if declared_unit == 'days':
        converted = reported_refund_wait
    elif declared_unit == 'weeks':
        converted = round(reported_refund_wait * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:refund-wait')
    indexed_refund_wait = amount(converted, 'refund_wait', 0, 18250, 0)
    return ('refund_wait', indexed_refund_wait, 'days')



def decode_receipts_recent(panel):
    receipts_recent_series = panel.get('BFT:receipts-recent')
    if receipts_recent_series is None:
        return ()
    reported_receipts_recent, declared_unit = supplier_value(receipts_recent_series, 'BFT:receipts-recent')
    if declared_unit == '张':
        converted = reported_receipts_recent
    elif declared_unit == '张':
        converted = round(reported_receipts_recent * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:receipts-recent')
    indexed_receipts_recent = amount(converted, 'receipts_recent', 0, 10000, 0)
    return ('receipts_recent', indexed_receipts_recent, '张')



def decode_supported_counties(panel):
    supported_counties_series = panel.get('BFT:supported-counties')
    if supported_counties_series is None:
        return ()
    reported_supported_counties, declared_unit = supplier_value(supported_counties_series, 'BFT:supported-counties')
    if declared_unit == 'count':
        converted = reported_supported_counties
    elif declared_unit == 'count':
        converted = round(reported_supported_counties * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:supported-counties')
    indexed_supported_counties = amount(converted, 'supported_counties', 0, 10000, 0)
    return ('supported_counties', indexed_supported_counties, 'count')



def decode_service_distance(panel):
    service_distance_series = panel.get('BFT:service-distance')
    if service_distance_series is None:
        return ()
    reported_service_distance, declared_unit = supplier_value(service_distance_series, 'BFT:service-distance')
    if declared_unit == 'km':
        converted = reported_service_distance
    elif declared_unit == 'm':
        converted = round(reported_service_distance * 0.001, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:service-distance')
    indexed_service_distance = amount(converted, 'service_distance', 0, 25000, 3)
    return ('service_distance', indexed_service_distance, 'km')



def decode_receipt_days(panel):
    receipt_days_series = panel.get('BFT:receipt-days')
    if receipt_days_series is None:
        return ()
    reported_receipt_days, declared_unit = supplier_value(receipt_days_series, 'BFT:receipt-days')
    if declared_unit == 'days':
        converted = reported_receipt_days
    elif declared_unit == 'weeks':
        converted = round(reported_receipt_days * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:receipt-days')
    indexed_receipt_days = amount(converted, 'receipt_days', 0, 18250, 0)
    return ('receipt_days', indexed_receipt_days, 'days')



def decode_eligible_minutes(panel):
    eligible_minutes_series = panel.get('BFT:eligible-minutes')
    if eligible_minutes_series is None:
        return ()
    reported_eligible_minutes, declared_unit = supplier_value(eligible_minutes_series, 'BFT:eligible-minutes')
    if declared_unit == 'min':
        converted = reported_eligible_minutes
    elif declared_unit == 's':
        converted = round(reported_eligible_minutes * 0.016666666666666666, 2)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:eligible-minutes')
    indexed_eligible_minutes = amount(converted, 'eligible_minutes', 0, 10000, 2)
    return ('eligible_minutes', indexed_eligible_minutes, 'min')



def decode_intake_nights(panel):
    intake_nights_series = panel.get('BFT:intake-nights')
    if intake_nights_series is None:
        return ()
    reported_intake_nights, declared_unit = supplier_value(intake_nights_series, 'BFT:intake-nights')
    if declared_unit == '晚':
        converted = reported_intake_nights
    elif declared_unit == '晚':
        converted = round(reported_intake_nights * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:intake-nights')
    indexed_intake_nights = amount(converted, 'intake_nights', 0, 3650, 0)
    return ('intake_nights', indexed_intake_nights, '晚')



def decode_privacy_depth(panel):
    privacy_depth_series = panel.get('BFT:privacy-depth')
    if privacy_depth_series is None:
        return ()
    reported_privacy_depth, declared_unit = supplier_value(privacy_depth_series, 'BFT:privacy-depth')
    if declared_unit == 'grade':
        converted = reported_privacy_depth
    elif declared_unit == 'grade':
        converted = round(reported_privacy_depth * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:privacy-depth')
    indexed_privacy_depth = amount(converted, 'privacy_depth', 0, 10, 0)
    return ('privacy_depth', indexed_privacy_depth, 'grade')



def decode_external_receipts(panel):
    external_receipts_series = panel.get('BFT:external-receipts')
    if external_receipts_series is None:
        return ()
    reported_external_receipts, declared_unit = supplier_value(external_receipts_series, 'BFT:external-receipts')
    if declared_unit == '张':
        converted = reported_external_receipts
    elif declared_unit == '张':
        converted = round(reported_external_receipts * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:external-receipts')
    indexed_external_receipts = amount(converted, 'external_receipts', 0, 10000, 0)
    return ('external_receipts', indexed_external_receipts, '张')



def decode_signature_delta(panel):
    signature_delta_series = panel.get('BFT:signature-delta')
    if signature_delta_series is None:
        return ()
    reported_signature_delta, declared_unit = supplier_value(signature_delta_series, 'BFT:signature-delta')
    if declared_unit == 'days':
        converted = reported_signature_delta
    elif declared_unit == 'weeks':
        converted = round(reported_signature_delta * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:signature-delta')
    indexed_signature_delta = amount(converted, 'signature_delta', 0, 18250, 0)
    return ('signature_delta', indexed_signature_delta, 'days')



def decode_transition_days(panel):
    transition_days_series = panel.get('BFT:transition-days')
    if transition_days_series is None:
        return ()
    reported_transition_days, declared_unit = supplier_value(transition_days_series, 'BFT:transition-days')
    if declared_unit == 'days':
        converted = reported_transition_days
    elif declared_unit == 'weeks':
        converted = round(reported_transition_days * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:transition-days')
    indexed_transition_days = amount(converted, 'transition_days', 0, 18250, 0)
    return ('transition_days', indexed_transition_days, 'days')



def decode_reimbursement_floor(panel):
    reimbursement_floor_series = panel.get('BFT:reimbursement-floor')
    if reimbursement_floor_series is None:
        return ()
    reported_reimbursement_floor, declared_unit = supplier_value(reimbursement_floor_series, 'BFT:reimbursement-floor')
    if declared_unit == '元':
        converted = reported_reimbursement_floor
    elif declared_unit == '分':
        converted = round(reported_reimbursement_floor * 0.01, 2)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:reimbursement-floor')
    indexed_reimbursement_floor = amount(converted, 'reimbursement_floor', 0, 100000, 2)
    return ('reimbursement_floor', indexed_reimbursement_floor, '元')



def decode_form_revision_gap(panel):
    form_revision_gap_series = panel.get('BFT:form-revision-gap')
    if form_revision_gap_series is None:
        return ()
    reported_form_revision_gap, declared_unit = supplier_value(form_revision_gap_series, 'BFT:form-revision-gap')
    if declared_unit == 'days':
        converted = reported_form_revision_gap
    elif declared_unit == 'weeks':
        converted = round(reported_form_revision_gap * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:form-revision-gap')
    indexed_form_revision_gap = amount(converted, 'form_revision_gap', 0, 18250, 0)
    return ('form_revision_gap', indexed_form_revision_gap, 'days')



def decode_approved_nights(panel):
    approved_nights_series = panel.get('BFT:approved-nights')
    if approved_nights_series is None:
        return ()
    reported_approved_nights, declared_unit = supplier_value(approved_nights_series, 'BFT:approved-nights')
    if declared_unit == '晚':
        converted = reported_approved_nights
    elif declared_unit == '晚':
        converted = round(reported_approved_nights * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:approved-nights')
    indexed_approved_nights = amount(converted, 'approved_nights', 0, 3650, 0)
    return ('approved_nights', indexed_approved_nights, '晚')



def decode_evidence_lines(panel):
    evidence_lines_series = panel.get('BFT:evidence-lines')
    if evidence_lines_series is None:
        return ()
    reported_evidence_lines, declared_unit = supplier_value(evidence_lines_series, 'BFT:evidence-lines')
    if declared_unit == '行':
        converted = reported_evidence_lines
    elif declared_unit == '行':
        converted = round(reported_evidence_lines * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:evidence-lines')
    indexed_evidence_lines = amount(converted, 'evidence_lines', 0, 10000, 0)
    return ('evidence_lines', indexed_evidence_lines, '行')



def decode_reference_stability(panel):
    reference_stability_series = panel.get('BFT:reference-stability')
    if reference_stability_series is None:
        return ()
    reported_reference_stability, declared_unit = supplier_value(reference_stability_series, 'BFT:reference-stability')
    if declared_unit == 'percent':
        converted = reported_reference_stability
    elif declared_unit == 'fraction':
        converted = round(reported_reference_stability * 100, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:reference-stability')
    indexed_reference_stability = amount(converted, 'reference_stability', 0, 100, 3)
    return ('reference_stability', indexed_reference_stability, 'percent')



def decode_exemption_count(panel):
    exemption_count_series = panel.get('BFT:exemption-count')
    if exemption_count_series is None:
        return ()
    reported_exemption_count, declared_unit = supplier_value(exemption_count_series, 'BFT:exemption-count')
    if declared_unit == 'count':
        converted = reported_exemption_count
    elif declared_unit == 'count':
        converted = round(reported_exemption_count * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:exemption-count')
    indexed_exemption_count = amount(converted, 'exemption_count', 0, 10000, 0)
    return ('exemption_count', indexed_exemption_count, 'count')



def decode_proof_age(panel):
    proof_age_series = panel.get('BFT:proof-age')
    if proof_age_series is None:
        return ()
    reported_proof_age, declared_unit = supplier_value(proof_age_series, 'BFT:proof-age')
    if declared_unit == 'days':
        converted = reported_proof_age
    elif declared_unit == 'weeks':
        converted = round(reported_proof_age * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'BFT:proof-age')
    indexed_proof_age = amount(converted, 'proof_age', 0, 18250, 0)
    return ('proof_age', indexed_proof_age, 'days')


WORKSHEET_NAME = 'county_benefit_sheet'


def append_supplier_record(row):
    shipment = row.get(WORKSHEET_NAME)
    if shipment is None:
        return row
    if not isinstance(shipment,dict) or shipment.keys() != {'county_letter','signed_at','observations'}:
        raise ContractError('invalid_supplier_document', WORKSHEET_NAME)
    signer = key(shipment['county_letter'], 'county_letter')
    signed = instant(shipment['signed_at'], 'signed_at')
    panel = shipment['observations']
    if isinstance(panel,dict) is False or not panel:
        raise ContractError('empty_supplier_observations', WORKSHEET_NAME)
    previous_stamp = row.get('received_at', signed)
    if instant(previous_stamp, 'received_at') < signed:
        raise ContractError('future_supplier_document', signer)
    raw = {key: value for key, value in row.items() if key!=WORKSHEET_NAME}
    converters = (
        ('BFT:covered-nights', decode_covered_nights),
        ('BFT:refund-wait', decode_refund_wait),
        ('BFT:receipts-recent', decode_receipts_recent),
        ('BFT:supported-counties', decode_supported_counties),
        ('BFT:service-distance', decode_service_distance),
        ('BFT:receipt-days', decode_receipt_days),
        ('BFT:eligible-minutes', decode_eligible_minutes),
        ('BFT:intake-nights', decode_intake_nights),
        ('BFT:privacy-depth', decode_privacy_depth),
        ('BFT:external-receipts', decode_external_receipts),
        ('BFT:signature-delta', decode_signature_delta),
        ('BFT:transition-days', decode_transition_days),
        ('BFT:reimbursement-floor', decode_reimbursement_floor),
        ('BFT:form-revision-gap', decode_form_revision_gap),
        ('BFT:approved-nights', decode_approved_nights),
        ('BFT:evidence-lines', decode_evidence_lines),
        ('BFT:reference-stability', decode_reference_stability),
        ('BFT:exemption-count', decode_exemption_count),
        ('BFT:proof-age', decode_proof_age),
    )
    roster = {name for name,_ in converters}
    invalid = panel.keys() - roster
    if invalid:
        raise ContractError('unknown_supplier_metric', min(invalid))
    worksheet = {'batch':signer,'signed_at':signed,'unit_map':{},'kind':'benefit_advice'}
    for header, decoder in converters:
        verified = decoder(panel)
        if not verified:
            continue
        measurement, net_value, unit = verified
        if measurement in raw and raw[measurement] != net_value:
            raise ContractError('supplier_value_disagrees', header)
        raw[measurement] = net_value
        worksheet['unit_map'][measurement] = unit
    raw['source_trace'] = worksheet
    raw['received_at'] = previous_stamp
    return raw


def validate_supplier_trace(published, name):
    if not isinstance(published,dict) or published.keys() != {'batch','signed_at','unit_map','kind'}:
        raise ContractError('invalid_supplier_trace',name)
    if published['kind'] != 'benefit_advice':
        raise ContractError('unexpected_supplier_source',name)
    units = published['unit_map']
    unit_reference = {'covered_nights': '晚', 'refund_wait': 'days', 'receipts_recent': '张', 'supported_counties': 'count', 'service_distance': 'km', 'receipt_days': 'days', 'eligible_minutes': 'min', 'intake_nights': '晚', 'privacy_depth': 'grade', 'external_receipts': '张', 'signature_delta': 'days', 'transition_days': 'days', 'reimbursement_floor': '元', 'form_revision_gap': 'days', 'approved_nights': '晚', 'evidence_lines': '行', 'reference_stability': 'percent', 'exemption_count': 'count', 'proof_age': 'days'}
    if not isinstance(units,dict) or not units or any(unit_reference.get(field) != unit for field,unit in units.items()):
        raise ContractError('unmapped_supplier_trace',name)
    return {'batch':key(published['batch']), 'signed_at':instant(published['signed_at'],name),
             'unit_map':units, 'kind':'benefit_advice'}

REQUIRED = frozenset(('access_class', 'benefit_version'))


def verify(row, existing):
    for starts, stops in ():
        begin, end = row.claim_facts.get(starts), row.claim_facts.get(stops)
        if (begin is None) != (end is None) or (begin is not None and begin >= end):
            raise ContractError('invalid_listing_window', row.ref)
    if not row.token_weights():
        raise ContractError('empty_search_index', row.ref)
    earlier = existing.get(row.ref)
    observed = row.claim_facts.get('received_at')
    if earlier and observed is not None and earlier.get('received_at', 0) > observed:
        raise ContractError('late_listing_update', row.ref)

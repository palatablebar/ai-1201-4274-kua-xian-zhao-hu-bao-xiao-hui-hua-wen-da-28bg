from heapq import heappop, heappush
from dataclasses import replace
import re

from ..schema import ContractError, active, number, phrase, terms, validate_request_filters
from .thresholds import THRESHOLD_FIELDS, parse_thresholds, project_identity


def resolve_glossary(rows, scope, at):
    applicable = [row for row in rows if active(row, at) and row.scope in ('global', scope)]
    applicable.sort(key=lambda row: (-(row.scope == scope), -row.priority, -row.starts, row.ref))
    references = {}
    for row in applicable:
        references.setdefault(row.form, row)
    return references


def resolve_terms(query, glossary, matches, expansion_limit=18):
    # Apply longest spans first and expand descendant terms breadth-first per original text.
    roots = sorted((term for term in glossary if matches(query,term)), key=lambda term:(-len(term),term))
    candidates = [(term,(term,)) for term in roots]
    attached, applied, looped = {}, set(), set()
    visited = set()
    for generation in range(6):
        next_wave = []
        for name, origin in candidates:
            if name in visited:
                continue
            tag = glossary[name]
            visited.add(name)
            applied.add(tag.ref)
            for fragment in tag.expansions:
                if fragment in origin:
                    looped.add(fragment)
                    continue
                if fragment not in attached and len(attached)<expansion_limit:
                    attached[fragment] = generation
                if fragment in glossary and fragment in attached:
                    next_wave.append((fragment,(*origin,fragment)))
        if not next_wave or len(attached)>=expansion_limit:
            break
        candidates = next_wave
    return list(attached), sorted(applied), looped


def bounded_phrase(query, form):
    return re.search(r'(?<!\w)' + re.escape(form) + r'(?!\w)', query) is not None


def rewrite(frame, rows):
    normalized = normalize(frame.demand)
    cleaned = carry_context(frame, normalized)
    cleaned = strip_facets(frame, cleaned)
    resolve_thread_thresholds(frame, normalized)
    dictionary = resolve_glossary(rows, frame.demand.scope, frame.demand.at)
    expansions, triggered, cycles = resolve_terms(cleaned, dictionary, matcher)
    clue_tokens = (token for form in (cleaned, *expansions) for token in terms(form))
    frame.benefit_terms = tuple(dict.fromkeys(clue_tokens))[:40]
    frame.reimbursement_trace['rewritten'] = cleaned
    frame.reimbursement_trace['glossary_rules'] = triggered
    if cycles:
        frame.benefit_exclusions['alias_cycle_stopped'] += len(cycles)
    annotate(frame, normalized, expansions)


def normalize(demand):
    return phrase(demand.query.replace('﹙', ' ').replace('﹚', ' '))


def matcher(query, form):
    return bounded_phrase(query, form) or (len(form) >= 2 and any(ord(c) > 0x2fff for c in form) and form in query)


def annotate(frame, cleaned, expansions):
    if frame.demand.thread and not follow_up(cleaned):
        frame.reimbursement_trace['remember'] = ' '.join(terms(cleaned))[:320]
    if frame.internal.get('carried'):
        frame.reimbursement_trace['continued'] = True

def follow_up(query):
    return query.rstrip('？?。') in ('这一条呢', '同一项呢', '报多少')


def carry_context(frame, cleaned):
    previous_question = frame.previous_question
    if follow_up(cleaned) and previous_question.get('clue') and 0 <= frame.demand.at - previous_question['search_at'] < 900:
        frame.internal['carried'] = True
        frame.reimbursement_trace['remember'] = previous_question['clue']
        return previous_question['clue']
    return cleaned


def resolve_thread_thresholds(frame, normalized):
    """合并本轮门槛与同线程已确认门槛。

    - 自然语言门槛先按语境词定位字段，再读数值；没有语境词绝不猜测，避免
      把同样按天计算的退款等待、票据时限等门槛认错。
    - 同一待遇项目（项目身份一致）内，本轮只改一项门槛时，其余已确认门槛
      继续参与检索筛选；本轮给出的同键门槛覆盖旧值。
    - 改问另一项报销待遇（项目身份不同）时，原项目门槛全部失效，只保留
      本轮显式给出的门槛。
    """
    spoken, spans = parse_thresholds(normalized)
    for field, value in spoken.items():
        if field in frame.demand.claim_facts and frame.demand.claim_facts[field] != value:
            raise ContractError('conflicting_query_measurement', field)
    if not frame.demand.thread:
        if spoken:
            frame.internal['thread_facts'] = spoken
            frame.internal['project'] = project_identity(normalized)
            frame.demand = replace(frame.demand, claim_facts=validate_request_filters(
                frame.demand.claim_facts | spoken))
            frame.reimbursement_trace['thresholds'] = {
                'spoken': sorted(spoken), 'retained': [], 'project': list(frame.internal['project']),
                'reset': False,
            }
            frame.reimbursement_trace['threshold_spans'] = list(spans)
        return

    memory = frame.previous_question or {}
    prior_facts = {key: value for key, value in memory.get('facts', {}).items() if key in THRESHOLD_FIELDS}
    identity = project_identity(normalized)
    frame.internal['project'] = identity
    same_project = bool(identity) and tuple(identity) == tuple(memory.get('project', ()))
    retained = dict(prior_facts) if same_project else {}
    if prior_facts and not same_project:
        frame.reimbursement_trace['threshold_project_reset'] = sorted(prior_facts)
    current = {key: value for key, value in frame.demand.claim_facts.items() if key in THRESHOLD_FIELDS}
    # 历史门槛只作兜底；本轮自然语言与结构化 facts 里的同键门槛覆盖旧值。
    merged = validate_request_filters(retained | current | spoken)
    frame.internal['thread_facts'] = merged
    frame.reimbursement_trace['thresholds'] = {
        'spoken': sorted(set(spoken) | set(current)),
        'retained': sorted(key for key in retained if key not in spoken and key not in current),
        'project': list(identity), 'reset': bool(prior_facts) and not same_project,
    }
    frame.demand = replace(frame.demand, claim_facts=validate_request_filters(
        frame.demand.claim_facts | merged))
    if spans:
        frame.reimbursement_trace['threshold_spans'] = list(spans)



UNIT_TOKENS = {'件': ('件','units'), 'count': ('count','pcs'), 'h': ('h','小时'), 'mm': ('mm','毫米'),
               'Nm3/h': ('nm3/h','标方每小时'), 'kPa': ('kpa','千帕'), 'percent': ('%','％'),
               'Nm': ('nm','牛米'), 'grade': ('grade','级'), 'legs': ('legs','段'), 'days': ('d','天'),
               'records': ('records','条'), 'm': ('m','米'), 'deg': ('°','度'), 'Hz': ('hz','赫兹'),
               'parts': ('parts','份'), 'ratio': ('ratio','倍'), '册': ('册',), 'km': ('km','千米'),
               '张': ('张',), 'kW': ('kw','千瓦'), 'm/s': ('m/s','米每秒'), 'min': ('min','分钟'),
               'C': ('c','℃','摄氏度'), 'cm': ('cm','厘米'), 'kg': ('kg','千克'), 'kg/m3': ('kg/m3','千克每立方米'),
               '元': ('元',), '千元': ('千元',), '百人': ('百人',), '行': ('行',), '个': ('个',),
               '人': ('人',), '处': ('处',), 's': ('s','秒'), 'lph': ('l/h','升每小时'), 'years': ('y','年'),
               'months': ('months','月'), 'N': ('n','牛'), 'ms': ('ms','毫秒'), 'minutes': ('min','分钟'),
               'dB': ('db','分贝'), 'chars': ('chars','字符'), '晚': ('晚','夜')}


def decode_quantity(raw, unit):
    source = phrase(raw)
    accepted = sorted(UNIT_TOKENS[unit], key=len, reverse=True)
    for suffix in accepted:
        if source.endswith(suffix):
            source = source[:-len(suffix)].strip()
            break
    if not re.fullmatch(r'(?:[0-9]{1,7})(?:\.[0-9]{1,4})?', source):
        raise ContractError('invalid_query_measurement', raw)
    return number(float(source), unit, 0, 1_000_000)


MEASUREMENT_FIELDS = {
    'min_covered_nights': '晚',
    'maximum_refund_wait': 'days',
    'minimum_receipt_count': '张',
    'min_supported_counties': 'count',
    'county_distance_cap': 'km',
    'max_receipt_days': 'days',
    'min_care_minutes': 'min',
    'minimum_intake_nights': '晚',
    'min_privacy_review': 'grade',
    'max_external_receipts': '张',
    'max_signature_delta': 'days',
    'max_transition_days': 'days',
    'min_benefit_floor': '元',
    'max_form_gap': 'days',
    'min_approved_nights': '晚',
    'min_evidence_lines': '行',
    'min_reference_stability': 'percent',
    'max_exemptions': 'count',
    'max_proof_age': 'days',
}


def strip_facets(frame, normalized):
    markers = re.compile(r'(?<!\w)([a-z][a-z0-9_]{2,63})\s*[=:]\s*([^ \t,;，；]+)')
    configured = {}
    parts = []
    previous = 0
    for marker in markers.finditer(normalized):
        name, raw = marker.group(1, 2)
        if name not in MEASUREMENT_FIELDS:
            continue
        if name in configured:
            raise ContractError('duplicate_query_measurement', name)
        configured[name] = decode_quantity(raw, MEASUREMENT_FIELDS[name])
        parts.append(normalized[previous:marker.start()])
        previous = marker.end()
    parts.append(normalized[previous:])
    for name, inferred in configured.items():
        if name in frame.demand.claim_facts and frame.demand.claim_facts[name] != inferred:
            raise ContractError('conflicting_query_measurement', name)
    if configured:
        effective = validate_request_filters(configured | frame.demand.claim_facts)
        frame.demand = replace(frame.demand, claim_facts=effective)
        frame.reimbursement_trace['quantities'] = configured
    return phrase(' '.join(parts))

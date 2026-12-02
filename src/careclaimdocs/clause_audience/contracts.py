from dataclasses import dataclass

from ..schema import ContractError, active, boolean, choices, instant, integer, key, number, phrase, strings, temporal, text


@dataclass(frozen=True, slots=True)
class BenefitAudience:
    ref: str
    lane: str
    weight: float
    starts: int
    ends: int | None
    values: dict

    @classmethod
    def parse(cls, row):
        unknown = row.keys() - {'ref', 'lane', 'weight', 'starts', 'ends'} - FIELDS.keys()
        if unknown:
            raise ContractError('unknown_policy_field', min(unknown))
        values = {field: check(row[field], field) for field, check in FIELDS.items() if field in row}
        for missing in sorted(REQUIRED - values.keys()):
            raise ContractError('missing_policy_field', missing)
        begin, end = temporal(row)
        return cls(key(row.get('ref'), 'ref'), key(row.get('lane', 'global'), 'lane'),
                   number(row.get('weight', 1), 'weight', -10, 10), begin, end, values)

    def dump(self):
        return dict(ref=self.ref, lane=self.lane, weight=self.weight, starts=self.starts, ends=self.ends, **self.values)


def applicable(frame, rows):
    lanes = {'global', frame.demand.scope}
    county_citations = [row for row in rows if active(row, frame.demand.at) and row.lane in lanes]
    return sorted(county_citations, key=lambda row: (row.lane != frame.demand.scope, -row.starts, row.ref))


def principals(value, name):
    return strings(value, name, lambda actor, label: actor if actor == '*' else key(actor, label))

FIELDS = {
    'target': key,
    'actors': principals,
    'allowed': boolean,
}

REQUIRED = frozenset(('target', 'actors', 'allowed'))

def verify(row, existing):
    values = row.values
    if not values['actors']:
        raise ContractError('empty_audience', 'at least one principal is required')
    for ref, previous_question in existing.items():
        overlap = (previous_question.get('ends') is None or row.starts < previous_question['ends']) and (row.ends is None or previous_question.get('starts', 0) < row.ends)
        same_scope = previous_question.get('lane', 'global') == row.lane and previous_question.get('target') == values['target'] and previous_question.get('allowed') == values['allowed'] and set(previous_question['actors']) == set(values['actors'])
        if ref != row.ref and overlap and same_scope:
            raise ContractError('overlapping_policy', ref)

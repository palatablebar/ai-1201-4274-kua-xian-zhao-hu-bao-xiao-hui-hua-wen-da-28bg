"""自然语言门槛识别。

追问经常只说“最少 3 晚”“等待 10 天”“票据 7 天内”，而退款等待
（refund_wait）、票据时限（receipt_days）等门槛都按天计算，仅凭数字和
“天/日”无法区分。这里用门槛中文语境词先定位门槛，再解析邻近数值，避免
把“票据 7 天”错认成退款等待而引用错误条款。
"""
from __future__ import annotations

import re

from ..schema import ContractError, phrase, terms, validate_request_filters

# 每个请求门槛字段：(业务语境词, 量词, 方向, 允许仅凭量词识别, 互斥语境词)。
# 同一量词（尤其“天/日”）的多个门槛必须依靠语境词区分；语境词按特异性
# 从高到低登记，解析时先长后短匹配。
# 夜间类门槛共享“晚/夜”量词，必须靠各自专属语境词区分；只有覆盖晚数允许
# 在没有任何语境词时仅凭“晚/夜”识别，因为该量词本身没有跨门槛歧义。
# 互斥语境词用于消除“入住晚数”包含“晚数”这类子串重叠导致的重复认领。
THRESHOLD_DESCRIPTORS = (
    ('minimum_intake_nights', ('入住晚数', '入住天数', '收住晚数', '入住夜数', '收住天数'), ('晚', '夜', '天', '日'), 'min', False, ('核准', '核定', '批准', '覆盖', '照护', '护理')),
    ('min_approved_nights', ('核准晚数', '核定晚数', '批准晚数', '核准夜数', '核准天数'), ('晚', '夜', '天', '日'), 'min', False, ('入住', '收住', '覆盖', '照护', '护理')),
    ('min_covered_nights', ('覆盖晚数', '覆盖夜晚', '照护晚数', '护理晚数', '夜数', '覆盖天数', '至少晚数', '晚数'), ('晚', '夜', '天', '日'), 'min', True, ('入住', '收住', '核准', '核定', '批准')),
    ('max_receipt_days', ('票据时限', '开票时限', '票据期限', '开票期限', '票据天数', '票据时效', '发票时限', '票据', '发票'), ('天', '日'), 'max', False, ('退款', '等待', '到账', '外部', '外地')),
    ('maximum_refund_wait', ('退款等待', '等待退款', '到账等待', '退款时长', '等待时长', '等待期', '退款期', '等待'), ('天', '日'), 'max', False, ('票据', '发票', '开票', '签字', '签署', '转衔', '过渡', '衔接', '证明', '材料', '版本', '修订', '表单')),
    ('max_signature_delta', ('签字时差', '签署时差', '签字间隔', '签署间隔'), ('天', '日'), 'max', False, ()),
    ('max_transition_days', ('转衔时限', '过渡时限', '衔接时限', '转衔天数', '过渡天数'), ('天', '日'), 'max', False, ()),
    ('max_form_gap', ('表单版本间隔', '版本间隔', '表单间隔', '修订间隔'), ('天', '日'), 'max', False, ()),
    ('max_proof_age', ('证明时效', '材料时效', '证明期限', '证明天数', '材料天数'), ('天', '日'), 'max', False, ()),
    ('minimum_receipt_count', ('票据张数', '发票张数', '票据数量', '发票数量', '票据数'), ('张', '份'), 'min', False, ('外部', '外地')),
    ('max_external_receipts', ('外部票据', '外地票据', '外部发票', '外部凭证'), ('张', '份'), 'max', False, ()),
    ('min_supported_counties', ('覆盖县数', '支持县数', '覆盖县份', '县域数量', '覆盖区县数'), ('个', '县'), 'min', False, ()),
    ('county_distance_cap', ('服务距离', '距离上限', '县域距离'), ('公里', '千米', 'km'), 'max', False, ()),
    ('min_care_minutes', ('照护分钟', '护理分钟', '服务分钟', '照护时长'), ('分钟', '分'), 'min', False, ()),
    ('min_privacy_review', ('隐私审查', '隐私评审', '隐私审核等级', '隐私等级'), ('级',), 'min', False, ()),
    ('min_benefit_floor', ('报销下限', '待遇下限', '最低报销额', '报销额度下限'), ('元',), 'min', False, ()),
    ('min_evidence_lines', ('佐证行数', '证据行数', '材料行数', '佐证条数'), ('行', '条'), 'min', False, ()),
    ('min_reference_stability', ('引用稳定度', '参考稳定度', '稳定度'), ('%', '％', '百分比'), 'min', False, ()),
    ('max_exemptions', ('豁免次数', '免除次数', '豁免数', '豁免项数'), ('次', '项'), 'max', False, ()),
)

# 只允许携带门槛字段进入会话状态；county、expense_at 等身份/时间字段不随门槛继承。
THRESHOLD_FIELDS = frozenset(item[0] for item in THRESHOLD_DESCRIPTORS)

_DIRECTION_WORDS = ('不超过', '不低于', '不小于', '不高于', '最少', '至少', '最多', '至多',
                    '下限', '上限', '最低', '最高')
_DIGIT = r'[0-9]+(?:\.[0-9]+)?|[零〇一二两三四五六七八九十百千万点]+'
# 数值与语境词之间只允许方向词/连接词，不许越过句读或另一个数字，防止
# “退款等待 7 天 票据时限 12 天”里票据门槛读到退款的 7。
_GAP = r'(?:' + '|'.join(_DIRECTION_WORDS) + r'|达到|以内|之内|内|以下|以上|为|是)?\s*'
_CLAUSE_BREAK = '，。；,;'
_CN_DIGITS = {'零': 0, '〇': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5,
              '六': 6, '七': 7, '八': 8, '九': 9}
# 门槛片段剥除后残留的连接/方向虚词，不属于待遇项目身份。
_STOP_TOKENS = frozenset(('内', '以内', '之内', '以下', '以上', '为', '是', '达到', '及', '和', '与'))


def chinese_number(text):
    text = text.strip()
    if re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', text):
        return float(text) if '.' in text else int(text)
    if '点' in text:
        whole, fraction = text.split('点', 1)
        base = chinese_number(whole) if whole else 0
        tail = ''.join(str(_CN_DIGITS[char]) for char in fraction if char in _CN_DIGITS)
        return float(f'{base}.{tail}') if tail else float(base)
    total, section, current = 0, 0, 0
    for char in text:
        if char in _CN_DIGITS:
            current = _CN_DIGITS[char]
        elif char == '十':
            section += current if current else 1
            current = 0
        elif char in ('百', '千'):
            section += (current if current else 1) * (100 if char == '百' else 1000)
            current = 0
        elif char == '万':
            section = (section + current) * 10000
            total += section
            section, current = 0, 0
    return total + section + current


def _within_clause(text, start, end):
    return not any(mark in text[start:end] for mark in _CLAUSE_BREAK)


def _find_numbers(alias, units, normalized):
    unit = '(?:' + '|'.join(sorted(units, key=len, reverse=True)) + ')?'
    alias_group = '(?:' + '|'.join(sorted(alias, key=len, reverse=True)) + ')'
    direction = '(?:' + '|'.join(_DIRECTION_WORDS) + r')?'
    # 只接受“语境词在前、数值在后”的语序（票据时限 7 天内、退款等待不超过
    # 10 天）。不做“数值在前、语境词在后”的匹配，否则“退款等待 7 天 票据
    # 时限 12 天”里前一个数字会越过间隔拼到后一个门槛上。纯“最少 3 晚”这类
    # 无歧义夜间表达由 parse_thresholds 的量词兜底单独处理。
    suffix = re.compile(alias_group + _GAP + direction + r'\s*(' + _DIGIT + r')\s*' + unit)
    return [match for match in suffix.finditer(normalized)
            if _within_clause(normalized, match.start(), match.end())]


def parse_thresholds(query):
    """从自然语言问句提取门槛字段，返回 (门槛 facts, 命中片段)。

    纯“天/日”量词本身不绑定任何门槛：没有语境词命中时返回空字典，绝不按
    量词猜测——这是“票据时限/退款等待都按天算”时防止认错门槛的关键。
    唯一允许只靠量词识别的是覆盖晚数（晚/夜），因为“晚”在夜间门槛之外
    没有其他按天歧义。
    """
    normalized = phrase(query)
    parsed = {}
    spans = []
    used = []

    def admit(field, match, specific, blockers):
        if any(match.start() < end and match.end() > start for _owner, start, end in used):
            # 该文本区间已被第一遍的专属匹配占用，量词兜底不再重复认领。
            return
        if not specific:
            window = normalized[max(0, match.start() - 6): match.end() + 6]
            if any(blocker in window for blocker in blockers):
                return
        if field in parsed:
            # 同一字段在不同位置出现两次是有歧义的重复门槛，必须拒绝。
            raise ContractError('duplicate_query_measurement', field)
        value = float(chinese_number(match.group(1)))
        parsed[field] = int(value) if value.is_integer() else value
        spans.append(match.group(0))
        used.append((field, match.start(), match.end()))

    # 第一遍：专属语境词命中。先按区间去重——同一文本区间可能同时被泛化别名
    # （覆盖晚数的“晚数”）和专属词（入住晚数）命中，只保留最长的专属匹配，
    # 从根上避免子串重叠造成的重复认领或误报歧义。
    specific_matches = []
    for field, alias, units, _direction, _fallback, _blockers in THRESHOLD_DESCRIPTORS:
        for match in _find_numbers(alias, units, normalized):
            specific_matches.append((match.start(), match.end(), -len(match.group(0)), field, match))
    selected = []
    occupied = []
    for start, end, _neglen, field, match in sorted(specific_matches):
        if any(start < used_end and end > used_start for used_start, used_end in occupied):
            continue
        occupied.append((start, end))
        selected.append((field, match))
    for field, match in selected:
        admit(field, match, True, ())

    # 第二遍：仅覆盖晚数允许脱离语境词，仅凭无歧义的“晚/夜”量词兜底。
    for field, alias, units, _direction, unit_fallback, blockers in THRESHOLD_DESCRIPTORS:
        if not unit_fallback:
            continue
        for bare in re.finditer(r'(?:' + '|'.join(_DIRECTION_WORDS) + r')?\s*(' + _DIGIT + r')\s*[晚夜]', normalized):
            admit(field, bare, False, blockers)

    if not parsed:
        return {}, ()
    # 复用统一的取值范围/精度校验。
    return validate_request_filters(parsed), tuple(dict.fromkeys(spans))


def project_identity(query):
    """待遇项目身份：去掉门槛表达后，剩余实义词即项目线索。

    同线程内项目身份一致才沿用已确认门槛；改问另一项报销待遇时身份不同，
    原项目的门槛全部失效。
    """
    normalized = phrase(query)
    _facts, spans = parse_thresholds(normalized)
    remainder = normalized
    for span in sorted(spans, key=len, reverse=True):
        remainder = remainder.replace(span, ' ')
    leftovers = [token for token in terms(remainder)
                 if token not in _STOP_TOKENS and not re.fullmatch(r'\d+(?:\.\d+)?', token)]
    return tuple(dict.fromkeys(leftovers))

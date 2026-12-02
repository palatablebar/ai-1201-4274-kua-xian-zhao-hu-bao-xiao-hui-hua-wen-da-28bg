# 规则和回归索引

## 功能模块

| 模块 | 使用者动作 | 入口 | 核心文件 | 回归测试 |
|---|---|---|---|---|
| M1 claim_terms | 组合词条按业务域和有效期解析，再沿别名展开。 | `claim_terms.service` | `src/careclaimdocs/claim_terms/rewrite.py` `src/careclaimdocs/claim_terms/contracts.py` | `tests/test_claim_terms.py` |
| M2 reimbursement_notes | 维护倒排索引，并把业务域的独立召回与词语召回做秩融合。 | `reimbursement_notes.service` | `src/careclaimdocs/reimbursement_notes/retrieval.py` `src/careclaimdocs/reimbursement_notes/contracts.py` | `tests/test_reimbursement_notes.py` |
| M3 county_context | 县域经办仅处理覆盖区出具的说明 | `county_context.service` | `src/careclaimdocs/county_context/decisions.py` `src/careclaimdocs/county_context/contracts.py` | `tests/test_county_context.py` |
| M4 clause_audience | 含细分报销待遇的条款按人允许引用 | `clause_audience.service` | `src/careclaimdocs/clause_audience/decisions.py` `src/careclaimdocs/clause_audience/contracts.py` | `tests/test_clause_audience.py` |
| M5 policy_transition | 费用日期不能使用发布晚于费用发生的政策 | `policy_transition.service` | `src/careclaimdocs/policy_transition/decisions.py` `src/careclaimdocs/policy_transition/contracts.py` | `tests/test_policy_transition.py` |
| M6 benefit_evidence | 保留出处原文区间和对应报销版本 | `benefit_evidence.service` | `src/careclaimdocs/benefit_evidence/decisions.py` `src/careclaimdocs/benefit_evidence/contracts.py` | `tests/test_benefit_evidence.py` |
| M7 claim_answer | 按交付门槛生成业务动作，附参考数据和诊断。 | `claim_answer.service` | `src/careclaimdocs/claim_answer/publication.py` `src/careclaimdocs/claim_answer/contracts.py` | `tests/test_claim_answer.py` |

## 边界回归

| 编号 | 业务边界 | 处理位置 | 测试 |
|---|---|---|---|
| TRAP-54 | 更新词条后下一次检索使用新展开。 | `src/careclaimdocs/claim_terms/rewrite.py` | `tests/test_claim_terms.py::TestBusinessRules::test_replacement_drops_previous_expansion` |
| TRAP-50 | 两个召回通道用名次合并，重复候选未重复占位。 | `src/careclaimdocs/reimbursement_notes/retrieval.py` | `tests/test_reimbursement_notes.py::TestBusinessRules::test_reciprocal_ranking` |
| TRAP-42 | 未来版本及撤回记录被排除。 | `src/careclaimdocs/reimbursement_notes/retrieval.py` | `tests/test_reimbursement_notes.py::TestBusinessRules::test_visibility_clock` |
| TRAP-43 | 没有可交付候选时给出空动作和原因。 | `src/careclaimdocs/claim_answer/publication.py` | `tests/test_claim_answer.py::TestBusinessRules::test_empty_decision` |
| TRAP-53 | 同条业务记录重放时其他写请求不会改写结果；重排在预期版本中确定。 | `src/careclaimdocs/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_request_does_not_inherit_previous_candidates` |
| TRAP-26 | 两个调用方不能用同一旧版本各自推进发布。 | `src/careclaimdocs/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_stale_revision_does_not_publish` |
| TRAP-14 | 同一批内重复业务键被一并隔离。 | `src/careclaimdocs/claim_terms/service.py` | `tests/test_claim_terms.py::TestBusinessRules::test_reject_duplicate_references` |
| TRAP-45 | 引用的开区间位置准确保留了多字节与组合字符。 | `src/careclaimdocs/benefit_evidence/decisions.py` | `tests/test_benefit_evidence.py::TestBusinessRules::test_source_character_offsets` |

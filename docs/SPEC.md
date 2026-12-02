# 跨县照护报销会话问答接口与数据契约

县域说明倒排 → 人员可见域 → 替代版适用日期 → 可核对的报销答复。同一查询固定读一个 SQLite 版本。配置表不变时，发布复用之前的模块版本；倒排只复制原有效切片并替换受影响的键。

## 业务请求

- `POST /api/ask-benefit` 接受 `query`、`scope`、`limit`、`facts` 及可选 `thread`。`query` 最长 480 个字符，结果量上限 20。样本业务字段为 `county`, `expense_at`, `min_covered_nights`, `min_supported_counties`, `min_privacy_review`。
- 同 `thread` 内按“待遇项目身份”维护已确认门槛：问句剥掉门槛表达后的实义词即项目身份。项目身份一致时，本轮只改一项门槛，其余已确认门槛仍参与检索筛选，本轮同键门槛覆盖旧值；改问另一项报销待遇（身份不同）时，原项目门槛全部失效，只保留本轮显式门槛。门槛状态随 `lookups` 落库，进程重启后仍可继承，并按 actor/scope 隔离。
- 自然语言门槛先按中文语境词定位字段再读数值（如“退款等待 7 天”→`maximum_refund_wait`、“票据时限 12 天内”→`max_receipt_days`）。退款等待、票据时限、签字时差等都按天计算，纯“天/日”量词不绑定任何门槛，没有语境词命中绝不猜测，避免认错门槛引错条款；“晚/夜”无歧义，可仅凭量词识别覆盖晚数。同字段在一句中重复出现按 `duplicate_query_measurement` 拒绝。
- 答复先核对本次生效的每项门槛：`context.threshold_evidence` 给出 `requested`、已找到原文出处的 `sourced`、缺出处的 `missing_source` 与 `complete`；`context.evidence.missing` 逐项列出没有任何达标条款能提供原文出处的门槛。达标条款的 `criteria` 保留每项门槛的字段、观测值、请求值和所属阶段。
- `POST /api/releases` 接受 `command`、`expected`、`reason`、按模块传递的 `operations`、`withdrawals` 或独立 `restore`。每项变更全量替换同键记录，`{"ref":"物料标识","delete":true}` 删除原记录。相同命令重试返回原回执；以同一标识提交不同内容返回 409。
- `GET /api/status` 返回已提交的版本号、当前模块摘要和最近 15 次发布。每条查询也记录版本、请求者和结果数量。有效期及窗口为 `[starts, ends)`，时间字段按 UTC 秒处理，样本用独立重放时钟。
- 结果信用度与候选筛选属于业务规则。主要文本通道以标题、别名和原文的命中权重结合当前可见集合的逆文档频率打分；另一条按业务字段独立召回。秩融合对每路第 r 位累加 `权重 / (常数 + r)`，同分按记录号。窗口、权限、禁用和版本条件仍能淘汰命中项。

## 发布表字段

| 模块表 | 职责 | 字段 |
|---|---|---|
| `claim_terms` | 组合词条按业务域和有效期解析，再沿别名展开；识别自然语言门槛并按线程维护同项目门槛状态。 | `form`, `expansions`, `scope`, `priority` |
| `reimbursement_notes` | 维护倒排索引，并把业务域的独立召回与词语召回做秩融合。 | `label`, `group`, `field`, `keywords`, `location_code`, `quality`, `counties`, `access_class`, `benefit_family`, `effective_at`, `benefit_version`, `covered_nights`, `refund_wait`, `receipts_recent`, `supported_counties`, `service_distance`, `receipt_days`, `eligible_minutes`, `intake_nights`, `privacy_depth`, `external_receipts`, `signature_delta`, `transition_days`, `reimbursement_floor`, `form_revision_gap`, `approved_nights`, `evidence_lines`, `reference_stability`, `exemption_count`, `proof_age` |
| `county_context` | 县域经办仅处理覆盖区出具的说明 | `offers`, `requires`, `unknown` |
| `clause_audience` | 含细分报销待遇的条款按人允许引用 | `target`, `actors`, `allowed` |
| `policy_transition` | 费用日期不能使用发布晚于费用发生的政策 | `field`, `ceiling`, `tenure` |
| `benefit_evidence` | 保留出处原文区间和对应报销版本 | `sentences`, `minimum`, `limit` |
| `claim_answer` | 按交付门槛生成业务动作，附参考数据和诊断。 | `group_cap`, `min_score` |

## 异常与恢复

单行时间区间倒置、重复业务键、已删除记录重复删或同一作用域内规则重叠时，发布回执登记原因码，保留同批其他有效变更。
通过 `restore` 指向已提交版本，系统提交一个新的发布号。撤回登记及当前的权限或禁用表继续生效，可由发布者单独调整。
查询降级统一由相同业务路径输出。无匹配时 `result` 为空，`context.decision` 返回带 `no_action` 的结论。

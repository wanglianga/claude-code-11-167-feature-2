# 建设企业合同条款协商平台

面向建设工程合同的多角色条款协商与文书交换系统：采购经办起草、法务记录内部风险与修改意见（私域）、
业务批准人批准后才能把正式回稿发给对方模拟账号；对方在本地收件模拟端理解并处理
**整稿（FULL）** 与 **变更包（DELTA）** 两种规范，可提条款修改、整稿接受或拒绝。
系统以**稳定条款 id** 为条款身份、以**具名变量**和**显式条款引用标记**组织合同，
提供内容差异 + 受影响引用同屏对照、原子化多操作回包、双方同稿接受快照绑定、
历史接受完整稿还原、撤回/退出与完整事实时间线。

> 边界声明：平台内全部合同条款、主体、金额、期限与交易安排均为**虚构商业约定**，
> 不推断任何真实法律效力；系统不接入、不调用任何电子签服务。数据存储于本机 SQLite，
> 内置四个本地模拟账号，不连接外部网络业务系统（仅安装依赖时使用配置的镜像源）。

---

## 一、一键启动

### 方式 A：Docker Compose（推荐，交付物已包含 Dockerfile / docker-compose.yml）

```bash
# 在项目根目录（含 Dockerfile 与 docker-compose.yml）执行
docker compose up --build
# 浏览器打开
http://localhost:8000
```

- 容器内多阶段构建：Node 22 构建 React+TS 前端 → Python 3.12 + FastAPI 运行；
  FastAPI 直接托管 `frontend/dist`，单端口 8000 提供页面与 `/api`。
- SQLite 数据与协商事实持久化在宿主机 `./data/platform.db`（compose 卷挂载 `/app/data`）。
- 容器自带健康检查 `GET /api/health`。
- 停止：`docker compose down`（数据保留在 `./data`）；彻底重置：`rm -f data/platform.db*` 后重新启动。

### 方式 B：本地开发/运行（容器内已预装指定运行时）

```bash
# 一键脚本：建 venv、装依赖、类型检查+构建前端、启动 FastAPI（监听 0.0.0.0:8000）
bash scripts/start_local.sh
# 然后访问 http://localhost:8000
```

或手动分步：

```bash
# 后端（Python 3.12）
cd backend
/opt/python-3.12/bin/python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
.venv/bin/uvicorn app.main:app --app-dir . --host 0.0.0.0 --port 8000

# 前端（另开终端；Node 22）
cd frontend
/opt/node-22/bin/npm install --registry=https://registry.npmmirror.com \
  --cache /tmp/cc-npm-cache --no-audit --no-fund
/opt/node-22/bin/npm run typecheck   # 可选：TS 严格检查
/opt/node-22/bin/npm run build       # 产出 dist，由 FastAPI 托管
# 开发热更新模式：npm run dev（Vite 5173，已把 /api 代理到 127.0.0.1:8000）
```

> 本环境 npm 默认缓存 `/home/node/.npm` 对当前用户只读时，安装请加 `--cache /tmp/cc-npm-cache`。

启动后：

- 平台首页（React）：<http://localhost:8000/>
- FastAPI 自动 OpenAPI 文档（本项目为全栈，非强制，但已附带）：<http://localhost:8000/docs>
- 健康检查：<http://localhost:8000/api/health>

---

## 二、测试账号（本地模拟，密码统一 `demo1234`）

| 角色 | 用户名 | 密码 | 显示名/身份 | 主要权限 |
| --- | --- | --- | --- | --- |
| 采购经办 | `officer` | `demo1234` | 王立业 · 华晟建设采购部 | 起草/编辑条款与变量、提交审核、发送正式稿、撤回提案、采纳回稿、我方接受、定稿 |
| 法务 | `legal` | `demo1234` | 李慎言 · 法务部 | 记录**内部私域**风险与修改意见、出具法务结论；不可见/不进入外部文书 |
| 业务批准人 | `approver` | `demo1234` | 赵宏图 · 工程管理中心 | 批准/要求修改（批准绑定工作代次+内容哈希）、确认定稿 |
| 对方模拟账号 | `counterparty` | `demo1234` | 陈慕白 · 宏基建设集团（本地收件模拟端） | 查看来件、回读核验、原子应用整稿/变更包、构建回稿、接受/拒绝、清除基线/请求补整稿、还原接受稿 |
| 外部顾问（指定接收） | `counsel` | `demo1234` | 沈砚秋 · 明衡律师事务所（受限合同外审·本地模拟） | 仅可见法务指定给自己的别名外审文书；导入实际审阅文件并回读、锚定外部条号/摘要提交意见、查看本人回件状态；无任何合同写权限 |
| 外部顾问（未被指定） | `counsel2` | `demo1234` | 顾清言 · 衡达律师事务所（受限外审·本地模拟） | 同顾问角色；未被授权指定时访问任何外审文书均 403，用于验证接收人隔离 |

登录页提供六张角色卡片（含两位外部顾问），点击即可一键登录；前端把 `account_id` 存于 localStorage 并以
`X-Account-Id` 请求头标识会话（纯本地模拟，无真实鉴权体系）。外部顾问登录后首页自动进入「受限合同外审」顾问工作台，
且被内部页面的角色拦截引导到 `/ext`。

**建议人工走查路径**：用 `officer` 打开种子合同《宏基建设产业园一期工程施工合同（协商稿）》
（8 条示范条款，含“违约期限 ↔ 交付日定义”联动与一条预置法务备注）→ 提交审核 →
换 `legal` 记录风险并清风险 → 换 `approver` 批准 → 回 `officer` 发送整稿/变更包 →
换 `counterparty` 进入「对方收件模拟端」应用、查看差异、发起回稿或接受 →
双方接受同一哈希稿 → `approver/officer` 在「定稿预览」确认定稿并还原历史接受。
也可直接进入顶部「演示与自检」页一键复现全部规定场景。

**受限合同外审建议走查路径**：用 `legal` 登录进入顶部「受限合同外审」→
查看样例《华晟建设产业园二期工程付款与验收专项施工合同》（10 条，法务仅授权原 2/4/8/10 条，
原 8 引用原 5 定义且挂批准摘要 `SUM-FLOOR-01`）与已出具的 `ER-2026-0001`（别名映射：外部第 1/2/3/4 条
= 原第 2/4/8/10 条，外部第 3 条即原 8）→ 点「预览/映射」查看实际导出正文、私有映射与字节扫描 →
换 `counsel` 登录，导入送达文件/下载 JSON·TXT·DOCX，对外部第 3 条、第 1 条先后提交两条意见
（可用「引用整条」保证片段核验），并试一次「越权锚定外部第 5 条 / 绕过别名声称原第 3 条」（应被 422 拒绝）→
换回 `officer` 在「顾问意见与采用」打开意见，查看映射还原与金额漂移对照，填写取舍并把候选应用到工作稿 →
回 `legal` 新建第二范围授权（增补原第 6 条发票税务）并出具 `ER-2026-0002`（新映射 M2：外部第 3 条=原 6）→
以 `counsel` 对旧文书迟回「外部第 3 条」（仍按 M1 还原到原 8）→ `legal` 撤销主授权，验证撤权闸门与披露保留 →
在「规定场景与报告」点「一键运行外审全流程演示」复现全部 10 阶段 70 项检查与对应矩阵。

---

## 三、题目要求的落实方式（对照）

### 1. 稳定条款身份、显式引用与具名变量

- 每条条款有合同内稳定 `id`（如 `cl_breach`、`ip_c4`，新建条款可用 UUID/自定义 id）；
  页面上的“第 N 条”永远由**当前顺序**推导。中间插条、上下移、重排都不改旧 id。
- 正文只认两种显式标记，结构化解析，**不做全文同义词搜索猜测**：
  - 变量：`⟦v:key⟧`，渲染为“值+单位”。`amount`/`term` 变量在模型与校验中保证
    **只有一个明确值与单位**（数值校验、单位必填）；所有使用位置由标记解析并列出来源条款。
  - 引用：`⟦r:条款id⟧`，渲染为“第N条《标题》”，N 实时按顺序计算；重排后标签变化被显式列为受影响引用。
- 删除被引用定义不会静默清理引用：残留 `⟦r:已删id⟧` 产生 `E_DANGLING_REF`，
  提交审核/发送被 `INTEGRITY_BLOCKED` 阻断；必须改写引用或恢复定义后才能生效。

### 2. 两种文书交换规范（`app/protocol.py`）

- **整稿包 `format=full`**：自足携带规范化完整 Doc（标题/双方/全部变量/全部条款）+
  `document_hash`（规范化 JSON 的 sha256）。对方无需旧文件即可核全文；代价是每轮重复未改段落，
  对照页会逐字符给出实际差异，可发现夹带的未列变化。
- **变更包 `format=delta`**：只携带 `baseline{content_hash, clause_ids, variable_keys}` 与
  稳定操作 `ops`（`add/update/delete/reorder/var_set`）及 `result_hash`。
  应用时在深拷贝上执行并收集**全部**问题；基线哈希不符、目标缺失、重排集合不一致、
  结果哈希不符或校验失败 → 返回 `ATOMIC_APPLY_FAILED(422)` 并列全部问题，
  **原稿与基线不变，绝不应用半份组合**。
- 首轮发送强制整稿建立共同基线；对方清除基线后增量被 `E_BASELINE_MISSING` 拦截，
  必须补送自足完整稿（规模场景中为 10000 字）并回读核验后才能继续。
- 所有包都经过“真实生成 → 序列化 → 重新解析 → 应用/重建 → 哈希比对”的回读核验。

### 3. 审核闸门与私域隔离

- 状态机：`drafting → negotiating → ready_to_finalize（双方同哈希接受齐备）→ finalized`，
  另有 `terminated`（任一方退出）。
- 发送正式稿的硬闸门：① 工作稿完整性无 error；② 存在与**当前 `work_revision` + 当前内容哈希**
  匹配的 `decision=approved` 审核轮次（提交→法务结论→批准）。批准后任何编辑使代次/哈希变化，批准自动失效。
- 法务备注/审核记录只在内部详情接口返回；对方视角接口只含交换包、公开接受/拒绝与外部事实时间线；
  文书包载荷、快照文档、下载内容在生成侧就不含备注。`scripts/verify_http.py` 用对方账号做了
  全表面标记扫描与越权 403 验证。

### 4. 接受绑定确定稿、历史可还原、改稿另开协商

- 接受必须指向一方持有的、哈希自洽且校验通过的完整快照；下载/查看包只写 `package_downloaded` 事实，
  不产生接受；没有“同意某评论即接受全约”的路径。
- 就绪判定取合同最新快照哈希 `H*`，要求 A、B 两侧都存在对 `H*` 的接受；齐备才置 `ready_to_finalize`。
- 任一方之后发送新版/回稿（产生新哈希）或采纳回稿并编辑，状态回到 `negotiating`；
  旧接受行保留并标记 `superseded`，事实时间线不删轮、不伪装一直同意。
- 定稿记录绑定 `a_acceptance_id`、`b_acceptance_id`、定稿文档哈希；定稿后编辑/发包被冻结。
- 「定稿预览」页列出全部接受记录，每条可凭 `snapshot_id` 打开当时的完整合同并做哈希核验。

### 5. 并发与撤回/退出

- 发包接口用 `BEGIN IMMEDIATE` + 合同 `work_revision` 乐观锁（请求带 `base_revision`）：
  两个会话同时出具正式版时恰好一个成功，另一个收到 `409 WORK_REVISION_CONFLICT`，只产生一份发包事实。
- 双方未齐备接受时，我方州可撤回 outbound 提案（`withdrawn`）；已发送事实、对方已应用/已回应全部保留，
  已撤回包不能再应用。
- 任一账号可退出协商（填写原因），合同 `terminated` 后所有写操作冻结，历史只读可查。

### 6. 规定规模与字数口径（真实计量，非估算）

规模电池用 100 条、每条 Python 码点长度恰好 100 的语料，五轮每轮改两条（新文本仍恰好 100 字）：

| 路径 | 初稿 | 五轮 | 条款文字合计 | 包元数据 |
| --- | --- | --- | --- | --- |
| 整稿 FULL | 10000 字（1 个自足包） | 每轮整稿 10000 字 ×5 | **60000 字** | 每轮序列化包约 15550 字符（含结构/哈希，单独统计） |
| 增量 DELTA | 10000 字整稿 | 每轮仅 2 条改文 200 字 ×5 = **1000 字** | **11000 字** | 每轮变更包约 1730 字符（含 100 个基线 id/操作信封，单独统计） |

另测：清除基线后增量被阻 → 补送 **10000 字**整稿回读通过 → 原增量原子应用且结果哈希一致。
报告中每个包都有 `payload_chars`（`canonical_json` 序列化字符数）与条款文字量两个口径。

### 7. 页面交付

- `Login` 四角色登录；`Contracts` 工作台/新建（故事/百条/空白模板）与状态总览。
- `Editor`：稳定条款列表（序号/稳定 id/变量引用角标/悬空标记、上下移、删除确认）、
  条款编辑与标记插入工具栏、实时 token 渲染预览、变量表与使用位置跳转、
  引用边图与校验问题、法务私域备注、交换记录与撤回、差异对照弹窗、
  发送弹窗（格式选择/闸门提示/并发冲突处理/结果计量）、退出。
- `Review`：审核轮次、法务结论与备注、业务批准/要求修改（绑定代次哈希）。
- `Inbox`（角色自适应）：对方端基线状态/清基线/补全请求、来件阅读与回读核验、
  原子应用、应用后差异、接受/拒绝、可视化回稿操作构建器（add/update/delete/var_set + 格式选择）；
  我方侧 inbound 包对照、**稳定 id 三方合并采纳**（保留插条、同改冲突上报）或整份替换、拒绝。
- `Compare`：任意两快照选择对照，渲染实际字符级差异、增删、序号重排表、变量变更与使用位置、受影响引用。
- `Final`：双方接受卡片、就绪/定稿横幅、权威完整合同渲染、全部历史接受与一键还原。
- `Demo`：一键运行 64 项后端检查、双路计量卡片、八场景逐项检查明细与演示合同跳转、单场景执行。

### 8. 受限合同外审：别名编排成稿协议（`app/extreview.py` + `app/ext_service.py` + `pages/ExtReview.tsx`）

业务只请外部顾问审付款与验收；未授权的底价条款不得藏在 Word 批注或 JSON 字段里一起发出，
顾问回来说「第 3 条」也不能直接改原合同第 3 条。本系统在既有平台上新增一条**独立的受限外审轨道**
（独立数据表 `ext_*`、独立文书号与映射、独立顾问角色 `counsel`，不连接真实邮箱或律师服务）。

**编排决策（开发者选定，唯一成稿协议）**：题目给出两种条号编排——
① 原号模式（保留原稳定条号、未授权位置放中性占位，回件易回原号但会暴露“共 10 条、6 个未给位置与相对结构”，
且错误信息/占位提示有写出秘密标题的风险）；② **别名模式（本实现选定）**：只把获准条款按外部顺序编连续号
（外部第一条…第 N 条），条款内引用与批准摘要别名一致改写，最少披露隐藏结构；代价是每次出具必须保存
**本次独立私有映射**，回件严格按该映射还原、不按当前位置套改。系统只生成别名规范文书
（`cc-ext-review-alias/1.0`），界面不提供模式切换按钮，也不把选择当默认选项；原号/占位模式仅在设计对照中说明。

样例合同固定 10 条（`ct_ext_review_demo`，`CT-EXT-2026-017`），法务样例授权仅原 **2、4、8、10** 可读；
原 8（`ec08`《结算付款与验收挂钩》）引用原 5（`ec05`《价格术语与受控底价定义》，含秘密变量
`ext_floor_amount=8,600,000元` 与 CANARY 标记），法务批准必要摘要 `SUM-FLOOR-01` 闭合。
主文书 `ER-2026-0001` 的私有映射 M1 为：外部 1→原2(`ec02`)、外部 2→原4(`ec04`)、
**外部 3→原8(`ec08`)**、外部 4→原10(`ec10`)；正文中原引用同步改写为「第1条《付款条件与进度款》」
「第2条《竣工验收程序》」与摘要别名《定义摘要一…》，并剥除条款自带的原条号前缀（如「8.1」），
避免正文首 token 泄露原位置。

全链路贯通且每环都有真实执行与核验：

1. **申请授权**：法务指定接收顾问（`counsel`/`counsel2`）、审阅用途、可提意见范围
   （付款节点/验收程序/结算衔接/发票税务/附则五类）、有效期（默认 14 天），并对 10 条逐条决定
   批准/不授权、为引用秘密定义的条款挂载批准摘要；授权落 `ext_authorizations`/`ext_auth_clauses`。
2. **真实裁剪**：投影只取获准条款文本与法务允许的变量值；未授权正文、秘密变量值、内部法务备注、
   Word 元数据/批注、JSON 隐藏字段、附件索引、编辑历史组成的「源头风险面」（`ext_source_bundles`）
   在投影阶段就不被读取入产物。导出三种**真实文件**：JSON 规范件（带可见核心 sha256）、渲染 TXT、
   用 stdlib zipfile 生成的最小合法 DOCX（仅安全核心属性，无批注/自定义属性）。界面黑块遮挡不作为脱敏手段。
3. **引用检查**：别名节点图做未解析/循环检测（`E_SUMMARY_CYCLE`/`E_ALIAS_UNRESOLVED`/`E_REF_NO_SUMMARY`）；
   摘要链循环或不足以理解时，依赖该链的获准条款改列**待补授权**并从出具件剔除，绝不猜隐藏含义、
   不偷带整段原文。演示中 `SUM-CYC-A↔SUM-CYC-B` 环与断链摘要均被实测拦截。
4. **文件回读**：出具前对产物做 `readback_artifact`（哈希一致、外部号连续、无残留 `⟦r/⟦v/⟦x⟧` 标记）；
   顾问端可「导入平台送达文件」或选择本地下载的 JSON 上传（重新解析+协议标识+哈希+归属核验）。
5. **顾问意见与映射还原**：意见必须锚定本件外部条号/摘要别名并附与出具文本一致的引用片段；
   服务端按**该文书自己的映射**还原到原稳定条款（两次 canonical 意见各还原核验一次）。
   越界外部号 → `422 EXT_ANCHOR_UNKNOWN`；绕过别名直接声称 `original_no/target_clause_id`
   → `422 EXT_ALIAS_BYPASS`；错引 → `EXT_QUOTE_MISMATCH`；非指定顾问 → `403 EXT_NOT_DESIGNATED`；
   顾问调用既有条款 PATCH → `403 FORBIDDEN_ROLE`（顾问从未有合同写接口）。
6. **变范围与迟回**：再次批准别的范围（样例第二范围增补原 6 发票税务）必须生成**新授权号
   `AUTH-EXT-2026-0002` 与新文书号 `ER-2026-0002`、新映射 M2**（外部 3→原6 `ec06`、外部 4→原8）；
   旧顾问回件永远归旧文书。于是同一「外部第 3 条」在 M1/M2 分别指向原 8/原 6，而正式合同当前
   原第 3 条是未授权的 `ec03`——三方同号不同合同，迟回意见按 `doc_seq`（非秒级时间戳）判定
   `late_after_scope` 并仍按 M1 还原到原 8，不按当前位置套改。
7. **原文漂移与内部采用**：外审期间经办把原 2 第一期进度款金额 3,000,000→3,200,000；
   内部对照按「出具时可见文本 vs 当前原文按同一映射重投影」做字符级 diff，回件保留原意见与原引用、
   并列差异；经办在意见弹窗中做采纳/修改采纳/不采纳并填写**原条款标记命名空间内的完整候选文本**，
   经既有 `update_clause` 闸门（经办权限 + work_revision 递增 + facts 留痕）才写入工作稿；
   顾问侧没有任何直接覆盖正式合同的路径。
8. **撤权**：法务撤销授权即置其全部文书 `revoked`：停止新领取/下载/导入与新意见提交（`409 EXT_DOC_REVOKED`）；
   撤销前已合法下载/导入的副本，其**实际披露清单**（可见片段、字符数、扫描结果、说明）仍可查，
   系统不删除已发出文件、不承诺收回副本；旧意见、映射与事件全部保留；另一范围的 `ER-2026-0002` 不受影响。
   别名模式的错误信息/占位提示也不写出任何秘密标题。
9. **隐私核验口径**：对每份文书的 JSON 规范串、TXT、DOCX 原始字节与抽取文本、全部顾问回件
   共 13 个产物面跑秘密目录扫描（8 个 CANARY + 底价数值两种写法 + 秘密短语 + 两个未授权条款真实标题），
   结果**零命中**；同时对源头风险面+全部原条款+内部备注做阴性对照，确认目录能命中全部 11 类秘密
   （扫描有效而非空扫）；顾问账号 overview/详情响应另做塑形扫描且不含 `original_clause_id/mapping` 等私有字段。
   **文件哈希只证明完整性，不作为隐私证明。**

交付页面 `ExtReview.tsx`（导航「受限合同外审」，路由 `/ext`）按角色自适应：
- 法务/经办/批准人：授权与逐条矩阵+摘要批准+引用检查结果、文书列表与「预览/映射/扫描」四标签弹窗、
  三格式下载、意见还原对照弹窗（漂移 diff + 取舍 + 候选应用 + 跳转编辑器）、撤权弹窗、事实时间线、
  「规定场景与报告」一键演示（70 项检查 + 5 项附加检查、10 阶段、5 行一一对应矩阵、13 产物面扫描明细）。
- 顾问：指定文书卡片、撤销披露态、导入/上传/下载、别名文书阅读、锚点意见表单（含「引用整条」）、
  本人回件状态、越权试改自检按钮。

后端自检：`python -m app.ext_verifier`（75/75）；HTTP 端到端：`scripts/verify_ext_review.py`（64/64）。

---

## 四、验证方式与**实际执行结果**

本仓库交付前已在当前容器内实际执行以下验证（结论只描述实际跑过的结果）：

1. **后端进程内协议/场景电池**
   ```bash
   cd backend && .venv/bin/python -m app.verifier
   # 结果：overall_ok=True，64/64 checks 通过，8 个场景全部 PASS，退出码 0
   ```
   覆盖：规模双路字数与回读/基线补全（20）、偷换交付日定义+原子反例（8）、
   删定义悬空拦截与解决（6）、插条旧位置稳定合并（7）、并发出具乐观锁（3）、
   泄露扫描与越权（5）、接受后再改/还原/再定稿（10）、撤回与退出（5）。
   原始报告可在 `POST /api/demo/verify` 的 JSON 中查看（页面「演示与自检」按钮同一入口）。

2. **HTTP 端到端（对运行中的 uvicorn，含真实外部视角）**
   ```bash
   # 先启动后端（见上），再：
   /opt/python-3.12/bin/python3 scripts/verify_http.py http://127.0.0.1:8000
   # 结果：26/26 PASS，HTTP_VERIFY_ALL_PASS，退出码 0
   ```
   含：健康检查、无账号 401、四账号登录与错误密码 401、`/api/demo/verify` 64/64、
   以 `counterparty` 账号扫描泄露演示合同的详情/列表/全部包/下载原文均无 `LEAK-MARKER`、
   对方写法务备注/改条款 403、SPA 与构建资源托管 200。

3. **前端工程**
   ```bash
   cd frontend && npm run typecheck   # tsc --noEmit，退出码 0（含新增 ExtReview.tsx）
   cd frontend && npm run build       # vite build 成功：index.js 322.25 kB(gzip 104.61 kB)，CSS 33.16 kB(gzip 7.25 kB)
   ```
   构建产物由 FastAPI 托管并经 curl 验证 `/`（返回新 bundle）、深链 `/ext` 与 `/contract/<id>/edit`
   （SPA 回退 200）、`/assets/index-*.js`（200，344,779 字节）可访问，bundle 中包含「受限合同外审」页面。

4. **后端编译**：`python -m compileall backend/app` 通过；Docker Compose 配置为标准 v3 兼容语法
   （本评测容器内无 docker 二进制，未在本机执行 `docker compose build`；Dockerfile 按
   Node 22 Alpine + Python 3.12 Slim 多阶段编写，依赖源已按环境约束配置镜像，`.dockerignore`
   忽略宿主 `frontend/dist` 但构建阶段在镜像内重新 build 并 `COPY --from=web`）。

5. **受限外审进程内电池（本轮新增，最终代码实际执行）**
   ```bash
   cd backend && .venv/bin/python -m app.ext_verifier
   # 结果：overall_ok=True，75/75 checks 通过（ext_demo 70 项 + DOCX/事实表/种子 5 项附加），退出码 0
   ```
   10 个阶段全部 PASS：种子与 M1 映射、顾问导入与三格式下载、越权/绕过/跨顾问/写权限拦截（8 个拒绝）、
   金额漂移、第二范围 M2、迟回按 M1 还原、取舍应用、循环/断链摘要、撤权闸门与披露保留、
   13 个产物面字节扫描零命中+源头阴性对照、5 行一一对应矩阵与还原计数（ER-0001=3、ER-0002=2）。
   原始报告可由 `POST /api/ext-review/verify` 查看（页面「运行外审自检电池」同一入口）；
   纯叙事编排入口为 `POST /api/ext-review/demo/run`（70/70）。

6. **受限外审 HTTP 端到端（对运行中的 uvicorn，含真实登录与外部顾问视角）**
   ```bash
   # 先启动后端（或 bash scripts/start_local.sh），再：
   /opt/python-3.12/bin/python3 scripts/verify_ext_review.py http://127.0.0.1:8000
   # 结果：64/64 PASS，HTTP_EXT_REVIEW_ALL_PASS，退出码 0
   ```
   含四账号登录、`/api/ext-review/verify` 75/75、重置样例、法务内部风险面可见性对照、
   顾问 overview/产物/三种下载的秘密扫描与映射字段检查、两条意见还原、三类越权 4xx、
   第二授权/ER-0002/M2 映射、迟回 M1 还原、经办取舍与候选应用、撤权 409 与披露保留、
   新范围隔离、SPA 托管。

7. **基线 HTTP 回归（在加入外审子系统后的最终代码与已构建 dist 上复跑）**
   ```bash
   /opt/python-3.12/bin/python3 scripts/verify_http.py http://127.0.0.1:8000
   # 结果：26/26 PASS，HTTP_VERIFY_ALL_PASS，退出码 0（含 SPA 与构建资源托管检查）
   ```
   基线 `app/verifier.py` 64 项电池与八场景未改动；`reset_demo_data` 已级联清理 `ext_*` 表与外审文件目录，
   两套自检互不污染（外审脚本自行 `/demo/reset` 重建 `ct_ext_review_demo`）。

> 说明：当前工作区 `data/platform.db` 保留了一次完整自检后的数据库（含干净种子示范合同
> `CT-2026-001` 与各演示场景合同）；在「演示与自检」页运行全部自检会重置并重建带
> `demo_tag` 的场景合同，不影响种子合同与手工创建的合同。删除 `data/platform.db*` 重启即恢复仅种子状态。

---

## 五、目录结构

```
/workspace/167
├── Dockerfile                 # 多阶段构建（前端 build + FastAPI 运行）
├── docker-compose.yml         # 一键启动 + 数据卷 + 健康检查
├── .dockerignore / .gitignore
├── README.md
├── scripts/
│   ├── start_local.sh         # 本地一键启动（venv+npm+typecheck+build+uvicorn）
│   ├── verify_http.py         # 基线 HTTP 端到端验证（stdlib，26 项）
│   └── verify_ext_review.py   # 受限外审 HTTP 端到端验证（stdlib，64 项）
├── data/                      # SQLite 事实库（运行时生成，compose 卷挂载）；data/ext_files 存外审 DOCX/TXT
├── backend/
│   ├── requirements.txt       # fastapi / uvicorn[standard] / pydantic
│   └── app/
│       ├── main.py            # FastAPI 路由、异常处理、SPA 托管、/docs、启动种子
│       ├── db.py              # SQLite schema（含 ext_* 七表）、连接、六个账号与种子
│       ├── protocol.py        # 协商协议引擎：标记/校验/渲染/diff/包生成/原子应用/三方合并/规模语料
│       ├── services.py        # 协商业务状态机、权限闸门、事务、角色塑形、接受/定稿、演示数据重置
│       ├── verifier.py        # 协商轨道 64 项自检电池（8 场景 + 双路计量）
│       ├── extreview.py       # 外审核心引擎：10 条样例/秘密目录/别名投影/循环闭合/TXT·DOCX/字节扫描/映射还原
│       ├── ext_service.py     # 外审服务层：授权/摘要/出具/导入/意见还原/漂移/取舍采用/撤权/角色塑形/种子
│       ├── ext_routes.py      # /api/ext-review/* 路由（APIRouter）
│       ├── ext_demo.py        # 全流程确定性演示编排（10 阶段 70 检查 + 对应矩阵）
│       └── ext_verifier.py    # 外审自检入口（75 项 = 70 演示 + 5 附加），供 CLI 与 /verify
└── frontend/
    ├── package.json / vite.config.ts / tsconfig.json / index.html
    └── src/
        ├── main.tsx / App.tsx / auth.tsx / api.ts / protocol.ts / download.ts / types.ts / styles.css
        ├── components/        # ui、DiffView、Toast
        └── pages/             # Login Contracts Editor Review Inbox Compare Final Demo ExtReview(受限外审)
```

---

## 六、主要 API（完整契约见 `/docs` OpenAPI）

- 认证：`GET /api/accounts`、`POST /api/auth/login`、`GET /api/me`（请求头 `X-Account-Id`）
- 合同：`GET/POST /api/contracts`、`GET /api/contracts/{id}`（按角色塑形）、
  `POST /api/contracts/{id}/exit`、`GET .../timeline`、`GET .../readiness`、`GET .../acceptances`
- 编辑：`POST /api/contracts/{id}/clauses`、`PATCH/DELETE /api/contracts/{id}/clauses/{clid}`、
  `POST .../clauses/{clid}/move`、`POST .../clauses/reorder`、
  `POST/PATCH/DELETE /api/.../variables[...]`、`GET .../validation`、`GET .../working-diff`
- 审核私域：`POST .../review/submit`、`POST .../notes`、`PATCH /api/notes/{nid}`、
  `POST /api/reviews/{rid}/legal-decide`、`POST /api/reviews/{rid}/approve`
- 交换：`POST .../packages`（body `{format:"full|delta", base_revision, note}`）、
  `GET /api/packages/{pid}`、`GET /api/packages/{pid}/download`、`POST /api/packages/{pid}/apply`、
  `POST .../inbox/clear-baseline`、`POST .../baseline-request`、
  `POST .../counter-reply`、`POST .../full-reply`、`POST /api/packages/{pid}/reject`、
  `POST /api/packages/{pid}/adopt`、`POST .../withdraw/{pid}`
- 接受/定稿：`POST .../accept`（body 可带 `snapshot_id`）、`POST .../finalize`
- 版本：`GET .../snapshots`、`GET /api/snapshots/{sid}`、`GET .../compare/{left}/{right}`
- 自检：`POST /api/demo/reset`、`POST /api/demo/verify`、`POST /api/demo/scenario/{name}`
- 受限外审（`/api/ext-review`，请求头同样为 `X-Account-Id`）：
  `GET /overview`（按角色塑形：内部返回授权/文书/映射/意见/事件/风险面；顾问仅返回指定文书与本人意见）、
  `GET /consultants`、`POST /summaries`（法务批准摘要）、`POST /authorizations`（法务建授权+逐条矩阵）、
  `GET /authorizations/{id}`、`POST /authorizations/{id}/check`（引用闭合/循环/待补授权预检）、
  `POST /authorizations/{id}/revoke`、`POST /docs`（按授权出具别名文书，含扫描/回读/落盘）、
  `GET /docs/{doc_no}`（内部含私有映射；顾问按指定关系塑形，撤销后不返回产物正文）、
  `GET /docs/{doc_no}/artifact`、`GET /docs/{doc_no}/download?fmt=json|txt|docx`、
  `POST /docs/{doc_no}/import`（导入平台送达件回读）、`POST /import-file`（原始字节上传本地 JSON 核验）、
  `POST /docs/{doc_no}/opinions`（顾问提交锚点意见并按本次映射还原）、
  `GET /opinions?doc_no=`、`GET /opinions/{oid}`、
  `POST /opinions/{oid}/triage`（经办取舍+候选文本）、`POST /opinions/{oid}/apply-candidate`（写入工作稿）、
  `GET /events`、`POST /demo/reset`、`POST /demo/run`（70 项全流程报告）、`POST /verify`（75 项电池）。

错误响应统一为 `{ok:false,error:{code,message,details}}`；外审典型码：`EXT_ANCHOR_UNKNOWN/EXT_ALIAS_BYPASS/
EXT_QUOTE_MISMATCH/EXT_NOT_DESIGNATED(403)/EXT_DOC_REVOKED/EXT_VALIDITY_EXPIRED(409)/
EXT_NO_READY_CLAUSE/EXT_PRIVACY_SCAN_BLOCKED/EXT_FILE_PARSE/EXT_FILE_MISMATCH(422)`。

---

## 七、故障排查

- **8000 端口被占**：`pkill -f "uvicorn app.main:app"` 或换端口 `bash scripts/start_local.sh 8010`。
- **npm EACCES（/home/node/.npm 属主 root）**：所有 npm 命令加 `--cache /tmp/cc-npm-cache`。
- **pip 慢**：已按环境配置使用清华源；Dockerfile 内通过 `PIP_INDEX_URL` 指定。
- **想重置全部演示数据**：页面「演示与自检」→ 运行全部自检（只清 `demo_tag` 合同）；
  或停止服务后删除 `data/platform.db*`，重启自动建表并播种四个账号与种子故事合同。
- **前端开发模式跨域**：`npm run dev` 的 Vite 已配置 `/api → http://127.0.0.1:8000` 代理；
  生产模式由 FastAPI 同源托管，无跨域问题。

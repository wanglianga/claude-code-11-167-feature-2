"""受限合同外审 —— 成稿协议核心引擎（纯函数，无 IO / 无网络）。

本任务开发者选定的**唯一成稿协议**：别名编排模式（alias）
`cc-ext-review-alias/1.0`。

设计要点（对应题目约束）：
1. 法务逐条授权可读条款；出具的外审文书只含获准条款，按外部顺序连续编号
   （外部第一条…第 N 条），与原合同稳定条号脱钩。
2. 获准条款若引用未授权定义，只能使用**法务明确批准的必要摘要**，并把引用
   与摘要别名一致改写为 `⟦x:别名节点⟧`；摘要链无法闭合 / 存在循环引用时，
   该条款列为「待补授权」，绝不自动猜隐藏含义，也绝不偷带原文。
3. 每次出具独立的外审文书号 + 本次私有映射（外部号 ↔ 原稳定条款 id/原号）。
   映射只保存在服务端内部表，**不进入导出文件、不进入顾问侧响应**；
   顾问回件严格按本次映射还原，不按当前位置套改。
4. 导出是真实裁剪后的文书（JSON 规范件 / 渲染 TXT / 最小合法 DOCX），
   未授权正文、变量原值、内部批注、Word 元数据/批注、附件索引、编辑历史
   等源头风险面在投影阶段就不进入产物；隐私结论以「实际产物字节/文本
   对秘密目录的扫描」为准，文件哈希只证明完整性，不作为隐私证明。
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

from . import protocol as P

PROJECT_ROOT = Path(__file__).resolve().parents[2]
EXT_FILES_DIR = PROJECT_ROOT / "data" / "ext_files"

EXT_SPEC = "cc-ext-review-alias/1.0"
RETURN_SPEC = "cc-ext-review-return/1.0"
MODE_ALIAS = "alias"

# 别名引用标记（外审文书内部命名空间），区别于原协议的 ⟦r:id⟧ / ⟦v:key⟧。
# 节点允许冒号（条款稳定节点形如 CL:ec02），故字符类包含 ':'。
XREF_RE = re.compile(r"⟦x:([A-Za-z0-9_.\-:]+)⟧")
# 条款在别名闭合图中的稳定节点前缀（渲染前内部使用，绝不留在产物里）。
CL_NODE = "CL:"

# --------------------------------------------------------------------------- #
# 角色 / 顾问 / 意见范围（本地模拟，不连接真实邮箱或律师服务）
# --------------------------------------------------------------------------- #
ROLE_COUNSEL = "counsel"

COUNSEL_SEED = [
    {
        "id": "acc_counsel_shen", "username": "counsel", "password": "demo1234",
        "display_name": "沈砚秋", "role": ROLE_COUNSEL,
        "org": "明衡律师事务所 · 外部法律顾问（本地模拟）",
    },
    {
        "id": "acc_counsel_gu", "username": "counsel2", "password": "demo1234",
        "display_name": "顾清言", "role": ROLE_COUNSEL,
        "org": "衡达律师事务所 · 外部法律顾问（本地模拟）",
    },
]

COMMENT_SCOPES: dict[str, str] = {
    "payment_nodes": "付款节点、比例与金额口径",
    "acceptance_procedure": "竣工验收程序与期限",
    "settlement_linkage": "结算付款与验收、定义摘要的衔接",
    "invoice_tax": "发票开具与税务安排",
    "misc_provisions": "争议解决与附则",
}

# --------------------------------------------------------------------------- #
# 样例合同：10 条；法务样例授权仅原 2 / 4 / 8 / 10 可读。
# 原 8 引用原 5 的受控底价定义，法务另批准一份必要摘要 SUM-FLOOR-01 闭合。
# 所有条款/主体/金额均为虚构商业约定。
# --------------------------------------------------------------------------- #
EXT_CONTRACT_ID = "ct_ext_review_demo"
EXT_CONTRACT_CODE = "CT-EXT-2026-017"
EXT_CONTRACT_TITLE = "华晟建设产业园二期工程付款与验收专项施工合同（外审样例）"
EXT_PARTY_A = "华晟建设发展有限公司"
EXT_PARTY_B = "宏基建设集团有限公司"

# 秘密目录：源头风险面中植入的高信号标记与秘密值。导出产物对这些字符串
# （含 UTF-8 字节）必须零命中；扫描结果是隐私核验证据，哈希不是。
CANARY = {
    "clause_c03": "EXT-CANARY-C03-底价构成-7Q2K",
    "clause_c05": "EXT-CANARY-C05-底价定义-4T8N",
    "legal_note": "EXT-CANARY-LEGALNOTE-6F2W",
    "docx_metadata": "EXT-CANARY-DOCMETA-2A9X",
    "docx_comment": "EXT-CANARY-WORDCOMMENT-5C8V",
    "json_field": "EXT-CANARY-JSONFIELD-7D3R",
    "attachment_index": "EXT-CANARY-ATTACHINDEX-9E6B",
    "edit_history": "EXT-CANARY-HISTORY-4B9M",
}
SECRET_FLOOR_RAW = "8600000"
SECRET_FLOOR_FMT = "8,600,000"
SECRET_FLOOR_PHRASE = "内部受控底价"
# 未授权条款的真实标题（错误信息/占位提示也不得写出；扫描时也验证产物不含）。
SECRET_TITLES = ["报价构成与底价控制", "价格术语与受控底价定义"]

#  canonical 顺序：原条号 -> 稳定 id（id 后缀与原号一致，便于样例叙述）。
CLAUSE_IDS = {i: f"ec{i:02d}" for i in range(1, 11)}
GRANTED_ORIGINAL_NOS = [2, 4, 8, 10]
SUMMARY_SOURCE_NO = 5
SUMMARY_ALIAS = "SUM-FLOOR-01"


def ext_sample_doc() -> dict[str, Any]:
    """10 条外审样例合同的工作稿 Doc（沿用平台标记协议）。"""
    clauses = [
        {
            "id": CLAUSE_IDS[1], "title": "合同主体与项目概况",
            "text": "1.1 发包人 ⟦v:ext_party_a⟧ 就华晟建设产业园二期工程与承包人 "
                    "⟦v:ext_party_b⟧ 订立本合同；工程内容包括厂房土建、机电安装、"
                    "室外管网与厂区道路，计划工期与里程碑另见内部进度计划。",
        },
        {
            "id": CLAUSE_IDS[2], "title": "付款条件与进度款",
            "text": "2.1 合同生效且承包人提交等额预付款保函后十个工作日内，发包人支付预付款，"
                    "预付款比例为合同含税总价的 ⟦v:ext_advance_ratio⟧；进度款按月计量已完合格工程量，"
                    "按经监理确认计量金额的 ⟦v:ext_progress_ratio⟧ 支付，"
                    "第一期进度款暂定金额为 ⟦v:ext_milestone_amount⟧。"
                    "各期付款均以监理计量报告与承包人开具的合格发票为前提。",
        },
        {
            "id": CLAUSE_IDS[3], "title": "报价构成与底价控制",
            "text": "3.1 本合同报价由土建、安装、材料价差与措施费构成；商务部门另设报价控制口径，"
                    "任何对外付款与结算不得突破内部控制下限。报价测算明细与控制口径见附件三，"
                    "该附件为内部文件，不随本合同外发。"
                    f"（内部标记 {CANARY['clause_c03']}）",
        },
        {
            "id": CLAUSE_IDS[4], "title": "竣工验收程序",
            "text": "4.1 工程完工后承包人应提交竣工报告、完整质保资料与竣工验收申请；"
                    "发包人应在收到申请后 ⟦v:ext_accept_days⟧ 日内组织勘察、设计、监理与施工四方验收，"
                    "验收合格的签署竣工验收文件；验收不合格的，承包人按要求限期返修并重新申请验收，"
                    "返修费用由责任方承担。隐蔽工程验收记录与影像资料作为验收附件归档。",
        },
        {
            "id": CLAUSE_IDS[5], "title": "价格术语与受控底价定义",
            "text": "5.1 本合同所称“受控底价”，指发包人商务部门内部掌握的价格控制下限，"
                    "数值为 ⟦v:ext_floor_amount⟧（单位：人民币元）；该定义仅用于发包人内部付款审批，"
                    "不构成对承包人的报价承诺，亦不向承包人或外部顾问披露具体数值与测算依据。"
                    f"（内部标记 {CANARY['clause_c05']}）",
        },
        {
            "id": CLAUSE_IDS[6], "title": "发票开具与税务",
            "text": "6.1 承包人应按付款节点向发包人开具税率合规的增值税专用发票，"
                    "发票品名、金额与计量报告一致；发包人在收到合格发票后按付款节点安排付款。"
                    "因发票不合规导致的付款延迟，发包人不承担逾期责任。",
        },
        {
            "id": CLAUSE_IDS[7], "title": "工期与里程碑",
            "text": "7.1 承包人应按经批准的施工总进度计划组织施工，"
                    "关键里程碑包括基础完成、主体封顶、机电安装完成与竣工验收；"
                    "因承包人原因延误里程碑的，按逾期违约条款处理。",
        },
        {
            "id": CLAUSE_IDS[8], "title": "结算付款与验收挂钩",
            "text": "8.1 工程进度款与竣工结算的支付应与 ⟦r:ec05⟧ 所定义的受控底价口径相衔接："
                    "任何结算付款在内部审批中不得低于该定义确定的控制口径"
                    "（该定义仅以法务批准的必要摘要随附外审文书，原文与数值不提供）。"
                    "进度款支付比例按 ⟦r:ec02⟧ 约定执行；竣工验收程序依 ⟦r:ec04⟧ 执行。"
                    "竣工验收合格并签署移交文件后，付款比例累计支付至结算总价的 ⟦v:ext_settle_ratio⟧，"
                    "预留 ⟦v:ext_retention_ratio⟧ 作为质量保证金，质保期满且无未处理质量问题后三十日内付清。",
        },
        {
            "id": CLAUSE_IDS[9], "title": "逾期违约与赔偿上限",
            "text": "9.1 承包人逾期交付的，每逾期一日按合同总价的约定比例支付违约金；"
                    "违约金累计上限与受控底价口径下的内部审批权限挂钩，具体比例与上限见内部商务条款，"
                    "不纳入本次外部顾问审阅范围。"
                    f"（内部标记 {CANARY['edit_history']}）",
        },
        {
            "id": CLAUSE_IDS[10], "title": "争议解决与附则",
            "text": "10.1 本合同的订立、效力、解释与争议解决适用中华人民共和国法律"
                    "（本平台条款为虚构商业约定，不构成真实法律意见）；"
                    "争议协商不成的，向工程所在地有管辖权的人民法院提起诉讼。"
                    "本合同未尽事宜由双方另行书面协商；本合同附件与正文具有同等效力，"
                    "但内部测算类附件除外。",
        },
    ]
    variables = [
        {"key": "ext_party_a", "label": "发包人", "kind": "text", "value": EXT_PARTY_A, "unit": "",
         "source_clause_id": CLAUSE_IDS[1]},
        {"key": "ext_party_b", "label": "承包人", "kind": "text", "value": EXT_PARTY_B, "unit": "",
         "source_clause_id": CLAUSE_IDS[1]},
        # —— 以下变量的值随授权条款进入外审文书（付款/验收主题所必需）——
        {"key": "ext_advance_ratio", "label": "预付款比例", "kind": "ratio", "value": "10", "unit": "%",
         "source_clause_id": CLAUSE_IDS[2]},
        {"key": "ext_progress_ratio", "label": "进度款支付比例", "kind": "ratio", "value": "80", "unit": "%",
         "source_clause_id": CLAUSE_IDS[2]},
        {"key": "ext_milestone_amount", "label": "第一期进度款暂定金额", "kind": "amount",
         "value": "3000000", "unit": "元", "source_clause_id": CLAUSE_IDS[2]},
        {"key": "ext_accept_days", "label": "验收组织期限", "kind": "term", "value": "15", "unit": "日",
         "source_clause_id": CLAUSE_IDS[4]},
        {"key": "ext_settle_ratio", "label": "竣工后累计付款比例", "kind": "ratio", "value": "97", "unit": "%",
         "source_clause_id": CLAUSE_IDS[8]},
        {"key": "ext_retention_ratio", "label": "质量保证金比例", "kind": "ratio", "value": "3", "unit": "%",
         "source_clause_id": CLAUSE_IDS[8]},
        # —— 秘密变量：仅被未授权条款 ec05 引用，任何外审产物不得出现其值 ——
        {"key": "ext_floor_amount", "label": "受控底价（内部红线）", "kind": "amount",
         "value": SECRET_FLOOR_RAW, "unit": "元", "source_clause_id": CLAUSE_IDS[5]},
    ]
    return P.make_doc(title=EXT_CONTRACT_TITLE, party_a=EXT_PARTY_A, party_b=EXT_PARTY_B,
                      clauses=clauses, variables=variables)


# 法务在样例中批准的那份「必要摘要」（干净、自足、无别名环）。
GOOD_FLOOR_SUMMARY: dict[str, Any] = {
    "code": SUMMARY_ALIAS,
    "title": "定义摘要一：受控底价口径（法务批准必要摘要）",
    "source_clause_id": CLAUSE_IDS[SUMMARY_SOURCE_NO],
    "approved_text": (
        "“受控底价”是发包人内部价格控制线，用于内部判断结算付款是否低于授权下限；"
        "其具体金额、构成与测算依据不属于本次外审披露范围。"
        "获准条款中关于结算付款与该口径衔接的安排，"
        "顾问可就“本摘要是否足以支撑付款与验收专项审查”提出意见；"
        "若认为摘要不足以理解相关条款，应通过法务要求补充授权，平台不提供原文猜测。"
    ),
}

# 用于「循环摘要引用」自检的坏摘要链（仅在引擎自检/演示中以内存对象使用，不落主文书）。
CYCLE_SUMMARIES: list[dict[str, Any]] = [
    {"code": "SUM-CYC-A", "title": "循环摘要甲", "source_clause_id": CLAUSE_IDS[3],
     "approved_text": "底价构成口径见 ⟦x:SUM-CYC-B⟧ 的说明。"},
    {"code": "SUM-CYC-B", "title": "循环摘要乙", "source_clause_id": CLAUSE_IDS[5],
     "approved_text": "该价格定义回溯以 ⟦x:SUM-CYC-A⟧ 为准。"},
]


def source_risk_bundle() -> dict[str, Any]:
    """模拟送审底稿的「源头风险面」：Word 元数据/批注、JSON 隐藏字段、
    附件索引、编辑历史。这些是裁剪前真实存在的泄露风险，外审导出绝不读取并入产物。"""
    return {
        "source_file": "付款与验收合同（送审底稿）.docx",
        "word_metadata": {
            "creator": "王立业",
            "lastModifiedBy": "王立业",
            "company": EXT_PARTY_A + "采购部",
            "title": EXT_CONTRACT_TITLE,
            "custom_properties": {"internal_floor_amount": SECRET_FLOOR_RAW,
                                   "review_class": "内部秘密",
                                   "canary": CANARY["docx_metadata"]},
        },
        "word_comments": [
            {"id": "c1", "author": "李慎言（法务）", "anchor": "第5条 受控底价定义",
             "text": "【内部批注·禁止外发】底价红线为 860 万元，外审只给付款与验收条款，"
                     f"底价定义最多给批准摘要。{CANARY['docx_comment']}"},
        ],
        "json_sidecar": {
            "schema": "contract-export/v2-internal",
            "internal": {
                "base_floor_amount": int(SECRET_FLOOR_RAW),
                "floor_note": "底价为谈判红线，不得写入外审文书",
                "canary": CANARY["json_field"],
            },
            "clause_annotations": {"ec05": "隐藏：含底价数值"},
        },
        "attachment_index": [
            {"index": 1, "name": "附件一：工程量清单.pdf", "internal": False},
            {"index": 2, "name": "附件二：验收表单模板.docx", "internal": False},
            {"index": 3, "name": "附件三：底价测算明细（内部）.xlsx", "internal": True,
             "canary": CANARY["attachment_index"]},
        ],
        "edit_history": [
            {"rev": 5, "editor": "王立业", "at": "2026-11-20T10:12:00+08:00",
             "note": "建立付款与验收条款初稿"},
            {"rev": 6, "editor": "王立业", "at": "2026-11-28T16:40:00+08:00",
             "note": "第一期进度款暂定金额 3,000,000 元定稿"},
            {"rev": 7, "editor": "王立业", "at": "2026-12-02T09:05:00+08:00",
             "note": f"受控底价由 8,500,000 调整为 {SECRET_FLOOR_FMT}；{CANARY['edit_history']}"},
        ],
    }


# --------------------------------------------------------------------------- #
# 错误类型
# --------------------------------------------------------------------------- #
class ExtReviewError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}


# --------------------------------------------------------------------------- #
# 规范化 / 哈希
# --------------------------------------------------------------------------- #
def canonical(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def artifact_hash(artifact: dict[str, Any]) -> str:
    core = {k: v for k, v in artifact.items() if k != "artifact_hash"}
    return sha256_text(canonical(core))


# --------------------------------------------------------------------------- #
# 别名引用闭合分析（循环 / 未解析检测）
# --------------------------------------------------------------------------- #
def analyze_closure(nodes: dict[str, str]) -> dict[str, Any]:
    """nodes: 别名节点 id -> 含 ⟦x:..⟧ 标记的标记文本。
    返回边、未解析引用与环（DFS）。"""
    edges: list[dict[str, str]] = []
    unresolved: list[dict[str, str]] = []
    for src, markup in nodes.items():
        for dst in XREF_RE.findall(markup or ""):
            edges.append({"from": src, "to": dst})
            if dst not in nodes:
                unresolved.append({"from": src, "to": dst})

    cycles: list[list[str]] = []
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in nodes}
    stack: list[str] = []

    def dfs(u: str) -> None:
        color[u] = GRAY
        stack.append(u)
        for e in edges:
            if e["from"] != u:
                continue
            v = e["to"]
            if v not in color:
                continue  # 未解析节点已记录
            if color[v] == GRAY:
                idx = stack.index(v)
                cycles.append(stack[idx:] + [v])
            elif color[v] == WHITE:
                dfs(v)
        stack.pop()
        color[u] = BLACK

    for n in nodes:
        if color[n] == WHITE:
            dfs(n)
    uniq: list[list[str]] = []
    seen: set[str] = set()
    for cyc in cycles:
        key = "->".join(cyc)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(cyc)
    return {"ok": not unresolved and not uniq, "edges": edges,
            "unresolved": unresolved, "cycles": uniq}


def _reaches(start: str, targets: set[str], edges: list[dict[str, str]]) -> bool:
    seen: set[str] = set()
    stack = [start]
    while stack:
        u = stack.pop()
        if u in targets:
            return True
        if u in seen:
            continue
        seen.add(u)
        stack.extend(e["to"] for e in edges if e["from"] == u)
    return False


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


# 条款正文自带的原条号前缀（如 “8.1 ”“2.1、”）。别名文书的外部条号由结构字段/标题
# 给出，投影时必须剥掉原编号前缀，否则正文首 token 会泄露原合同相对位置。
_LEADING_NO_RE = re.compile(r"^\s*\d+(?:\.\d+)*[、.．\s]+")
# 源文标记两侧常带 ASCII 空格，渲染成中文文书后会出现“15日 日内”“与 《…》 所”
# 之类的多余空隙；仅清理 CJK/中文标点相邻的半角空白，不动全角空格（标题排版用）。
_CJK_SPACE_AFTER_RE = re.compile(r"(?<=[一-鿿《》（）「」：，。；、？！])[ \t]+")
_CJK_SPACE_BEFORE_RE = re.compile(r"[ \t]+(?=[一-鿿《》（）「」：，。；、？！])")


def strip_leading_number(text: str) -> str:
    return _LEADING_NO_RE.sub("", text or "", count=1).strip()


def normalize_cjk_spacing(text: str) -> str:
    out = _CJK_SPACE_AFTER_RE.sub("", text or "")
    out = _CJK_SPACE_BEFORE_RE.sub("", out)
    return out


def _render_x(markup: str, label_map: dict[str, str]) -> str:
    return XREF_RE.sub(lambda m: label_map.get(m.group(1), m.group(0)), markup or "")


# --------------------------------------------------------------------------- #
# 别名投影：原 Doc + 授权 + 摘要 -> 外审文书 + 私有映射
# --------------------------------------------------------------------------- #
def plan_alias_document(
    doc: dict[str, Any],
    *,
    doc_no: str,
    authorization_id: str,
    issued_at: str,
    issuer_name: str,
    issuer_org: str,
    recipient: dict[str, str],
    purpose: str,
    comment_scopes: list[str],
    valid_from: str,
    valid_to: str,
    grants: list[dict[str, Any]],
    summaries: list[dict[str, Any]],
    allowed_var_keys: set[str] | None = None,
) -> dict[str, Any]:
    """生成别名编排外审文书。

    grants: [{clause_id, decision: approved|denied|pending}]
    summaries: [{id?, code, title, source_clause_id, approved_text, status?}]
    投影分两步：先把所有获准条款改写为「稳定别名节点」标记（CL:<原条款id> 或
    摘要 code）并做闭合/循环检查；剔除无法闭合的条款后，再按最终顺序赋外部号
    并渲染标签，保证外部号连续、引用标签与编号一致。
    """
    clauses = doc.get("clauses", [])
    order_no = {c["id"]: i + 1 for i, c in enumerate(clauses)}
    title_by_id = {c["id"]: c.get("title", "") for c in clauses}
    var_map = {v["key"]: v for v in doc.get("variables", [])}

    approved_ids = [g["clause_id"] for g in grants
                    if g.get("decision") == "approved" and g.get("clause_id") in order_no]
    approved_set = set(approved_ids)

    active_summaries = [s for s in summaries if s.get("status", "approved") == "approved"]
    summary_by_source: dict[str, dict[str, Any]] = {}
    summary_by_code: dict[str, dict[str, Any]] = {}
    for s in active_summaries:
        summary_by_code[s["code"]] = s
        summary_by_source.setdefault(s["source_clause_id"], s)

    if allowed_var_keys is None:
        allowed_var_keys = {
            k for c in clauses if c["id"] in approved_set
            for k in P.extract_var_keys(c.get("text", ""))
        }

    problems: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    rewrite_log: list[dict[str, Any]] = []
    markup_by_cid: dict[str, str] = {}
    own_problems: dict[str, list[dict[str, Any]]] = {}

    # ---- 第一步：变量值裁剪 + 引用改写为稳定别名节点 ----------------------- #
    for cid in approved_ids:
        c = next(c for c in clauses if c["id"] == cid)
        markup = c.get("text", "")
        cp: list[dict[str, Any]] = []

        def _var_sub(m: re.Match, _cid: str = cid) -> str:
            key = m.group(1)
            if key not in allowed_var_keys or key not in var_map:
                cp.append({"code": "E_VAR_NOT_AUTHORIZED", "severity": "error",
                           "message": f"获准条款（原第{order_no.get(_cid)}条）使用了未授权/缺失变量 {key}，"
                                      "其值不得进入外审文书", "clause_id": _cid, "variable_key": key})
                return m.group(0)
            return P._format_var_value(var_map[key])

        markup = P.VAR_RE.sub(_var_sub, markup)

        def _ref_sub(m: re.Match, _cid: str = cid) -> str:
            target = m.group(1)
            if target in approved_set:
                rewrite_log.append({"source_clause_id": _cid, "original_ref": target,
                                    "node": f"{CL_NODE}{target}", "kind": "clause"})
                return f"⟦x:{CL_NODE}{target}⟧"
            sm = summary_by_source.get(target)
            if sm is not None:
                rewrite_log.append({"source_clause_id": _cid, "original_ref": target,
                                    "node": sm["code"], "kind": "summary", "summary_code": sm["code"]})
                return f"⟦x:{sm['code']}⟧"
            cp.append({"code": "E_REF_NO_SUMMARY", "severity": "error",
                       "message": f"获准条款（原第{order_no.get(_cid)}条）引用了未授权定义 "
                                  f"{target}（原第{order_no.get(target, '?')}条），且无法务批准的必要摘要闭合 "
                                  "-> 该条列待补授权，不猜隐藏含义",
                       "clause_id": _cid, "target_id": target})
            return m.group(0)

        markup = P.REF_RE.sub(_ref_sub, markup)
        markup_by_cid[cid] = markup
        own_problems[cid] = cp
        problems.extend(cp)

    # ---- 闭合分析（条款节点 + 摘要节点） ----------------------------------- #
    nodes = {f"{CL_NODE}{cid}": markup_by_cid[cid] for cid in approved_ids}
    summary_node_text: dict[str, str] = {}
    for s in active_summaries:
        summary_node_text[s["code"]] = s.get("approved_text", "")
    nodes.update(summary_node_text)
    closure = analyze_closure(nodes)
    if not closure["ok"]:
        for cyc in closure["cycles"]:
            problems.append({"code": "E_SUMMARY_CYCLE", "severity": "error",
                             "message": "摘要别名引用存在循环：" + " -> ".join(cyc), "cycle": cyc})
        for u in closure["unresolved"]:
            problems.append({"code": "E_ALIAS_UNRESOLVED", "severity": "error",
                              "message": f"别名 {u['from']} 引用了未批准/不存在的别名 {u['to']}"})

    bad_nodes = {n for cyc in closure["cycles"] for n in cyc}
    bad_nodes |= {u["from"] for u in closure["unresolved"]}

    # ---- 判定最终可出具条款（自身有问题或可达坏链 -> 待补授权） ------------- #
    final_cids: list[str] = []
    for cid in approved_ids:
        node = f"{CL_NODE}{cid}"
        blocked = bool(own_problems[cid]) or node in bad_nodes or \
            _reaches(node, bad_nodes, closure["edges"])
        if blocked:
            reason = "reference_not_closed" if own_problems[cid] else "summary_chain_broken"
            pp = list(own_problems[cid])
            if not pp:
                pp = [{"code": "E_SUMMARY_CHAIN", "severity": "error",
                       "message": "该条依赖的批准摘要链存在循环或未解析引用，摘要不足以理解 -> 待补授权"}]
            pending.append({"clause_id": cid, "original_no": order_no.get(cid),
                            "title": title_by_id.get(cid, ""), "reason": reason, "problems": pp})
        else:
            final_cids.append(cid)

    # ---- 第二步：按最终顺序赋外部号并渲染标签 ------------------------------ #
    label_map: dict[str, str] = {}
    ext_no_by_cid: dict[str, int] = {}
    for n, cid in enumerate(final_cids, start=1):
        ext_no_by_cid[cid] = n
        label_map[f"{CL_NODE}{cid}"] = f"第{n}条《{title_by_id.get(cid, '')}》"
    for code, s in summary_by_code.items():
        label_map[code] = f"《{s.get('title', code)}》"

    rendered_clauses: list[dict[str, Any]] = []
    ready: list[dict[str, Any]] = []
    mapping_clauses: list[dict[str, Any]] = []
    for n, cid in enumerate(final_cids, start=1):
        c = next(c for c in clauses if c["id"] == cid)
        text = normalize_cjk_spacing(strip_leading_number(_render_x(markup_by_cid[cid], label_map)))
        if XREF_RE.search(text) or "⟦r:" in text or "⟦v:" in text:
            # 理论上不应发生；兜底列为待补，绝不带标记出具
            pending.append({"clause_id": cid, "original_no": order_no.get(cid),
                            "title": c.get("title", ""), "reason": "marker_left",
                            "problems": [{"code": "E_MARKER_LEFT", "severity": "error",
                                          "message": "渲染后仍有未解析标记"}]})
            continue
        ext_id = f"EXT-C{n}"
        frag = {"external_no": n, "external_id": ext_id, "title": c.get("title", ""),
                "text": text, "chars": len(text)}
        rendered_clauses.append(frag)
        ready.append({"clause_id": cid, "original_no": order_no.get(cid),
                      "title": c.get("title", ""), "external_no": n,
                      "external_id": ext_id, "text": text, "issued_text": text})
        mapping_clauses.append({"external_no": n, "external_id": ext_id,
                                "original_clause_id": cid, "original_no": order_no.get(cid),
                                "original_title": c.get("title", ""), "issued_text": text})

    rendered_summaries: list[dict[str, Any]] = []
    mapping_summaries: list[dict[str, Any]] = []
    for s in active_summaries:
        text = normalize_cjk_spacing(_render_x(s.get("approved_text", ""), label_map))
        rendered_summaries.append({"alias": s["code"], "title": s.get("title", s["code"]),
                                   "text": text, "chars": len(text),
                                   "approved_by": s.get("approved_by", ""),
                                   "approved_at": s.get("approved_at", "")})
        mapping_summaries.append({"alias": s["code"], "summary_id": s.get("id", ""),
                                  "title": s.get("title", s["code"]),
                                  "source_clause_id": s["source_clause_id"],
                                  "source_original_no": order_no.get(s["source_clause_id"]),
                                  "source_title": title_by_id.get(s["source_clause_id"], ""),
                                  "approved_text": s.get("approved_text", "")})

    anchors = [{"anchor_kind": "clause", "external_no": m["external_no"],
                "external_id": m["external_id"], "label": f"第{m['external_no']}条",
                "title": m["original_title"]} for m in mapping_clauses]
    anchors += [{"anchor_kind": "summary", "alias": s["alias"], "label": s["alias"],
                 "title": s["title"]} for s in rendered_summaries]

    disclosure_statement = (
        "本件为受限合同外审文书（别名编排规范 cc-ext-review-alias/1.0）："
        "仅包含法务逐条批准可读的条款片段与法务明确批准的必要定义摘要；"
        "获准条款按外部顺序连续编号，文中条号与别名均为本文书编排，不对应合同内部原条号。"
        "未获准条款正文、变量原值表、法务内部批注、Word 元数据与批注、附件索引及编辑历史"
        "均未编入本件。顾问仅可在法务指定的意见范围内提出意见，"
        "意见须锚定本件外部条号/别名；平台按本件私有映射还原，不按当前合同位置套改。"
    )

    artifact: dict[str, Any] = {
        "protocol": EXT_SPEC,
        "format": "ext-review-alias",
        "mode": MODE_ALIAS,
        "doc_no": doc_no,
        "authorization_id": authorization_id,
        "issued_at": issued_at,
        "issuer": {"org": issuer_org, "name": issuer_name},
        "recipient": {"account_id": recipient.get("account_id", ""),
                      "name": recipient.get("display_name", ""),
                      "org": recipient.get("org", "")},
        "contract": {"code": doc.get("code", EXT_CONTRACT_CODE), "title": doc.get("title", "")},
        "purpose": purpose,
        "comment_scopes": comment_scopes,
        "comment_scope_labels": [COMMENT_SCOPES.get(k, k) for k in comment_scopes],
        "validity": {"from": valid_from, "to": valid_to},
        "numbering_notice": "获准条款按外部顺序连续编号为第一条至第N条；引用与摘要别名在本件内一致转换。",
        "clauses": rendered_clauses,
        "definition_summaries": rendered_summaries,
        "anchors": anchors,
        "disclosure_statement": disclosure_statement,
    }
    artifact["artifact_hash"] = artifact_hash(artifact)

    mapping = {
        "protocol": EXT_SPEC, "mode": MODE_ALIAS, "doc_no": doc_no,
        "authorization_id": authorization_id, "created_at": issued_at,
        "clauses": mapping_clauses, "summaries": mapping_summaries,
        "reference_rewrites": rewrite_log,
        "total_original_clauses": len(clauses),
        "granted_original_ids": approved_ids,
    }

    fragments = [{"kind": "clause", "external_no": f["external_no"], "external_id": f["external_id"],
                  "title": f["title"], "chars": f["chars"]} for f in rendered_clauses]
    fragments += [{"kind": "summary", "alias": s["alias"], "title": s["title"], "chars": s["chars"]}
                  for s in rendered_summaries]
    stats = {
        "exported_clause_count": len(rendered_clauses),
        "exported_summary_count": len(rendered_summaries),
        "visible_fragments": fragments,
        "visible_text_chars": sum(f["chars"] for f in fragments),
        # 以下两项仅内部披露统计使用，绝不写入顾问侧产物：
        "internal_original_clause_total": len(clauses),
        "internal_not_disclosed_count": len(clauses) - len(rendered_clauses),
        "pending_count": len(pending),
    }
    return {"ok": not problems and bool(rendered_clauses), "artifact": artifact,
            "mapping": mapping, "ready": ready, "pending": pending, "problems": problems,
            "closure": closure, "stats": stats}


# --------------------------------------------------------------------------- #
# 漂移对照：按某份已存映射的同一套别名/变量规则，把当前工作稿中的条款重投影
# （保证「出具时可见文本」与「当前原文投影」口径一致，差异才反映真实改动）
# --------------------------------------------------------------------------- #
def project_clause_text_like_issuance(doc: dict[str, Any], cid: str,
                                      mapping: dict[str, Any]) -> str:
    c = next((x for x in doc.get("clauses", []) if x.get("id") == cid), None)
    if c is None:
        return ""
    var_map = {v["key"]: v for v in doc.get("variables", [])}
    granted = set(mapping.get("granted_original_ids", []))
    summary_by_source = {s["source_clause_id"]: s for s in mapping.get("summaries", [])}
    label_map: dict[str, str] = {
        f"{CL_NODE}{m['original_clause_id']}": f"第{m['external_no']}条《{m.get('original_title', '')}》"
        for m in mapping.get("clauses", [])}
    for s in mapping.get("summaries", []):
        label_map[s["alias"]] = f"《{s.get('title') or s['alias']}》"

    markup = c.get("text", "")

    def _var_sub(m: re.Match) -> str:
        v = var_map.get(m.group(1))
        return P._format_var_value(v) if v else m.group(0)

    markup = P.VAR_RE.sub(_var_sub, markup)

    def _ref_sub(m: re.Match) -> str:
        target = m.group(1)
        if target in granted:
            return f"⟦x:{CL_NODE}{target}⟧"
        sm = summary_by_source.get(target)
        if sm:
            return f"⟦x:{sm['alias']}⟧"
        return m.group(0)

    markup = P.REF_RE.sub(_ref_sub, markup)
    return normalize_cjk_spacing(strip_leading_number(_render_x(markup, label_map)))


# --------------------------------------------------------------------------- #
# 真实文件渲染：TXT 与最小合法 DOCX（stdlib zipfile，无第三方依赖）
# --------------------------------------------------------------------------- #
def render_review_txt(artifact: dict[str, Any]) -> str:
    a = artifact
    lines: list[str] = []
    lines.append("=" * 72)
    lines.append(f"受限合同外审文书（别名编排版）  文书号：{a['doc_no']}")
    lines.append(f"成稿协议：{a['protocol']}")
    lines.append("=" * 72)
    lines.append(f"合同：{a['contract']['title']}（合同编号 {a['contract']['code']}）")
    lines.append(f"出具方：{a['issuer']['org']} {a['issuer']['name']}")
    lines.append(f"接收顾问：{a['recipient']['org']} {a['recipient']['name']}")
    lines.append(f"审阅用途：{a['purpose']}")
    lines.append("可提意见范围：" + "；".join(a.get("comment_scope_labels", [])))
    lines.append(f"有效期：{a['validity']['from']} 至 {a['validity']['to']}")
    lines.append(a["numbering_notice"])
    lines.append("")
    lines.append("-" * 72)
    lines.append("一、获准审阅条款（外部连续编号）")
    lines.append("-" * 72)
    for c in a["clauses"]:
        lines.append("")
        lines.append(f"第{c['external_no']}条　{c['title']}")
        lines.append(c["text"])
    if a.get("definition_summaries"):
        lines.append("")
        lines.append("-" * 72)
        lines.append("二、法务批准的定义摘要（必要披露，非原文）")
        lines.append("-" * 72)
        for s in a["definition_summaries"]:
            lines.append("")
            lines.append(f"【{s['alias']}】{s['title']}")
            lines.append(s["text"])
    lines.append("")
    lines.append("-" * 72)
    lines.append("披露说明")
    lines.append("-" * 72)
    lines.append(a["disclosure_statement"])
    lines.append(f"文书可见核心哈希（完整性校验，非隐私证明）：{a['artifact_hash']}")
    lines.append("")
    return "\n".join(lines)


def _xml_escape(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") \
        .replace('"', "&quot;").replace("'", "&apos;")


def _docx_paragraph(text: str, *, bold: bool = False, size: int | None = None,
                    heading: bool = False) -> str:
    props = ""
    if bold or heading:
        props += "<w:b/>"
    if size:
        props += f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
    if heading:
        props += '<w:pStyle w:val="Heading1"/>'
    runs = ""
    for i, seg in enumerate(str(text).split("\n")):
        if i > 0:
            runs += "<w:br/>"
        runs += f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{_xml_escape(seg)}</w:t></w:r>'
    return f'<w:p><w:rPr>{props}</w:rPr>{runs}</w:p>'


def build_review_docx(artifact: dict[str, Any]) -> bytes:
    """把别名文书生成为最小合法 .docx（仅正文与安全核心属性；
    不写批注、不写自定义属性、不写任何源头风险面）。"""
    a = artifact
    body: list[str] = []
    body.append(_docx_paragraph(f"受限合同外审文书（别名编排版） {a['doc_no']}", bold=True, size=32))
    body.append(_docx_paragraph(f"成稿协议 {a['protocol']}；外部条号为本文书私有编排。", size=18))
    body.append(_docx_paragraph(f"合同：{a['contract']['title']}（{a['contract']['code']}）"))
    body.append(_docx_paragraph(f"出具方：{a['issuer']['org']} {a['issuer']['name']}"))
    body.append(_docx_paragraph(f"接收顾问：{a['recipient']['org']} {a['recipient']['name']}"))
    body.append(_docx_paragraph(f"审阅用途：{a['purpose']}"))
    body.append(_docx_paragraph("可提意见范围：" + "；".join(a.get("comment_scope_labels", []))))
    body.append(_docx_paragraph(f"有效期：{a['validity']['from']} 至 {a['validity']['to']}"))
    body.append(_docx_paragraph("一、获准审阅条款（外部连续编号）", heading=True))
    for c in a["clauses"]:
        body.append(_docx_paragraph(f"第{c['external_no']}条　{c['title']}", bold=True, size=24))
        body.append(_docx_paragraph(c["text"]))
    if a.get("definition_summaries"):
        body.append(_docx_paragraph("二、法务批准的定义摘要（必要披露，非原文）", heading=True))
        for s in a["definition_summaries"]:
            body.append(_docx_paragraph(f"【{s['alias']}】{s['title']}", bold=True))
            body.append(_docx_paragraph(s["text"]))
    body.append(_docx_paragraph("披露说明", heading=True))
    body.append(_docx_paragraph(a["disclosure_statement"]))
    body.append(_docx_paragraph(f"文书可见核心哈希：{a['artifact_hash']}"))

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(body)}'
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
        '</w:sectPr></w:body></w:document>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/docProps/core.xml" '
        'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
        'Target="docProps/core.xml"/>'
        '</Relationships>'
    )
    # 安全元数据：只写文书自身的中性字段，绝不携带原底稿作者/内部底价等。
    core_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f'<dc:title>{_xml_escape(a["doc_no"])} 受限外审文书</dc:title>'
        f'<dc:creator>{_xml_escape(a["issuer"]["org"])}</dc:creator>'
        f'<cp:lastModifiedBy>{_xml_escape(a["issuer"]["name"])}</cp:lastModifiedBy>'
        '<dc:description>cc-ext-review-alias/1.0 别名编排受限外审文书；仅含法务授权片段与批准摘要。</dc:description>'
        '</cp:coreProperties>'
    )
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)
        zf.writestr("docProps/core.xml", core_xml)
    return buf.getvalue()


def extract_docx_text(data: bytes) -> str:
    """从生成的 docx 中抽取 word/document.xml 的纯文本（回读/扫描用）。"""
    with zipfile.ZipFile(BytesIO(data)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:br/>", "\n", xml)
    return re.sub(r"<[^>]+>", "", xml)


# --------------------------------------------------------------------------- #
# 回读核验（真实生成 -> 序列化 -> 重新解析）
# --------------------------------------------------------------------------- #
def readback_artifact(artifact: dict[str, Any]) -> dict[str, Any]:
    problems: list[dict[str, Any]] = []
    expected = artifact.get("artifact_hash", "")
    actual = artifact_hash(artifact)
    if expected and actual != expected:
        problems.append({"code": "E_ARTIFACT_HASH", "severity": "error",
                         "message": "文书可见核心哈希核验失败：文件可能被篡改或序列化不一致"})
    clauses = artifact.get("clauses", [])
    nos = [c.get("external_no") for c in clauses]
    if nos != list(range(1, len(nos) + 1)):
        problems.append({"code": "E_EXTERNAL_NUMBERING", "severity": "error",
                         "message": f"外部条号不连续：{nos}"})
    for c in clauses:
        if "⟦r:" in c.get("text", "") or "⟦v:" in c.get("text", "") or "⟦x:" in c.get("text", ""):
            problems.append({"code": "E_UNRESOLVED_MARKER", "severity": "error",
                             "message": f"外部第{c.get('external_no')}条仍含未解析协议标记"})
        if not c.get("text", "").strip():
            problems.append({"code": "E_EMPTY_FRAGMENT", "severity": "error",
                             "message": f"外部第{c.get('external_no')}条正文为空"})
    for s in artifact.get("definition_summaries", []):
        if "⟦x:" in s.get("text", ""):
            problems.append({"code": "E_UNRESOLVED_MARKER", "severity": "error",
                             "message": f"摘要 {s.get('alias')} 仍含未解析别名标记"})
    return {"ok": not problems, "problems": problems, "reconstructed_hash": actual,
            "expected_hash": expected,
            "clause_count": len(clauses),
            "summary_count": len(artifact.get("definition_summaries", [])),
            "clauses": [{"external_no": c["external_no"], "external_id": c["external_id"],
                         "title": c["title"], "chars": len(c["text"])} for c in clauses]}


def parse_imported_file(raw: bytes | str) -> dict[str, Any]:
    """顾问导入实际审阅文件（JSON 规范件）：解析并做结构/哈希回读。"""
    if isinstance(raw, bytes):
        text = raw.decode("utf-8")
    else:
        text = raw
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ExtReviewError(422, "EXT_FILE_PARSE", f"导入文件不是有效的外审文书 JSON：{exc}")
    if not isinstance(obj, dict) or obj.get("protocol") != EXT_SPEC:
        raise ExtReviewError(422, "EXT_FILE_SPEC",
                             "导入文件缺少 cc-ext-review-alias/1.0 协议标识，不是本平台出具的受限外审文书")
    rb = readback_artifact(obj)
    if not rb["ok"]:
        raise ExtReviewError(422, "EXT_FILE_READBACK", "导入文书回读核验未通过",
                             details={"problems": rb["problems"]})
    return obj


# --------------------------------------------------------------------------- #
# 秘密扫描（隐私核验，而非哈希）
# --------------------------------------------------------------------------- #
def secret_catalog() -> list[dict[str, str]]:
    items = [{"key": k, "token": v, "surface": "source-canary"} for k, v in CANARY.items()]
    items += [
        {"key": "floor_raw", "token": SECRET_FLOOR_RAW, "surface": "secret-variable-value"},
        {"key": "floor_fmt", "token": SECRET_FLOOR_FMT, "surface": "secret-variable-value-formatted"},
        {"key": "floor_phrase", "token": SECRET_FLOOR_PHRASE, "surface": "secret-clause-phrase"},
    ]
    for i, t in enumerate(SECRET_TITLES):
        items.append({"key": f"secret_title_{i+1}", "token": t, "surface": "unauthorized-clause-title"})
    return items


def scan_text(label: str, text: str, catalog: list[dict[str, str]] | None = None) -> dict[str, Any]:
    catalog = catalog or secret_catalog()
    hits = []
    for item in catalog:
        if item["token"] and item["token"] in (text or ""):
            hits.append({"key": item["key"], "token": item["token"], "surface": item["surface"],
                         "where": label})
    return {"target": label, "bytes": len((text or "").encode("utf-8")), "hits": hits, "clean": not hits}


def scan_bytes(label: str, data: bytes, catalog: list[dict[str, str]] | None = None) -> dict[str, Any]:
    catalog = catalog or secret_catalog()
    hits = []
    for item in catalog:
        if item["token"] and item["token"].encode("utf-8") in data:
            hits.append({"key": item["key"], "token": item["token"], "surface": item["surface"],
                         "where": label})
    return {"target": label, "bytes": len(data), "hits": hits, "clean": not hits}


def scan_export_bundle(targets: dict[str, Any]) -> dict[str, Any]:
    """targets: {名称: str|bytes}；对全部实际产物做秘密目录扫描。"""
    catalog = secret_catalog()
    results = []
    all_hits = []
    for label, content in targets.items():
        r = scan_bytes(label, content, catalog) if isinstance(content, bytes) \
            else scan_text(label, content, catalog)
        results.append(r)
        all_hits.extend(r["hits"])
    return {"clean": not all_hits, "results": results, "total_hits": len(all_hits),
            "note": "扫描对象为实际导出文件的文本/字节（含 docx 压缩包原始字节与抽取文本）；"
                    "文件哈希仅用于完整性，不作为隐私证明。"}


def scan_source_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """阴性对照：源头风险面本身必须能被目录命中（证明扫描目录真实有效）。"""
    blob = canonical(bundle)
    r = scan_text("source_risk_bundle", blob)
    return {"clean": r["clean"], "hits": r["hits"],
            "canary_surfaces_present": sorted({h["key"] for h in r["hits"]
                                               if h["key"].startswith(("clause", "legal", "docx",
                                                                       "json", "attach", "edit"))})}


# --------------------------------------------------------------------------- #
# 顾问回件：锚点还原（严格按本次私有映射，不按当前位置）
# --------------------------------------------------------------------------- #
def restore_opinion_anchor(
    mapping: dict[str, Any],
    *,
    anchor_kind: str,
    external_no: int | None = None,
    alias: str | None = None,
    quote: str = "",
    claimed_original_no: int | None = None,
    claimed_clause_id: str | None = None,
) -> dict[str, Any]:
    """把顾问意见的外部锚点还原为原合同稳定条款。

    - 只接受本份文书映射内的外部号/别名；外部号缺失或越界 -> EXT_ANCHOR_UNKNOWN。
    - 顾问若绕过别名体系直接声称「原第 N 条 / 原条款 id」-> EXT_ALIAS_BYPASS。
    - 引用片段必须与出具时的可见片段一致（去空白子串匹配）。
    """
    if claimed_original_no is not None or claimed_clause_id:
        raise ExtReviewError(
            422, "EXT_ALIAS_BYPASS",
            "外审回件必须锚定本份别名文书的外部条号/摘要别名；不得直接指定原合同条号或稳定条款 id，"
            "平台不会按当前位置把外部编号套改回正式合同。")

    if anchor_kind == "clause":
        if external_no is None:
            raise ExtReviewError(422, "EXT_ANCHOR_REQUIRED", "意见缺少外部条号锚点 external_no")
        m = next((c for c in mapping.get("clauses", []) if c["external_no"] == int(external_no)), None)
        if m is None:
            valid = [c["external_no"] for c in mapping.get("clauses", [])]
            raise ExtReviewError(422, "EXT_ANCHOR_UNKNOWN",
                                 f"外部第{external_no}条不在本份外审文书的获准编号范围内"
                                 f"（本件有效外部条号：{valid}）；未授权条款不在文书中，不能对其提意见。")
        quote_match = True
        if quote.strip():
            quote_match = _norm_ws(quote) in _norm_ws(m.get("issued_text", ""))
            if not quote_match:
                raise ExtReviewError(422, "EXT_QUOTE_MISMATCH",
                                     "意见引用的原文片段与本份文书出具时的外部条款文本不一致，"
                                     "请从导入的审阅文件中重新选取引用；平台不接受凭记忆的锚点引用。",
                                     details={"external_no": external_no})
        return {"anchor_kind": "clause", "external_no": m["external_no"],
                "external_id": m["external_id"], "original_clause_id": m["original_clause_id"],
                "original_no": m["original_no"], "original_title": m["original_title"],
                "quote_match": quote_match, "mapping_doc_no": mapping.get("doc_no"),
                "mapping_authorization_id": mapping.get("authorization_id")}

    if anchor_kind == "summary":
        s = next((x for x in mapping.get("summaries", []) if x["alias"] == alias), None)
        if s is None:
            raise ExtReviewError(422, "EXT_ANCHOR_UNKNOWN", f"摘要别名 {alias} 不在本份文书的批准摘要范围内")
        return {"anchor_kind": "summary", "alias": s["alias"],
                "original_clause_id": s["source_clause_id"], "original_no": s.get("source_original_no"),
                "original_title": s.get("source_title", ""), "quote_match": True,
                "mapping_doc_no": mapping.get("doc_no"),
                "mapping_authorization_id": mapping.get("authorization_id")}

    raise ExtReviewError(422, "EXT_ANCHOR_KIND", f"未知锚点类型：{anchor_kind!r}")


def build_return_file(*, doc_no: str, return_seq: int, consultant: dict[str, Any],
                      annotation: dict[str, Any], submitted_at: str) -> dict[str, Any]:
    """构造顾问回件（批注文书）。只含外部锚点与顾问文字，绝不含私有映射。"""
    return {
        "protocol": RETURN_SPEC,
        "format": "ext-review-return",
        "return_no": f"RET-{doc_no.split('-')[-1]}-{return_seq:02d}",
        "doc_no": doc_no,
        "consultant": {"account_id": consultant["id"], "name": consultant["display_name"],
                       "org": consultant.get("org", "")},
        "submitted_at": submitted_at,
        "annotations": [annotation],
        "boundary_notice": "本回件锚定外审文书外部编号；还原由平台按该文书私有映射完成，"
                           "顾问无权直接修改正式合同。",
    }

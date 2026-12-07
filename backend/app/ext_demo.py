"""受限合同外审 · 全流程确定性演示编排（服务层驱动，不经过 HTTP）。

一条脚本化主线把题目要求的规定动作全部真实执行并逐项核验：
  种子样例（10 条，仅 2/4/8/10 授权，原8引原5+批准摘要）
  -> 别名文书 ER-2026-0001 与私有映射 M1（外部第3条=原8）
  -> 顾问导入实际文件/下载三种格式
  -> 顾问先后两条意见，各按 M1 还原核验（第1、2次映射还原）
  -> 越权锚点（外部第5条 / 直接声称原第3条）被拒、跨顾问 403、顾问改条款 403
  -> 外审期间经办改原2金额（300万->320万）
  -> 法务批准别的范围（加原6发票税务）-> 新文书 ER-2026-0002 与新映射 M2
     （M2 外部第3条=原6；与 M1 外部第3条=原8、正式合同原第3条=ec03 构成同号不同合同）
  -> 变范围后迟回：旧文书 ER-0001 的「外部第3条」仍严格按 M1 还原到原8
  -> 内部漂移对照（保原意见+列差异）-> 经办取舍 -> 候选改稿应用到原条款
  -> 循环摘要/未解析摘要引用检测与待补授权
  -> 法务撤销旧授权：停止新领取/新意见，已下载副本保留披露说明，新范围文书不受影响
  -> 全产物秘密字节扫描 + 顾问侧响应塑形扫描（阴性对照证明目录有效）
  -> 原文 / 导出 / 顾问所指 / 内部改稿一一对应矩阵
"""

from __future__ import annotations

import json
import traceback
from typing import Any, Callable

from . import extreview as E
from . import ext_service as S
from .db import connect, now_iso
from .services import ApiError, get_account, upsert_variable


class Reporter:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.phases: list[dict[str, Any]] = []

    def check(self, name: str, ok: bool, detail: Any = "") -> bool:
        self.checks.append({"name": name, "ok": bool(ok),
                            "detail": detail if isinstance(detail, (dict, list, str, int, float, bool, type(None)))
                                      else str(detail)})
        return bool(ok)

    def expect_error(self, name: str, fn: Callable[[], Any], code: str | None = None,
                     status: int | None = None) -> ApiError | None:
        try:
            fn()
        except ApiError as e:
            ok = (code is None or e.code == code) and (status is None or e.status == status)
            self.check(name, ok, {"raised": e.code, "status": e.status, "message": e.message})
            return e
        except E.ExtReviewError as e:
            ok = (code is None or e.code == code) and (status is None or e.status == status)
            self.check(name, ok, {"raised": e.code, "status": e.status, "message": e.message})
            return ApiError(e.status, e.code, e.message)
        except Exception as e:  # noqa: BLE001
            self.check(name, False, {"raised": type(e).__name__, "message": str(e)})
            return None
        self.check(name, False, "未抛出预期异常")
        return None

    def phase(self, key: str, title: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        entry: dict[str, Any] = {"key": key, "title": title, "ok": False, "summary": {}}
        try:
            entry["summary"] = fn() or {}
            entry["ok"] = True
        except Exception as e:  # noqa: BLE001
            entry["error"] = {"type": type(e).__name__, "message": str(e),
                              "trace": traceback.format_exc()[-1600:]}
        self.phases.append(entry)
        return entry


def _raw_clause(cid: str) -> str:
    conn = connect()
    try:
        row = conn.execute("SELECT text FROM clauses WHERE contract_id=? AND id=?", (S.CID, cid)).fetchone()
        return row["text"] if row else ""
    finally:
        conn.close()


def _counsel_blob(actor: dict[str, Any]) -> str:
    return json.dumps(S.overview(actor), ensure_ascii=False, default=str)


def run_ext_demo() -> dict[str, Any]:
    r = Reporter()
    started = now_iso()
    ids: dict[str, Any] = {}
    correspondence: list[dict[str, Any]] = []
    scan_aggregate: dict[str, Any] = {}

    # ---- 0. 重建确定性样例 ------------------------------------------------- #
    def p0_seed() -> dict[str, Any]:
        reset = S.reset_ext_demo()
        ids["reset"] = reset
        legal = get_account("acc_legal")
        officer = get_account("acc_officer")
        shen = get_account("acc_counsel_shen")
        gu = get_account("acc_counsel_gu")
        ids.update({"legal": legal["id"], "officer": officer["id"],
                    "shen": shen["id"], "gu": gu["id"],
                    "auth1": "auth_ext_primary_001", "doc1": "ER-2026-0001"})
        ov = S.overview(legal)
        d1 = S.doc_detail(legal, "ER-2026-0001")["doc"]
        m1 = d1["mapping"]
        m1_rows = m1["clauses"]
        r.check("重建样例：10 条原条款齐备", len(ov["clauses"]) == 10, len(ov["clauses"]))
        r.check("主授权仅批准原 2/4/8/10 四条",
                [g["clause_id"] for g in ov["authorizations"][0]["grants"] if g["decision"] == "approved"]
                == [E.CLAUSE_IDS[n] for n in E.GRANTED_ORIGINAL_NOS],
                [g["clause_id"] for g in ov["authorizations"][0]["grants"] if g["decision"] == "approved"])
        r.check("ER-0001 别名映射为 4 个外部号且外部第3条=原8(ec08)",
                [(m["external_no"], m["original_clause_id"], m["original_no"]) for m in m1_rows]
                == [(1, "ec02", 2), (2, "ec04", 4), (3, "ec08", 8), (4, "ec10", 10)],
                [(m["external_no"], m["original_clause_id"]) for m in m1_rows])
        r.check("映射内部统计：原文10条、未披露6个位置（仅内部可见）",
                m1["total_original_clauses"] == 10 and d1["disclosure"]["stats"]["internal_not_disclosed_count"] == 6,
                d1["disclosure"]["stats"])
        ext3_text = d1["artifact"]["clauses"][2]["text"]
        r.check("外部第3条正文已剥除原条号前缀(不以 8.1 开头)", not ext3_text.startswith("8.1"), ext3_text[:40])
        r.check("外部第3条引用原5已改写为批准摘要别名",
                "《定义摘要一：受控底价口径（法务批准必要摘要）》" in ext3_text and "⟦" not in ext3_text,
                ext3_text[:200])
        r.check("外部第3条对获准条款的引用已转为外部号(第1条=原2/第2条=原4)",
                "第1条《付款条件与进度款》" in ext3_text and "第2条《竣工验收程序》" in ext3_text,
                ext3_text[:260])
        r.check("种子文书产物秘密扫描零命中", d1["disclosure"]["privacy_scan"]["clean"],
                d1["disclosure"]["privacy_scan"]["total_hits"])
        ids["d1"] = d1
        return {"doc1_clauses": len(d1["artifact"]["clauses"]),
                "doc1_visible_chars": d1["disclosure"]["stats"]["visible_text_chars"]}

    r.phase("p0_seed", "0. 重建10条样例与主授权/ER-0001", p0_seed)
    if any(p["key"] == "p0_seed" and p.get("error") for p in r.phases):
        return _report(r, started, ids, correspondence, scan_aggregate, fatal=True)

    legal = get_account("acc_legal")
    officer = get_account("acc_officer")
    shen = get_account("acc_counsel_shen")
    gu = get_account("acc_counsel_gu")
    d1 = ids["d1"]
    art1 = d1["artifact"]
    q_ext3 = "任何结算付款在内部审批中不得低于该定义确定的控制口径"
    q_ext1 = "各期付款均以监理计量报告与承包人开具的合格发票为前提"
    r.check("选用引用片段确实存在于 ER-0001 外部第3/第1条",
            q_ext3 in art1["clauses"][2]["text"] and q_ext1 in art1["clauses"][0]["text"])

    # ---- 1. 顾问导入实际文件 + 三种格式下载（撤销前的合法取得） ------------- #
    def p1_import() -> dict[str, Any]:
        imp = S.import_delivered(shen, "ER-2026-0001")
        r.check("顾问导入平台送达的实际 JSON 审阅文件并回读通过",
                imp["readback"]["ok"] and imp["readback"]["clause_count"] == 4, imp["readback"])
        up = S.import_uploaded_file(shen, E.canonical(imp["artifact"]).encode("utf-8"))
        r.check("顾问经文件选择器导入本地文件：哈希/协议/归属核验通过", up["readback"]["ok"] and up["doc_no"] == "ER-2026-0001")
        fjson = S.download_doc(shen, "ER-2026-0001", "json")
        ftxt = S.download_doc(shen, "ER-2026-0001", "txt")
        fdocx = S.download_doc(shen, "ER-2026-0001", "docx")
        r.check("顾问可下载 json/txt/docx 三种实际审阅文件",
                fjson[2][:1] == b"{" and "受限合同外审文书" in ftxt[2].decode("utf-8")
                and fdocx[2][:2] == b"PK" and len(fdocx[2]) > 3000,
                {"json": len(fjson[2]), "txt": len(ftxt[2]), "docx": len(fdocx[2])})
        dt = E.extract_docx_text(fdocx[2])
        r.check("DOCX 可回读且含外部第3条内容", "第3条　结算付款与验收挂钩" in dt and q_ext3 in dt)
        scan = E.scan_export_bundle({"download_json": fjson[2].decode("utf-8"),
                                     "download_txt": ftxt[2].decode("utf-8"),
                                     "download_docx_bytes": fdocx[2], "docx_text": dt})
        r.check("顾问已下载的三种文件秘密扫描全部零命中", scan["clean"], scan["total_hits"])
        ids["downloads_doc1"] = {"json_bytes": len(fjson[2]), "txt_bytes": len(ftxt[2]),
                                 "docx_bytes": len(fdocx[2])}
        return ids["downloads_doc1"]

    r.phase("p1_import", "1. 顾问导入实际审阅文件并下载三格式", p1_import)

    # ---- 2. 顾问先后两条意见 + 两次 M1 映射还原 ---------------------------- #
    op1 = S.submit_opinion(shen, "ER-2026-0001", {
        "anchor_kind": "clause", "external_no": 3, "quote": q_ext3,
        "content": "意见1（外部第3条）：结算付款与受控底价口径衔接，但底价只有法务批准摘要、无数值与构成。"
                  "请法务确认该摘要足以支撑付款与验收审查；建议明确摘要以法务批准版本为准，摘要更新须重新出具外审文书。",
        "suggested_text": "建议在本条增加：所引定义以法务批准摘要为准，摘要变更时重新核对本条款。"})
    r.check("意见1提交成功并生成回件号", op1["ok"] and op1["seq"] == 1 and op1["return_no"].endswith("-01"), op1)
    o1d = S.get_opinion(legal, op1["opinion_id"])["opinion"]
    r1 = o1d["restoration"]
    r.check("意见1 按 M1 还原：外部第3条 -> 原第8条 ec08（第一次映射还原核验）",
            r1["original_clause_id"] == "ec08" and r1["original_no"] == 8 and r1["quote_match"] is True, r1)
    r.check("意见1 顾问侧回执不含私有映射/原条号",
            "original_clause_id" not in json.dumps(op1, ensure_ascii=False) and "mapping" not in json.dumps(op1))

    op2 = S.submit_opinion(shen, "ER-2026-0001", {
        "anchor_kind": "clause", "external_no": 1, "quote": q_ext1,
        "content": "意见2（外部第1条）：第一期进度款为暂定金额，建议写明暂定金额仅作资金计划与保函核对，"
                  "最终支付以监理确认的已完合格工程量计量结果为准，避免‘暂定’被理解为固定付款额。",
        "suggested_text": "第一期进度款暂定金额仅用于资金计划，最终支付以监理确认的计量结果为准。"})
    r.check("意见2提交成功（顾问先后第二条）", op2["ok"] and op2["seq"] == 2, op2)
    o2d = S.get_opinion(legal, op2["opinion_id"])["opinion"]
    r2 = o2d["restoration"]
    r.check("意见2 按 M1 还原：外部第1条 -> 原第2条 ec02（第二次映射还原核验）",
            r2["original_clause_id"] == "ec02" and r2["original_no"] == 2 and r2["quote_match"] is True, r2)
    ids["op1"] = op1["opinion_id"]; ids["op2"] = op2["opinion_id"]
    correspondence.append(_corr_row(o1d, "M1"))
    correspondence.append(_corr_row(o2d, "M1"))

    # ---- 3. 越权 / 绕过尝试与权限矩阵 ------------------------------------- #
    def p3_attacks() -> dict[str, Any]:
        r.expect_error("顾问锚定文书中不存在的外部第5条 -> EXT_ANCHOR_UNKNOWN(422)",
                        lambda: S.submit_opinion(shen, "ER-2026-0001",
                                                {"external_no": 5, "quote": "x", "content": "越权：对未给条款提意见"}),
                        code="EXT_ANCHOR_UNKNOWN", status=422)
        r.expect_error("顾问绕过别名直接声称原第3条 -> EXT_ALIAS_BYPASS(422)",
                        lambda: S.submit_opinion(shen, "ER-2026-0001",
                                                {"external_no": 3, "original_no": 3,
                                                 "quote": q_ext3, "content": "我指的是正式合同第3条底价条款"}),
                        code="EXT_ALIAS_BYPASS", status=422)
        r.expect_error("顾问引用片段与出具文本不符 -> EXT_QUOTE_MISMATCH(422)",
                        lambda: S.submit_opinion(shen, "ER-2026-0001",
                                                {"external_no": 3, "quote": "顾问凭记忆编造的不存在片段XYZ",
                                                 "content": "错引"}),
                        code="EXT_QUOTE_MISMATCH", status=422)
        r.expect_error("非指定顾问(counsel2)访问 ER-0001 -> 403 EXT_NOT_DESIGNATED",
                        lambda: S.doc_detail(gu, "ER-2026-0001"), code="EXT_NOT_DESIGNATED", status=403)
        r.expect_error("外部顾问直接 PATCH 正式合同条款 -> 403（顾问从未有覆盖权）",
                        lambda: __import__("app.services", fromlist=["update_clause"]).update_clause(
                            shen, S.CID, "ec03", {"text": "顾问直接改原第3条"}),
                        code="FORBIDDEN_ROLE", status=403)
        r.expect_error("外部顾问创建授权 -> 403",
                        lambda: S.create_authorization(shen, {"purpose": "x", "grants": []}),
                        code="FORBIDDEN_ROLE", status=403)
        r.expect_error("采购经办创建外审授权（仅法务）-> 403",
                        lambda: S.create_authorization(officer, {"purpose": "x", "grants": []}),
                        code="FORBIDDEN_ROLE", status=403)
        r.expect_error("外部顾问执行内部取舍 -> 403",
                        lambda: S.triage_opinion(shen, ids["op1"], {"decision": "adopt", "proposed_text": "x"}),
                        code="FORBIDDEN_ROLE", status=403)
        # 越权尝试没有产生任何意见行
        cnt = connect().execute("SELECT COUNT(*) n FROM ext_opinions WHERE consultant_id=?", (shen["id"],)).fetchone()["n"]
        r.check("全部越权/错引尝试均未落库为意见（仍只有2条）", cnt == 2, {"opinion_count": cnt})
        # 原第3条（秘密条款）原文未被改动
        seed_doc = E.ext_sample_doc()
        seed_c03 = next(c["text"] for c in seed_doc["clauses"] if c["id"] == "ec03")
        r.check("被越权指向的原第3条(ec03)原文保持种子内容、秘密标记仍在", _raw_clause("ec03") == seed_c03
                and E.CANARY["clause_c03"] in _raw_clause("ec03"))
        return {"rejected_attempts": 8}

    r.phase("p3_attacks", "3. 顾问试改未授权条款/绕过映射/跨顾问越权", p3_attacks)

    # ---- 4. 外审期间原文改金额（原2 的进度款金额 300万 -> 320万） ---------- #
    def p4_drift_edit() -> dict[str, Any]:
        before = _raw_clause("ec02")
        upd = upsert_variable(officer, S.CID, {
            "key": "ext_milestone_amount", "label": "第一期进度款暂定金额", "kind": "amount",
            "value": "3200000", "unit": "元", "source_clause_id": "ec02"})
        r.check("经办在外审期间将原2第一期进度款金额 3,000,000 -> 3,200,000",
                any(v["key"] == "ext_milestone_amount" and v["value"] == "3200000"
                    for v in upd["variables"]), "variable updated")
        r.check("条款正文标记与结构未被破坏（仍含 ext_milestone_amount 标记）",
                "⟦v:ext_milestone_amount⟧" in _raw_clause("ec02"))
        return {"ec02_before_chars": len(before)}

    r.phase("p4_amount_change", "4. 外审期间原文金额变更", p4_drift_edit)

    # ---- 5. 法务批准别的范围 -> 新授权 + 新文书 ER-0002 + 新映射 M2 -------- #
    def p5_scope2() -> dict[str, Any]:
        grants2 = []
        for no in range(1, 11):
            cid_clause = E.CLAUSE_IDS[no]
            if no in (2, 4, 6, 8, 10):
                grants2.append({"clause_id": cid_clause, "decision": "approved",
                                "summary_id": "sum_ext_floor_01" if no == 8 else None})
            else:
                grants2.append({"clause_id": cid_clause, "decision": "denied"})
        auth2 = S.create_authorization(legal, {
            "contract_id": S.CID, "consultant_id": "acc_counsel_shen",
            "purpose": "付款与验收专项外审·第二范围（增补原第6条发票与税务）",
            "comment_scopes": ["payment_nodes", "acceptance_procedure", "settlement_linkage",
                               "invoice_tax", "misc_provisions"],
            "valid_days": 14, "scope_tag": "expanded", "grants": grants2})
        ids["auth2"] = auth2["id"]; ids["auth2_no"] = auth2["auth_no"]
        r.check("第二范围生成独立授权号 AUTH-EXT-2026-0002", auth2["auth_no"] == "AUTH-EXT-2026-0002", auth2["auth_no"])
        chk = S.check_authorization(legal, auth2["id"])
        r.check("第二范围引用检查通过（5 条就绪，ec08 摘要闭合）", chk["can_issue"] and len(chk["ready"]) == 5
                and not chk["pending"], {"ready": [x["external_no"] for x in chk["ready"]],
                                         "pending": len(chk["pending"])})
        d2env = S.issue_doc(legal, {"authorization_id": auth2["id"]})
        d2 = d2env["doc"]
        ids["doc2"] = d2["doc_no"]
        m2 = d2["mapping"]
        rows2 = [(m["external_no"], m["original_clause_id"], m["original_no"]) for m in m2["clauses"]]
        r.check("新文书号 ER-2026-0002 且 M2 连续外部号 1..5", d2["doc_no"] == "ER-2026-0002"
                and rows2 == [(1, "ec02", 2), (2, "ec04", 4), (3, "ec06", 6),
                              (4, "ec08", 8), (5, "ec10", 10)], rows2)
        r.check("同号不同合同：M2 外部第3条=原6(ec06)，与 M1 外部第3条=原8(ec08) 不同",
                dict((m["external_no"], m["original_clause_id"]) for m in m2["clauses"])[3] == "ec06"
                and dict((m["external_no"], m["original_clause_id"]) for m in d1["mapping"]["clauses"])[3] == "ec08")
        r.check("ER-0002 产物秘密扫描零命中且回读通过",
                d2["disclosure"]["privacy_scan"]["clean"] and d2env["readback"]["ok"])
        # 第二范围顾问侧可见外部第3条是发票条款
        s2 = S.doc_detail(shen, "ER-2026-0002")
        r.check("顾问读取 ER-0002：外部第3条标题为发票开具与税务",
                s2["artifact"]["clauses"][2]["title"] == "发票开具与税务",
                s2["artifact"]["clauses"][2]["title"])
        ids["d2"] = d2
        return {"doc2": d2["doc_no"], "m2_rows": rows2}

    r.phase("p5_scope_change", "5. 变范围：新授权/新文书号/新私有映射", p5_scope2)
    if "d2" not in ids:
        return _report(r, started, ids, correspondence, scan_aggregate, fatal=True)
    d2 = ids["d2"]

    # ---- 6. 变范围后迟回：旧文书的外部第3条仍按 M1 还原到原8 --------------- #
    op3 = S.submit_opinion(shen, "ER-2026-0001", {
        "anchor_kind": "clause", "external_no": 3, "quote": q_ext3,
        "content": "迟回意见（旧文书 ER-2026-0001 外部第3条）：补充——摘要中‘内部价格控制线’"
                  "与第8条衔接的审批节点建议写清；本意见仅针对旧文书，不涉及新范围新增的发票条款。"})
    o3d = S.get_opinion(legal, op3["opinion_id"])["opinion"]
    r3 = o3d["restoration"]
    r.check("迟回意见挂在旧文书 ER-0001 且标记 late_after_scope",
            op3["doc_no"] == "ER-2026-0001" and op3["late_after_scope"] is True
            and o3d["late_after_scope"] == 1, op3)
    r.check("迟回的‘外部第3条’按旧映射 M1 还原到原8(ec08)，绝不按 M2/当前位置套成原6或原3",
            r3["original_clause_id"] == "ec08" and r3["original_no"] == 8, r3)
    ids["op3"] = op3["opinion_id"]
    correspondence.append(_corr_row(o3d, "M1-late"))

    # 新文书上的意见（M2 第一次还原）
    q_inv = "因发票不合规导致的付款延迟，发包人不承担逾期责任。"
    op4 = S.submit_opinion(shen, "ER-2026-0002", {
        "anchor_kind": "clause", "external_no": 3, "quote": q_inv,
        "content": "意见（ER-2026-0002 外部第3条=发票条款）：建议明确发票不合规时承包人补开期限与"
                  "发包人付款期限相应顺延的计算方式，避免付款延迟责任争议。"})
    o4d = S.get_opinion(legal, op4["opinion_id"])["opinion"]
    r4 = o4d["restoration"]
    r.check("新文书意见按 M2 还原：外部第3条 -> 原第6条 ec06",
            r4["original_clause_id"] == "ec06" and r4["original_no"] == 6, r4)
    r.check("同一外部号‘第3条’在两份文书分别还原到 ec08 与 ec06，映射严格按各自文书",
            o3d["restoration"]["original_clause_id"] == "ec08"
            and o4d["restoration"]["original_clause_id"] == "ec06")
    ids["op4"] = op4["opinion_id"]
    correspondence.append(_corr_row(o4d, "M2"))

    # ---- 7. 内部漂移对照 + 经办取舍 + 候选应用（顾问无写权） --------------- #
    def p7_adopt() -> dict[str, Any]:
        # 意见1：采纳，候选为 ec08 原标记文本 + 经办确认的补充句
        ec08_raw = _raw_clause("ec08")
        cand1_text = ec08_raw + " 本条所涉受控底价定义，以法务部批准的必要摘要为对外审查口径；" \
                                "摘要或授权范围变更时，须重新出具外审文书并按新映射核对顾问回件。"
        t1 = S.triage_opinion(officer, ids["op1"],
                              {"decision": "adopt", "note": "意见1成立：摘要闭合充分，补充口径治理句；候选由经办在原条款命名空间内拟定",
                               "proposed_text": cand1_text})
        r.check("意见1 取舍=采纳并生成候选（未直接改合同）",
                t1["opinion"]["status"] == "triaged" and t1["opinion"]["candidate"]["clause_id"] == "ec08"
                and "applied" not in t1["opinion"]["status"], t1["opinion"]["status"])
        applied1 = S.apply_candidate(officer, ids["op1"])
        r.check("候选1应用到正式工作稿 ec08（经既有编辑闸门，work_revision 递增）",
                applied1["opinion"]["status"] == "applied" and applied1["work_revision"] >= 2
                and "摘要或授权范围变更时" in _raw_clause("ec08"),
                {"rev": applied1.get("work_revision")})
        # 意见2：修改采纳；此时 ec02 金额已改，漂移对照必须列出金额差异
        ec02_raw = _raw_clause("ec02")
        t2 = S.triage_opinion(officer, ids["op2"], {
            "decision": "modify",
            "note": "外审期间金额已由300万调整为320万（经办已另行变更）；顾问‘暂定金额以计量为准’的建议与新金额不冲突，"
                    "在候选中保留变量标记，不写死金额。",
            "proposed_text": ec02_raw + " 第一期进度款暂定金额仅用于资金计划与保函核对，"
                                          "最终支付以监理确认的已完合格工程量计量结果为准；金额调整须经经办与批准人复核。"})
        drift = t2["opinion"]["drift_live"]
        drift_seg_text = json.dumps(drift.get("segments", []), ensure_ascii=False)
        r.check("意见2 漂移对照检出外审期间金额改动（3,000,000 -> 3,200,000），回件原文保持原意见",
                drift["changed"] and "3,000,000" in drift.get("issued_text", "")
                and "3,200,000" in drift.get("current_text", "")
                and ("del" in drift_seg_text and "add" in drift_seg_text),
                {"changed": drift.get("changed"),
                 "issued_has_old": "3,000,000" in drift.get("issued_text", ""),
                 "current_has_new": "3,200,000" in drift.get("current_text", ""),
                 "segments_tail": drift.get("segments", [])[-4:]})
        r.check("意见2 原意见与引用片段未被漂移改动覆盖（回件保原意见）",
                o2d["content"].startswith("意见2（外部第1条）") and o2d["quote"] == q_ext1)
        applied2 = S.apply_candidate(officer, ids["op2"])
        r.check("候选2应用到 ec02，补充句落稿且金额变量仍为 3200000",
                applied2["opinion"]["status"] == "applied"
                and "最终支付以监理确认的已完合格工程量计量结果为准" in _raw_clause("ec02")
                and any(v["key"] == "ext_milestone_amount" and v["value"] == "3200000"
                        for v in S.overview(officer)["variables"]))
        # 重复应用被拒
        r.expect_error("候选不能重复应用", lambda: S.apply_candidate(officer, ids["op1"]),
                       code="EXT_CANDIDATE_APPLIED", status=409)
        # 应用后完整性校验无 error
        from . import protocol as P
        from .db import connect as _c
        conn = _c()
        try:
            doc = S.load_working_doc(conn, S.CID)
            problems = P.validate_doc(doc)
            errs = [p for p in problems if p["severity"] == "error"]
            r.check("采纳应用后工作稿完整性校验无 error（标记/引用/变量仍闭合）", not errs, errs[:3])
        finally:
            conn.close()
        correspondence[0].update({"triage": "adopt", "applied_clause": "ec08",
                                  "final_text_has_addition": "摘要或授权范围变更时" in _raw_clause("ec08")})
        correspondence[1].update({"triage": "modify_adopt", "applied_clause": "ec02",
                                  "final_text_has_addition": "最终支付以监理确认" in _raw_clause("ec02")})
        return {"applied": ["op1->ec08", "op2->ec02"]}

    r.phase("p7_adopt", "7. 漂移对照·法务/经办取舍·候选应用（顾问无写权）", p7_adopt)

    # ---- 8. 循环摘要 / 未解析摘要引用检测 + 待补授权 ------------------------ #
    def p8_cycle() -> dict[str, Any]:
        doc = E.ext_sample_doc()
        grants4 = [{"clause_id": f"ec{n:02d}", "decision": "approved"} for n in E.GRANTED_ORIGINAL_NOS]
        bad_cycle = E.plan_alias_document(
            doc, doc_no="ER-CYCLE", authorization_id="a_cycle", issued_at=now_iso(),
            issuer_name="法务", issuer_org="法务部",
            recipient={"account_id": "acc_counsel_shen", "display_name": "沈砚秋", "org": "明衡"},
            purpose="循环摘要自检", comment_scopes=[], valid_from="", valid_to="",
            grants=grants4, summaries=E.CYCLE_SUMMARIES)
        cyc_codes = [p["code"] for p in bad_cycle["problems"]]
        r.check("循环摘要链被检出 E_SUMMARY_CYCLE", "E_SUMMARY_CYCLE" in cyc_codes,
                [p.get("cycle") for p in bad_cycle["problems"] if p["code"] == "E_SUMMARY_CYCLE"])
        pend = {p["clause_id"]: p["reason"] for p in bad_cycle["pending"]}
        r.check("循环摘要不足以闭合：原8(ec08)列待补授权且不进出具文书",
                pend.get("ec08") == "summary_chain_broken"
                and [c["external_no"] for c in bad_cycle["artifact"]["clauses"]] == [1, 2, 3]
                and all(c["title"] != "结算付款与验收挂钩" for c in bad_cycle["artifact"]["clauses"]),
                pend)
        scan_bad = E.scan_export_bundle({"bad_cycle_artifact": E.canonical(bad_cycle["artifact"])})
        r.check("即便摘要链异常，已裁剪产物仍不含任何秘密（不偷带原文）", scan_bad["clean"], scan_bad["total_hits"])
        unresolved = E.plan_alias_document(
            doc, doc_no="ER-UNRES", authorization_id="a_unres", issued_at=now_iso(),
            issuer_name="法务", issuer_org="法务部",
            recipient={"display_name": "沈砚秋"}, purpose="未解析摘要自检", comment_scopes=[],
            valid_from="", valid_to="", grants=grants4,
            summaries=[{"code": "SUM-BROKEN", "title": "断链摘要", "source_clause_id": "ec05",
                        "approved_text": "口径见 ⟦x:SUM-NOT-APPROVED⟧。"}])
        r.check("未批准/不存在的摘要别名被检出且 ec08 待补授权",
                any(p["code"] == "E_ALIAS_UNRESOLVED" for p in unresolved["problems"])
                and any(p["clause_id"] == "ec08" for p in unresolved["pending"]),
                [p["code"] for p in unresolved["problems"]])
        # 对照：干净摘要计划 ok 且 4 条齐全（主文书即此路径的持久化结果）
        good = E.plan_alias_document(
            doc, doc_no="ER-GOOD", authorization_id="a_good", issued_at=now_iso(),
            issuer_name="法务", issuer_org="法务部", recipient={"display_name": "沈砚秋"},
            purpose="干净摘要对照", comment_scopes=[], valid_from="", valid_to="",
            grants=grants4, summaries=[dict(E.GOOD_FLOOR_SUMMARY)])
        r.check("法务批准的必要摘要闭合：计划 ok、4 条就绪、无待补",
                good["ok"] and len(good["ready"]) == 4 and not good["pending"])
        return {"cycle_detected": True, "unresolved_detected": True}

    r.phase("p8_cycle", "8. 循环摘要引用 / 断链摘要 / 待补授权", p8_cycle)

    # ---- 9. 撤权：停止新领取与新意见；旧副本披露保留；新范围不受影响 -------- #
    def p9_revoke() -> dict[str, Any]:
        rev = S.revoke_authorization(legal, ids["auth1"], {"reason": "样例：主范围复核后撤销，后续以第二范围文书为准"})
        r.check("法务撤销主授权 AUTH-EXT-2026-0001", rev["status"] == "revoked"
                and any(d["doc_no"] == "ER-2026-0001" and d["status"] == "revoked" for d in rev["docs"]),
                {"status": rev["status"], "docs": rev["docs"]})
        d1env = S.doc_detail(legal, "ER-2026-0001")
        d1_after = d1env["doc"]
        r.check("ER-0001 文书状态置 revoked（3 条意见与事实保留）",
                d1_after["status"] == "revoked" and len(d1env["opinions"]) == 3,
                {"status": d1_after["status"], "opinions": len(d1env["opinions"])})
        r.expect_error("撤权后顾问提交新意见 -> 409 EXT_DOC_REVOKED",
                        lambda: S.submit_opinion(shen, "ER-2026-0001",
                                                {"external_no": 1, "quote": q_ext1, "content": "撤权后试图提交"}),
                        code="EXT_DOC_REVOKED", status=409)
        r.expect_error("撤权后顾问新下载 ER-0001 -> 409",
                        lambda: S.download_doc(shen, "ER-2026-0001", "json"),
                        code="EXT_DOC_REVOKED", status=409)
        r.expect_error("撤权后顾问从平台新导入 ER-0001 -> 409",
                        lambda: S.import_delivered(shen, "ER-2026-0001"),
                        code="EXT_DOC_REVOKED", status=409)
        cd1 = S.doc_detail(shen, "ER-2026-0001")
        r.check("撤权后顾问仍可查看旧文书的实际披露说明，且不再获得产物正文",
                cd1.get("status") == "revoked" and cd1.get("artifact") is None
                and bool(cd1.get("disclosure_notice")) and len(cd1["manifest"]["clauses"]) == 4
                and cd1.get("privacy_clean") is not False,
                {"has_notice": bool(cd1.get("disclosure_notice")),
                 "manifest_clauses": len(cd1["manifest"]["clauses"]), "artifact": cd1.get("artifact"),
                 "privacy_clean": cd1.get("privacy_clean")})
        # 撤销不删除已落盘文件（不声称删链接收回副本）
        from pathlib import Path
        p = E.EXT_FILES_DIR / "ER-2026-0001.docx"
        r.check("撤销后已生成的文书文件仍保留在服务端证据目录（不做删除/收回承诺）", p.exists() and p.stat().st_size > 3000)
        # 第二范围文书仍有效，顾问可继续访问/提交
        cd2 = S.doc_detail(shen, "ER-2026-0002")
        r.check("撤旧权不影响新范围 ER-0002：顾问仍可读取产物", cd2.get("status") == "issued" and cd2.get("artifact") is not None)
        op5 = S.submit_opinion(shen, "ER-2026-0002", {
            "anchor_kind": "summary", "alias": E.SUMMARY_ALIAS,
            "content": "第二范围下对定义摘要衔接的补充意见（摘要锚点）。"})
        r.check("新范围文书在旧授权撤销后仍可提交意见（摘要锚点还原到 ec05 来源）",
                op5["ok"] and op5["accepted_anchor"]["alias"] == E.SUMMARY_ALIAS, op5)
        ids["op5"] = op5["opinion_id"]
        return {"revoked_doc": "ER-2026-0001", "new_scope_still_active": True}

    r.phase("p9_revoke", "9. 批准后撤销：停新领取/新提交，披露保留，新范围隔离", p9_revoke)

    # ---- 10. 全产物隐私扫描 + 顾问响应塑形扫描 + 阴性对照 --------------- #
    def p10_scan() -> dict[str, Any]:
        targets: dict[str, Any] = {}
        for doc_no in ("ER-2026-0001", "ER-2026-0002"):
            d = S.doc_detail(legal, doc_no)["doc"]
            targets[f"{doc_no}_artifact_json"] = E.canonical(d["artifact"])
            targets[f"{doc_no}_txt"] = d["rendered_text"]
            from pathlib import Path
            p = Path(d["docx_path"])
            targets[f"{doc_no}_docx_bytes"] = p.read_bytes() if p.exists() else E.build_review_docx(d["artifact"])
            targets[f"{doc_no}_docx_text"] = E.extract_docx_text(targets[f"{doc_no}_docx_bytes"])
        for oid in (ids.get("op1"), ids.get("op2"), ids.get("op3"), ids.get("op4"), ids.get("op5")):
            if oid:
                o = S.get_opinion(legal, oid)["opinion"]
                targets[f"return_{oid}"] = E.canonical(o["return_file"])
        scan = E.scan_export_bundle(targets)
        scan_aggregate["export_scan"] = {"clean": scan["clean"], "total_hits": scan["total_hits"],
                                         "targets": [{"target": x["target"], "bytes": x["bytes"], "hits": len(x["hits"])}
                                                     for x in scan["results"]]}
        r.check("全部实际导出产物（2 文书×4 格式面 + 5 份回件）秘密扫描零命中",
                scan["clean"] and scan["total_hits"] == 0, scan_aggregate["export_scan"])
        # 顾问侧整体塑形响应不得含秘密目录任何 token / 私有映射字段
        shen_blob = _counsel_blob(shen)
        counsel_scan = E.scan_text("counsel_overview_blob", shen_blob)
        r.check("顾问账号 overview 全量响应无秘密 token", counsel_scan["clean"], counsel_scan["hits"][:3])
        r.check("顾问响应不含私有映射字段 original_clause_id/mapping_json",
                "original_clause_id" not in shen_blob and "mapping_json" not in shen_blob
                and "source_pins" not in shen_blob)
        cd2_blob = json.dumps(S.doc_detail(shen, "ER-2026-0002"), ensure_ascii=False)
        r.check("顾问读取 ER-0002 详情响应无秘密/无映射",
                E.scan_text("counsel_doc2", cd2_blob)["clean"]
                and "original_clause_id" not in cd2_blob and "mapping" not in cd2_blob)
        # 阴性对照：源头风险面 + 全部原条款 + 内部法务备注必须能被目录命中
        ov = S.overview(legal)
        source_blob = E.canonical(ov["risk_bundle"]) + E.canonical(
            {"clauses": ov["clauses"]})
        conn = connect()
        try:
            note = conn.execute("SELECT content FROM legal_notes WHERE id='note_ext_legal_floor'").fetchone()
            source_blob += note["content"] if note else ""
        finally:
            conn.close()
        neg = E.scan_text("source_side_all", source_blob)
        keys = {h["key"] for h in neg["hits"]}
        required = {"clause_c03", "clause_c05", "legal_note", "docx_metadata", "docx_comment",
                    "json_field", "attachment_index", "edit_history", "floor_raw", "secret_title_1",
                    "secret_title_2"}
        r.check("阴性对照：源头风险面/原条款/内部批注确实含全部秘密标记（扫描目录有效，而非空扫）",
                required <= keys, sorted(keys))
        scan_aggregate["source_negative_keys"] = sorted(keys)
        return {"export_targets": len(targets), "source_hit_keys": sorted(keys)}

    r.phase("p10_scan", "10. 实际产物字节扫描·顾问塑形扫描·源头阴性对照", p10_scan)

    # ---- 11. 一一对应矩阵 + 统计 ------------------------------------------ #
    def p11_matrix() -> dict[str, Any]:
        # op1/op2 已在阶段2入矩阵，op3/op4 已在阶段6入矩阵；此处补 op5（摘要锚点）
        if ids.get("op5"):
            o5 = S.get_opinion(legal, ids["op5"])["opinion"]
            correspondence.append(_corr_row(o5, "M2-summary"))
        by_id = {c["opinion_id"]: c for c in correspondence}
        # 最终一致性断言
        ec02_now = _raw_clause("ec02"); ec08_now = _raw_clause("ec08"); ec03_now = _raw_clause("ec03")
        r.check("对应矩阵覆盖 5 条意见且每条都有 文书号/外部锚点/还原原条款/引用核验",
                len(correspondence) == 5 and all(c["restored_clause_id"] for c in correspondence)
                and all(c["quote_match"] is True for c in correspondence if c["anchor_kind"] == "clause"),
                correspondence)
        r.check("原文↔改稿对应：ec08 含意见1采纳句、ec02 含意见2采纳句、ec03 未被任何流程改动",
                "摘要或授权范围变更时" in ec08_now and "最终支付以监理确认" in ec02_now
                and E.CANARY["clause_c03"] in ec03_now)
        # 统计：实际导出可见片段与回件映射
        ov = S.overview(legal)
        stats = {"docs": [], "mapping_restorations": {}}
        for d in ov["docs"]:
            stats["docs"].append({"doc_no": d["doc_no"], "status": d["status"],
                                  "visible_fragments": d["disclosure"]["stats"]["visible_fragments"],
                                  "visible_text_chars": d["disclosure"]["stats"]["visible_text_chars"],
                                  "internal_total_clauses": d["disclosure"]["stats"]["internal_original_clause_total"],
                                  "internal_not_disclosed": d["disclosure"]["stats"]["internal_not_disclosed_count"],
                                  "download_count": d["download_count"], "opinion_count": d["opinion_count"]})
        for o in ov["opinions"]:
            key = f"{o['doc_no']}@{o['restoration'].get('mapping_authorization_id','?')[:12]}"
            stats["mapping_restorations"].setdefault(o["doc_no"], 0)
            if o["restoration"].get("original_clause_id"):
                stats["mapping_restorations"][o["doc_no"]] += 1
        r.check("统计产出：ER-0001 共 3 次映射还原（意见1/2/迟回3），ER-0002 共 2 次（意见4/摘要意见5）",
                stats["mapping_restorations"].get("ER-2026-0001") == 3
                and stats["mapping_restorations"].get("ER-2026-0002") == 2, stats["mapping_restorations"])
        scan_aggregate["stats"] = stats
        return stats

    r.phase("p11_matrix", "11. 原文/导出/顾问所指/内部改稿一一对应与计量", p11_matrix)

    return _report(r, started, ids, correspondence, scan_aggregate)


def _corr_row(o: dict[str, Any], mapping_tag: str) -> dict[str, Any]:
    rest = o.get("restoration", {})
    cand = o.get("candidate", {}) or {}
    return {
        "opinion_id": o["id"], "seq": o["seq"], "doc_no": o["doc_no"], "mapping": mapping_tag,
        "anchor_kind": o["anchor_kind"], "external_no": o.get("external_no"), "alias": o.get("alias_code"),
        "quote": o.get("quote", "")[:60], "quote_match": bool(rest.get("quote_match", True)),
        "restored_clause_id": rest.get("original_clause_id"),
        "restored_original_no": rest.get("original_no"),
        "restored_title": rest.get("original_title"),
        "late_after_scope": bool(o.get("late_after_scope")),
        "triage": o.get("triage_decision", ""), "status": o.get("status"),
        "candidate_clause": cand.get("clause_id"),
        "applied_clause": o.get("applied_clause_id", ""),
    }


def _report(r: Reporter, started: str, ids: dict[str, Any], correspondence: list[dict[str, Any]],
            scan_aggregate: dict[str, Any], fatal: bool = False) -> dict[str, Any]:
    finished = now_iso()
    phase_errors = [p for p in r.phases if p.get("error")]
    ok = (not fatal and not phase_errors and all(c["ok"] for c in r.checks))
    return {
        "ok": ok, "started_at": started, "finished_at": finished,
        "protocol": E.EXT_SPEC, "chosen_mode": "alias（开发者选定的唯一成稿协议；不提供模式切换按钮）",
        "total_checks": len(r.checks), "passed_checks": sum(1 for c in r.checks if c["ok"]),
        "checks": r.checks, "phases": r.phases, "correspondence": correspondence,
        "stats": scan_aggregate.get("stats", {}), "leak_scan": scan_aggregate.get("export_scan", {}),
        "source_negative_keys": scan_aggregate.get("source_negative_keys", []),
        "ids": ids,
        "fatal": fatal, "phase_errors": [{"key": p["key"], "error": p.get("error")} for p in phase_errors],
        "privacy_principle": "隐私证明来自实际导出文件文本/字节对秘密目录的扫描与顾问侧塑形扫描；"
                             "artifact_hash 仅证明完整性，不作为隐私证明。",
    }


if __name__ == "__main__":
    from .db import init_db
    init_db()
    rep = run_ext_demo()
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    print("\n==== EXT DEMO SUMMARY ====")
    print(f"overall_ok={rep['ok']} checks={rep['passed_checks']}/{rep['total_checks']}")
    for p in rep["phases"]:
        print(f"[{'PASS' if p['ok'] else 'FAIL'}] {p['key']} — {p['title']}"
              + (f" ERROR={p['error']['message']}" if p.get('error') else ""))
    for c in rep["checks"]:
        if not c["ok"]:
            print("  [FAIL]", c["name"], str(c["detail"])[:300])
    raise SystemExit(0 if rep["ok"] else 1)

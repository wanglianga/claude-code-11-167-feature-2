#!/usr/bin/env python3
"""受限合同外审 HTTP 端到端验证（仅标准库）。

对运行中的 FastAPI 服务执行：外审自检电池（/api/ext-review/verify，75 项）
-> 重置干净样例 -> 登录角色 -> 法务内部风险面/授权总览 -> 顾问导入/下载/
两条意见/越权拦截 -> 变范围新文书新映射 -> 迟回按旧映射还原 ->
内部取舍与候选应用 -> 撤权闸门与披露保留 -> 顾问侧响应/产物秘密扫描。

用法：
    # 先启动后端（见 README），然后：
    /opt/python-3.12/bin/python3 scripts/verify_ext_review.py http://127.0.0.1:8000
退出码 0 表示全部通过。
"""

from __future__ import annotations

import io
import json
import sys
import urllib.error
import urllib.request
import zipfile

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"

# 与 backend/app/extreview.py 秘密目录保持一致的高信号标记（HTTP 侧独立抄写）。
SECRETS = [
    "EXT-CANARY-C03-底价构成-7Q2K",
    "EXT-CANARY-C05-底价定义-4T8N",
    "EXT-CANARY-LEGALNOTE-6F2W",
    "EXT-CANARY-DOCMETA-2A9X",
    "EXT-CANARY-WORDCOMMENT-5C8V",
    "EXT-CANARY-JSONFIELD-7D3R",
    "EXT-CANARY-ATTACHINDEX-9E6B",
    "EXT-CANARY-HISTORY-4B9M",
    "8600000", "8,600,000", "内部受控底价",
    "报价构成与底价控制", "价格术语与受控底价定义",
]
# 内部法务总览**应当**携带的源头风险标记（证明内部风险面真实存在且与外发面隔离）。
# 法务私域备注在合同详情接口的 notes 中单独核验（见下）。
INTERNAL_CANARIES = ["EXT-CANARY-C03-底价构成-7Q2K", "EXT-CANARY-DOCMETA-2A9X",
                     "EXT-CANARY-ATTACHINDEX-9E6B", "EXT-CANARY-HISTORY-4B9M"]

LEGAL = "acc_legal"
OFFICER = "acc_officer"
SHEN = "acc_counsel_shen"
GU = "acc_counsel_gu"

failures: list[str] = []
passes = 0


def call(method: str, path: str, account: str | None = None, body: dict | None = None,
         binary: bool = False):
    url = BASE + path
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if account:
        headers["X-Account-Id"] = account
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as e:
        raw = e.read()
        status = e.code
    if binary:
        return status, raw
    text = raw.decode("utf-8", errors="replace")
    try:
        return status, json.loads(text)
    except json.JSONDecodeError:
        return status, {"_raw": text[:1000]}


def check(name: str, ok: bool, detail: str = "") -> None:
    global passes
    if ok:
        passes += 1
        print(f"  [PASS] {name} {detail}")
    else:
        failures.append(f"{name} {detail}")
        print(f"  [FAIL] {name} {detail}")


def scan_clean(name: str, blob: str) -> bool:
    hit = [s for s in SECRETS if s in (blob or "")]
    check(name, not hit, f"hits={hit[:3]} bytes={len(blob or '')}")
    return not hit


def docx_text(raw: bytes) -> tuple[str, str]:
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        doc = zf.read("word/document.xml").decode("utf-8", errors="replace")
        core = zf.read("docProps/core.xml").decode("utf-8", errors="replace")
    import re
    doc = re.sub(r"<[^>]+>", "", doc)
    return doc, core


def main() -> int:
    print(f"== 受限外审 HTTP 验证目标：{BASE} ==")
    st, h = call("GET", "/api/health")
    check("健康检查 200", st == 200 and h.get("ok") is True, str(h)[:80])

    for username, acc in (("legal", LEGAL), ("officer", OFFICER), ("counsel", SHEN), ("counsel2", GU)):
        st, r = call("POST", "/api/auth/login", body={"username": username, "password": "demo1234"})
        check(f"登录 {username}", st == 200 and r.get("account", {}).get("id") == acc, f"status={st}")
    st, r = call("POST", "/api/auth/login", body={"username": "counsel", "password": "bad"})
    check("顾问错误密码 401", st == 401 and r.get("error", {}).get("code") == "LOGIN_FAILED", f"status={st}")

    print("\n== 运行服务端外审自检电池（/api/ext-review/verify） ==")
    st, rep = call("POST", "/api/ext-review/verify", body={})
    check("外审自检接口 200", st == 200, f"status={st}")
    if st == 200:
        check("外审电池 overall_ok=true 且 75/75", rep.get("ok") is True
              and rep.get("passed_checks") == 75 and rep.get("total_checks") == 75,
              f"{rep.get('passed_checks')}/{rep.get('total_checks')}")
        failed = [c["name"] for c in rep.get("checks", []) + rep.get("extra_checks", []) if not c["ok"]]
        check("电池内无失败检查", not failed, str(failed[:5]))
        for p in rep.get("phases", []):
            check(f"演示阶段 {p['key']}", p.get("ok") is True,
                  p.get("error", {}).get("message", "") if p.get("error") else "")

    print("\n== 重置为干净样例，开始 HTTP 全流程 ==")
    st, _ = call("POST", "/api/ext-review/demo/reset", body={})
    check("外审样例重置 200", st == 200, f"status={st}")

    st, ov = call("GET", "/api/ext-review/overview", account=LEGAL)
    legal_blob = json.dumps(ov, ensure_ascii=False)
    check("法务总览 200 且含 10 条款/1 授权/ER-0001/风险面",
          st == 200 and ov.get("view") == "internal" and len(ov.get("clauses", [])) == 10
          and any(d["doc_no"] == "ER-2026-0001" for d in ov.get("docs", []))
          and ov.get("risk_bundle") is not None, f"status={st}")
    check("法务内部总览按设计携带源头秘密标记（内部私域，不对顾问开放）",
          all(c in legal_blob for c in INTERNAL_CANARIES), "内部风险面可见性对照")
    st, cdet = call("GET", "/api/contracts/ct_ext_review_demo", account=LEGAL)
    notes_blob = json.dumps(cdet.get("notes", []), ensure_ascii=False)
    check("法务合同详情可见内部批注中的秘密标记（该面永不进入外审产物）",
          st == 200 and "EXT-CANARY-LEGALNOTE-6F2W" in notes_blob, f"status={st}")

    st, cov = call("GET", "/api/ext-review/overview", account=SHEN)
    cov_blob = json.dumps(cov, ensure_ascii=False)
    check("顾问沈砚秋总览仅见指定的 ER-0001",
          st == 200 and cov.get("view") == "counsel"
          and [d["doc_no"] for d in cov.get("docs", [])] == ["ER-2026-0001"],
          str([d.get("doc_no") for d in cov.get("docs", [])]))
    scan_clean("顾问总览响应无秘密 token", cov_blob)
    check("顾问总览不含私有映射字段", "original_clause_id" not in cov_blob
          and "mapping_json" not in cov_blob and "source_pins" not in cov_blob)

    st, guov = call("GET", "/api/ext-review/overview", account=GU)
    check("未被指定的顾问顾清言看不到任何文书", st == 200 and guov.get("docs") == [], str(guov.get("docs")))

    st, imp = call("POST", "/api/ext-review/docs/ER-2026-0001/import", account=SHEN)
    check("顾问导入送达文件并回读通过",
          st == 200 and imp.get("readback", {}).get("ok") is True
          and imp["readback"].get("clause_count") == 4, f"status={st}")

    st, art = call("GET", "/api/ext-review/docs/ER-2026-0001/artifact", account=SHEN)
    art_blob = json.dumps(art, ensure_ascii=False)
    check("顾问获取别名文书产物：外部第3条=结算付款条款",
          st == 200 and art["artifact"]["clauses"][2]["title"] == "结算付款与验收挂钩"
          and art["readback"]["ok"], f"status={st}")
    scan_clean("顾问产物 JSON 无秘密", art_blob)
    check("顾问产物不含映射结构", "original_clause_id" not in art_blob and "mapping" not in art_blob)

    for fmt, magic in (("json", b"{"), ("txt", None), ("docx", b"PK")):
        st, raw = call("GET", f"/api/ext-review/docs/ER-2026-0001/download?fmt={fmt}",
                       account=SHEN, binary=True)
        magic_ok = magic is None or raw[:len(magic)] == magic
        check(f"顾问下载 {fmt} 200 且内容真实", st == 200 and magic_ok and len(raw) > 1000,
              f"status={st} bytes={len(raw)} magic={raw[:2]!r}")
        if fmt == "docx":
            try:
                doc_text, core = docx_text(raw)
                scan_clean("下载 docx 正文/元数据无秘密", doc_text + core)
                check("docx 元数据不含原底稿作者/自定义秘密",
                      "王立业" not in core and "8600000" not in core and "CANARY" not in core)
            except Exception as e:  # noqa: BLE001
                check("下载 docx 可解析", False, str(e))
        else:
            scan_clean(f"下载 {fmt} 无秘密", raw.decode("utf-8", errors="replace"))

    q3 = "任何结算付款在内部审批中不得低于该定义确定的控制口径"
    q1 = "各期付款均以监理计量报告与承包人开具的合格发票为前提"
    st, o1 = call("POST", "/api/ext-review/docs/ER-2026-0001/opinions", account=SHEN, body={
        "anchor_kind": "clause", "external_no": 3, "quote": q3,
        "content": "HTTP意见1：外部第3条摘要口径请法务确认充分性。"})
    check("顾问意见1提交成功 seq=1", st == 200 and o1.get("seq") == 1 and o1.get("ok") is True,
          f"status={st} {o1.get('error', {})}")

    st, o2 = call("POST", "/api/ext-review/docs/ER-2026-0001/opinions", account=SHEN, body={
        "anchor_kind": "clause", "external_no": 1, "quote": q1,
        "content": "HTTP意见2：第一期暂定进度款以计量为准。"})
    check("顾问意见2提交成功 seq=2", st == 200 and o2.get("seq") == 2, f"status={st}")

    st, r = call("POST", "/api/ext-review/docs/ER-2026-0001/opinions", account=SHEN, body={
        "external_no": 5, "quote": "x", "content": "越权锚点"})
    check("越权锚点外部第5条被拒 422 EXT_ANCHOR_UNKNOWN",
          st == 422 and r.get("error", {}).get("code") == "EXT_ANCHOR_UNKNOWN",
          f"status={st} {r.get('error', {}).get('code')}")

    st, r = call("POST", "/api/ext-review/docs/ER-2026-0001/opinions", account=SHEN, body={
        "external_no": 3, "original_no": 3, "quote": q3, "content": "绕过别名指原第3条"})
    check("绕过映射声称原第3条被拒 422 EXT_ALIAS_BYPASS",
          st == 422 and r.get("error", {}).get("code") == "EXT_ALIAS_BYPASS",
          f"status={st}")

    st, r = call("GET", "/api/ext-review/docs/ER-2026-0001", account=GU)
    check("非指定顾问访问文书 403", st == 403 and r.get("error", {}).get("code") == "EXT_NOT_DESIGNATED",
          f"status={st}")

    st, r = call("PATCH", "/api/contracts/ct_ext_review_demo/clauses/ec03", account=SHEN,
                 body={"text": "顾问直接改原第3条"})
    check("顾问直接改正式合同条款被 403", st == 403, f"status={st}")

    st, r = call("POST", "/api/ext-review/authorizations", account=SHEN, body={"purpose": "x", "grants": []})
    check("顾问创建授权被 403", st == 403, f"status={st}")
    st, r = call("POST", "/api/ext-review/authorizations", account=OFFICER, body={"purpose": "x", "grants": []})
    check("经办创建授权（仅法务）被 403", st == 403, f"status={st}")

    print("\n== 变范围：法务第二授权 + ER-2026-0002 新映射 ==")
    grants2 = [{"clause_id": f"ec{n:02d}", "decision": "approved" if n in (2, 4, 6, 8, 10) else "denied",
                "summary_id": "sum_ext_floor_01" if n == 8 else None} for n in range(1, 11)]
    st, a2 = call("POST", "/api/ext-review/authorizations", account=LEGAL, body={
        "consultant_id": SHEN, "purpose": "HTTP第二范围（增补发票税务）",
        "comment_scopes": ["payment_nodes", "acceptance_procedure", "settlement_linkage",
                           "invoice_tax", "misc_provisions"], "valid_days": 14,
        "scope_tag": "expanded", "grants": grants2})
    check("法务创建第二授权 AUTH-EXT-2026-0002", st == 200 and a2.get("auth_no") == "AUTH-EXT-2026-0002",
          f"status={st} {a2.get('error', {})}")
    auth1_id = ov["authorizations"][0]["id"]
    st, d2 = call("POST", "/api/ext-review/docs", account=LEGAL, body={"authorization_id": a2.get("id")})
    check("出具 ER-2026-0002", st == 200 and d2.get("doc", {}).get("doc_no") == "ER-2026-0002",
          f"status={st} {d2.get('error', {})}")
    m2 = {m["external_no"]: m["original_clause_id"]
          for m in d2.get("doc", {}).get("mapping", {}).get("clauses", [])}
    check("M2 外部第3条=原6 ec06（与 M1 外部第3条=ec08 不同）",
          m2.get(3) == "ec06" and m2.get(4) == "ec08", str(m2))
    # 出具响应是法务内部信封（含私有映射中的原标题，属法务可见范围）；
    # 隐私边界只要求其中的**实际导出产物 artifact** 干净。
    scan_clean("ER-0002 实际导出 artifact 无秘密",
               json.dumps(d2.get("doc", {}).get("artifact", {}), ensure_ascii=False))

    st, late = call("POST", "/api/ext-review/docs/ER-2026-0001/opinions", account=SHEN, body={
        "anchor_kind": "clause", "external_no": 3, "quote": q3,
        "content": "HTTP迟回：旧文书外部第3条补充意见"})
    check("变范围后迟回旧文书成功且标记 late_after_scope",
          st == 200 and late.get("late_after_scope") is True and late.get("seq") == 3, f"status={st}")
    st, od = call("GET", f"/api/ext-review/opinions/{late.get('opinion_id')}", account=LEGAL)
    check("迟回意见按 M1 还原到原8 ec08",
          st == 200 and od["opinion"]["restoration"]["original_clause_id"] == "ec08",
          str(od.get("opinion", {}).get("restoration", {})))

    q_inv = "因发票不合规导致的付款延迟，发包人不承担逾期责任。"
    st, o4 = call("POST", "/api/ext-review/docs/ER-2026-0002/opinions", account=SHEN, body={
        "anchor_kind": "clause", "external_no": 3, "quote": q_inv,
        "content": "HTTP新文书意见：发票补开与付款顺延"})
    check("新文书意见提交成功 seq=1", st == 200 and o4.get("seq") == 1, f"status={st}")
    st, od4 = call("GET", f"/api/ext-review/opinions/{o4.get('opinion_id')}", account=LEGAL)
    check("M2 还原核验 ec06",
          od4["opinion"]["restoration"]["original_clause_id"] == "ec06",
          str(od4.get("opinion", {}).get("restoration", {})))

    print("\n== 内部取舍与候选应用（经办，候选为完整原条款文本） ==")
    ec08_raw = next(c["text"] for c in ov["clauses"] if c["id"] == "ec08")
    cand1 = ec08_raw + " 本条所涉受控底价定义以法务批准摘要为对外审查口径，摘要或授权变更须重新出具外审文书。"
    st, t1 = call("POST", f"/api/ext-review/opinions/{o1.get('opinion_id')}/triage", account=OFFICER, body={
        "decision": "adopt", "note": "HTTP 取舍：采纳，候选由经办在原条款标记命名空间内拟定",
        "proposed_text": cand1})
    check("意见1 取舍成功形成 ec08 候选",
          st == 200 and t1.get("opinion", {}).get("candidate", {}).get("clause_id") == "ec08",
          f"status={st} {t1.get('error', {})}")
    st, ap1 = call("POST", f"/api/ext-review/opinions/{o1.get('opinion_id')}/apply-candidate", account=OFFICER)
    check("候选1应用到 ec08（顾问无直接写权）",
          st == 200 and ap1.get("opinion", {}).get("status") == "applied",
          f"status={st} {ap1.get('error', {})}")
    st, t3 = call("POST", f"/api/ext-review/opinions/{late.get('opinion_id')}/triage", account=OFFICER,
                  body={"decision": "reject", "note": "迟回意见与意见1重复，并入既有采纳"})
    check("迟回意见可标记不采纳",
          st == 200 and t3.get("opinion", {}).get("status") == "rejected", f"status={st}")

    print("\n== 法务撤销主授权与撤权闸门 ==")
    st, rv = call("POST", f"/api/ext-review/authorizations/{auth1_id}/revoke", account=LEGAL,
                  body={"reason": "HTTP 验证撤权"})
    check("撤销 AUTH-EXT-2026-0001", st == 200 and rv.get("status") == "revoked", f"status={st}")
    st, r = call("POST", "/api/ext-review/docs/ER-2026-0001/opinions", account=SHEN, body={
        "external_no": 1, "quote": q1, "content": "撤权后提交"})
    check("撤权后新意见 409 EXT_DOC_REVOKED",
          st == 409 and r.get("error", {}).get("code") == "EXT_DOC_REVOKED", f"status={st}")
    st, raw = call("GET", "/api/ext-review/docs/ER-2026-0001/download?fmt=json", account=SHEN, binary=True)
    check("撤权后新下载 409", st == 409, f"status={st}")
    st, cd1 = call("GET", "/api/ext-review/docs/ER-2026-0001", account=SHEN)
    cd1_blob = json.dumps(cd1, ensure_ascii=False)
    check("撤权后顾问仍可见披露说明但无产物正文",
          st == 200 and cd1.get("status") == "revoked" and cd1.get("artifact") is None
          and len(cd1.get("manifest", {}).get("clauses", [])) == 4, f"status={st}")
    scan_clean("撤权后披露详情响应无秘密", cd1_blob)
    st, cd2 = call("GET", "/api/ext-review/docs/ER-2026-0002", account=SHEN)
    check("新范围 ER-0002 不受旧权撤销影响",
          st == 200 and cd2.get("status") == "issued" and cd2.get("artifact") is not None, f"status={st}")

    print("\n== 前端托管检查 ==")
    st, html = call("GET", "/", binary=True)
    if st == 200 and b'<div id="root"' in html:
        check("FastAPI 托管前端 dist", True, f"bytes={len(html)}")
    else:
        print(f"  [INFO] 前端 dist 未构建（status={st}）；先 npm run build 后此检查转为 PASS")

    print(f"\n== 结果：{passes} 通过，{len(failures)} 失败 ==")
    if failures:
        for f in failures:
            print("  -", f)
        return 1
    print("HTTP_EXT_REVIEW_ALL_PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""受限合同外审服务层：授权申请 -> 逐条授权与摘要 -> 别名裁剪出具 ->
顾问导入/回件 -> 按本次映射还原核验 -> 内部漂移对照与取舍 -> 候选改稿应用 ->
撤权/变范围。所有写操作落 SQLite 事实表，私有映射只对内部角色返回。
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import extreview as E
from . import protocol as P
from .db import (
    ROLE_LEGAL,
    ROLE_OFFICER,
    connect,
    fetch_account,
    new_id,
    now_iso,
)
from .services import ApiError, get_account, load_working_doc, require_roles

CID = E.EXT_CONTRACT_ID


# --------------------------------------------------------------------------- #
# 通用工具
# --------------------------------------------------------------------------- #
def _j(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _lj(s: str | None, default: Any = None) -> Any:
    try:
        return json.loads(s or "")
    except (json.JSONDecodeError, TypeError):
        return default if default is not None else {}


def _event(conn, *, cid: str, kind: str, actor: dict[str, Any] | None = None,
           detail: dict[str, Any] | None = None, doc_no: str = "") -> dict[str, Any]:
    eid = new_id("extev")
    ts = now_iso()
    conn.execute(
        "INSERT INTO ext_events(id,contract_id,doc_no,kind,actor_id,actor_role,detail_json,created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (eid, cid, doc_no, kind, (actor or {}).get("id"), (actor or {}).get("role"),
         _j(detail or {}), ts),
    )
    return {"id": eid, "kind": kind, "created_at": ts, "detail": detail or {}}


def _ext_error(exc: E.ExtReviewError) -> ApiError:
    return ApiError(exc.status, exc.code, exc.message, exc.details)


def _validity_window(valid_days: int = 14) -> tuple[str, str]:
    start = datetime.now().astimezone()
    end = start + timedelta(days=max(1, int(valid_days)))
    return start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds")


def _within_validity(auth: dict[str, Any]) -> bool:
    try:
        now = datetime.now().astimezone()
        end = datetime.fromisoformat(auth["valid_to"])
        if end.tzinfo is None:
            end = end.replace(tzinfo=now.tzinfo)
        return now <= end
    except Exception:  # noqa: BLE001
        return True


# --------------------------------------------------------------------------- #
# 种子：10 条样例合同 + 风险面 + 法务样例授权 AUTH-EXT-2026-0001 + 摘要 + ER-0001
# --------------------------------------------------------------------------- #
def ensure_ext_seed() -> dict[str, Any]:
    conn = connect()
    try:
        existing = conn.execute("SELECT id FROM contracts WHERE id=?", (CID,)).fetchone()
        if existing is not None:
            return {"seeded": False, "contract_id": CID}
        legal = get_account("acc_legal")
        ts = now_iso()
        vfrom, vto = _validity_window(14)
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "INSERT INTO contracts(id,code,title,party_a,party_b,status,owner_id,base_snapshot_id,"
                "work_revision,demo_tag,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (CID, E.EXT_CONTRACT_CODE, E.EXT_CONTRACT_TITLE, E.EXT_PARTY_A, E.EXT_PARTY_B,
                 "drafting", "acc_officer", None, 1, "ext_counsel", ts, ts),
            )
            from .services import _persist_doc_as_working
            _persist_doc_as_working(conn, CID, E.ext_sample_doc())
            conn.execute(
                "INSERT INTO legal_notes(id,contract_id,clause_id,author_id,risk_level,category,content,"
                "suggestion,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                ("note_ext_legal_floor", CID, E.CLAUSE_IDS[5], "acc_legal", "high",
                 "外审授权与底价定义隔离",
                 "【内部私域·禁止外发】受控底价数值 860 万元与第5条定义属于内部秘密；本次受限外审仅授权"
                 "原第2、4、8、10条，原8引用原5只能使用法务批准摘要 SUM-FLOOR-01 闭合。"
                 f" {E.CANARY['legal_note']}",
                 "出具文书前必须跑引用闭合与全产物秘密扫描；顾问回件按本次别名映射还原，不得按位置套改。",
                 "open", ts, ts),
            )
            conn.execute(
                "INSERT INTO inbox_state(contract_id,recipient_side,current_snapshot_id,baseline_hash,"
                "cleared,updated_at) VALUES (?,?,?,?,?,?)",
                (CID, "B", None, None, 0, ts),
            )
            conn.execute(
                "INSERT INTO ext_source_bundles(contract_id,bundle_json,updated_at) VALUES (?,?,?)",
                (CID, _j(E.source_risk_bundle()), ts),
            )
            conn.execute(
                "INSERT INTO ext_summaries(id,contract_id,code,source_clause_id,title,approved_text,"
                "version,status,approved_by,approved_at,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                ("sum_ext_floor_01", CID, E.SUMMARY_ALIAS, E.CLAUSE_IDS[E.SUMMARY_SOURCE_NO],
                 E.GOOD_FLOOR_SUMMARY["title"], E.GOOD_FLOOR_SUMMARY["approved_text"], 1,
                 "approved", "acc_legal", ts, ts),
            )
            auth_id = "auth_ext_primary_001"
            conn.execute(
                "INSERT INTO ext_authorizations(id,auth_no,contract_id,consultant_id,purpose,"
                "comment_scopes_json,valid_from,valid_to,protocol,status,scope_tag,created_by,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (auth_id, "AUTH-EXT-2026-0001", CID, "acc_counsel_shen",
                 "付款与验收专项法律外审（样例主范围：原第2/4/8/10条）",
                 _j(["payment_nodes", "acceptance_procedure", "settlement_linkage", "misc_provisions"]),
                 vfrom, vto, E.MODE_ALIAS, "approved", "primary", "acc_legal", ts),
            )
            granted = set(E.GRANTED_ORIGINAL_NOS)
            for no in range(1, 11):
                clause_no_id = E.CLAUSE_IDS[no]
                decision = "approved" if no in granted else "denied"
                # 原8（ec08）引用原5定义，其授权行挂载法务批准的摘要 SUM-FLOOR-01
                summary_id = "sum_ext_floor_01" if clause_no_id == E.CLAUSE_IDS[8] else None
                note = ("法务逐条批准可读" if decision == "approved"
                        else "未授权：不进入外审文书（别名模式不披露其位置与标题）")
                conn.execute(
                    "INSERT INTO ext_auth_clauses(id,authorization_id,contract_id,clause_id,original_no,"
                    "decision,summary_id,note) VALUES (?,?,?,?,?,?,?,?)",
                    (f"ag_ext_{no:02d}", auth_id, CID, clause_no_id, no, decision, summary_id, note),
                )
            _issue_for_auth(conn, actor=legal, authorization_id=auth_id,
                            doc_no="ER-2026-0001", doc_seq=1)
            _event(conn, cid=CID, kind="ext_seed_ready", actor=legal,
                   detail={"auth_no": "AUTH-EXT-2026-0001", "doc_no": "ER-2026-0001",
                           "granted_original_nos": E.GRANTED_ORIGINAL_NOS})
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return {"seeded": True, "contract_id": CID, "auth_no": "AUTH-EXT-2026-0001",
                "doc_no": "ER-2026-0001"}
    finally:
        conn.close()


def reset_ext_demo() -> dict[str, Any]:
    conn = connect()
    try:
        for table in ("ext_opinions", "ext_events", "ext_review_docs", "ext_auth_clauses",
                       "ext_authorizations", "ext_summaries", "ext_source_bundles"):
            conn.execute(f"DELETE FROM {table} WHERE contract_id=?", (CID,))
        for table, col in (("clauses", "contract_id"), ("variables", "contract_id"),
                           ("legal_notes", "contract_id"), ("facts", "contract_id"),
                           ("inbox_state", "contract_id"), ("snapshots", "contract_id"),
                           ("packages", "contract_id"), ("review_rounds", "contract_id"),
                           ("acceptances", "contract_id"), ("rejections", "contract_id"),
                           ("final_contracts", "contract_id")):
            conn.execute(f"DELETE FROM {table} WHERE {col}=?", (CID,))
        conn.execute("DELETE FROM contracts WHERE id=?", (CID,))
        conn.commit()
    finally:
        conn.close()
    if E.EXT_FILES_DIR.exists():
        shutil.rmtree(E.EXT_FILES_DIR)
    seed = ensure_ext_seed()
    return {"reset": True, **seed}


# --------------------------------------------------------------------------- #
# 读取 / 塑形
# --------------------------------------------------------------------------- #
def _auth_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["comment_scopes"] = _lj(d.pop("comment_scopes_json", "[]"), [])
    return d


def _doc_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["mapping"] = _lj(d.pop("mapping_json", "{}"), {})
    d["artifact"] = _lj(d.pop("artifact_json", "{}"), {})
    d["disclosure"] = _lj(d.pop("disclosure_json", "{}"), {})
    d["source_pins"] = _lj(d.pop("source_pins_json", "{}"), {})
    return d


def _opinion_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["return_file"] = _lj(d.pop("return_file_json", "{}"), {})
    d["restoration"] = _lj(d.pop("restoration_json", "{}"), {})
    d["drift_snapshot"] = _lj(d.pop("drift_json", "{}"), {})
    d["candidate"] = _lj(d.pop("candidate_json", "{}"), {})
    return d


def list_consultants(actor: dict[str, Any]) -> list[dict[str, Any]]:
    require_roles(actor, ROLE_LEGAL, ROLE_OFFICER)
    conn = connect()
    try:
        rows = conn.execute("SELECT id,username,display_name,org,role FROM accounts WHERE role=? ORDER BY username",
                            (E.ROLE_COUNSEL,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _contract_brief(conn) -> dict[str, Any]:
    row = conn.execute("SELECT id,code,title,party_a,party_b,status,work_revision,demo_tag FROM contracts WHERE id=?",
                       (CID,)).fetchone()
    return dict(row) if row else {}


def overview(actor: dict[str, Any]) -> dict[str, Any]:
    conn = connect()
    try:
        if actor.get("role") == E.ROLE_COUNSEL:
            docs = []
            for r in conn.execute(
                    "SELECT d.* FROM ext_review_docs d JOIN ext_authorizations a ON a.id=d.authorization_id "
                    "WHERE a.consultant_id=? ORDER BY d.rowid", (actor["id"],)).fetchall():
                d = _doc_dict(r)
                auth = _auth_dict(conn.execute("SELECT * FROM ext_authorizations WHERE id=?",
                                               (d["authorization_id"],)).fetchone())
                docs.append(_counsel_doc_brief(d, auth))
            ops = [_opinion_dict(r) for r in conn.execute(
                "SELECT * FROM ext_opinions WHERE consultant_id=? ORDER BY created_at, seq",
                (actor["id"],)).fetchall()]
            return {"view": "counsel", "account": {"id": actor["id"], "display_name": actor["display_name"],
                                                   "org": actor.get("org", "")},
                    "protocol": E.EXT_SPEC, "docs": docs,
                    "opinions": [_counsel_opinion(o) for o in ops]}

        require_roles(actor, ROLE_LEGAL, ROLE_OFFICER, "approver")
        contract = _contract_brief(conn)
        clauses = [dict(r) for r in conn.execute(
            "SELECT id,position,title,text FROM clauses WHERE contract_id=? ORDER BY position,rowid", (CID,))]
        variables = [dict(r) for r in conn.execute(
            "SELECT key,label,kind,value,unit,source_clause_id FROM variables WHERE contract_id=? ORDER BY rowid",
            (CID,))]
        bundle_row = conn.execute("SELECT bundle_json FROM ext_source_bundles WHERE contract_id=?",
                                  (CID,)).fetchone()
        risk_bundle = _lj(bundle_row["bundle_json"]) if bundle_row else None
        consultants = [dict(r) for r in conn.execute(
            "SELECT id,username,display_name,org FROM accounts WHERE role=? ORDER BY username",
            (E.ROLE_COUNSEL,)).fetchall()]
        summaries = [dict(r) for r in conn.execute(
            "SELECT * FROM ext_summaries WHERE contract_id=? ORDER BY created_at", (CID,))]
        auths = []
        for r in conn.execute("SELECT * FROM ext_authorizations WHERE contract_id=? ORDER BY created_at", (CID,)):
            a = _auth_dict(r)
            a["grants"] = [dict(g) for g in conn.execute(
                "SELECT * FROM ext_auth_clauses WHERE authorization_id=? ORDER BY original_no", (a["id"],))]
            crow = conn.execute("SELECT display_name FROM accounts WHERE id=?", (a["consultant_id"],)).fetchone()
            a["consultant_name"] = crow["display_name"] if crow else a["consultant_id"]
            auths.append(a)
        docs = []
        for r in conn.execute("SELECT * FROM ext_review_docs WHERE contract_id=? ORDER BY rowid", (CID,)):
            d = _doc_dict(r)
            d["opinion_count"] = conn.execute(
                "SELECT COUNT(*) n FROM ext_opinions WHERE doc_id=?", (d["id"],)).fetchone()["n"]
            docs.append(d)
        opinions = [_opinion_dict(r) for r in conn.execute(
            "SELECT * FROM ext_opinions WHERE contract_id=? ORDER BY created_at, seq", (CID,))]
        for o in opinions:
            o["drift_live"] = _live_drift(conn, o)
        events = [dict(r) for r in conn.execute(
            "SELECT id,kind,doc_no,actor_id,actor_role,detail_json,created_at FROM ext_events "
            "WHERE contract_id=? ORDER BY rowid DESC LIMIT 200", (CID,))]
        for e in events:
            e["detail"] = _lj(e.pop("detail_json", "{}"), {})
        return {"view": "internal", "protocol": E.EXT_SPEC, "contract": contract,
                "clauses": clauses, "variables": variables, "risk_bundle": risk_bundle,
                "consultants": consultants, "summaries": summaries, "authorizations": auths,
                "docs": docs, "opinions": opinions, "events": events}
    finally:
        conn.close()


def _counsel_doc_brief(d: dict[str, Any], auth: dict[str, Any]) -> dict[str, Any]:
    disc = d.get("disclosure", {})
    manifest = disc.get("counsel_manifest", {})
    return {
        "doc_no": d["doc_no"], "id": d["id"], "contract_id": d["contract_id"],
        "status": d["status"], "issued_at": d["issued_at"],
        "revoked_at": d.get("revoked_at"), "revoke_reason": d.get("revoke_reason", ""),
        "authorization_id": d["authorization_id"],
        "auth_no": auth.get("auth_no"), "purpose": auth.get("purpose"),
        "comment_scopes": auth.get("comment_scopes", []),
        "comment_scope_labels": [E.COMMENT_SCOPES.get(k, k) for k in auth.get("comment_scopes", [])],
        "valid_from": auth.get("valid_from"), "valid_to": auth.get("valid_to"),
        "within_validity": _within_validity(auth),
        "clause_count": len(d["artifact"].get("clauses", [])),
        "summary_count": len(d["artifact"].get("definition_summaries", [])),
        "anchors": d["artifact"].get("anchors", []),
        "manifest": manifest,
        "privacy_clean": disc.get("privacy_scan", {}).get("clean"),
        "disclosure_notice": disc.get("notice", ""),
        "download_count": d.get("download_count", 0),
    }


def _counsel_opinion(o: dict[str, Any]) -> dict[str, Any]:
    return {"id": o["id"], "doc_no": o["doc_no"], "seq": o["seq"], "anchor_kind": o["anchor_kind"],
            "external_no": o["external_no"], "alias_code": o["alias_code"],
            "quote": o["quote"], "content": o["content"], "suggested_text": o["suggested_text"],
            "status": o["status"], "created_at": o["created_at"],
            "return_file": o.get("return_file", {})}


def _internal_opinion(conn, o: dict[str, Any]) -> dict[str, Any]:
    o["drift_live"] = _live_drift(conn, o)
    return o


def _mapping_for_doc(conn, doc_no: str) -> dict[str, Any]:
    row = conn.execute("SELECT mapping_json FROM ext_review_docs WHERE doc_no=?", (doc_no,)).fetchone()
    return _lj(row["mapping_json"], {}) if row else {}


def _drift_for_opinion(conn, o: dict[str, Any]) -> dict[str, Any]:
    """回件对照：出具时可见片段（映射内 issued_text）vs 当前原合同按同一映射
    重投影的文本；差异即「外审期间原文改动」，回件本身保持原意见不变。"""
    rest = o.get("restoration", {})
    if rest.get("anchor_kind") != "clause" or not rest.get("original_clause_id"):
        return {"changed": False, "segments": []}
    mapping = _mapping_for_doc(conn, o["doc_no"])
    cid_clause = rest["original_clause_id"]
    issued_text = next((c.get("issued_text", "") for c in mapping.get("clauses", [])
                        if c["original_clause_id"] == cid_clause), "")
    try:
        cur_doc = load_working_doc(conn, CID)
    except Exception:  # noqa: BLE001
        return {"changed": False, "segments": [], "error": "doc_unavailable"}
    if next((c for c in cur_doc["clauses"] if c["id"] == cid_clause), None) is None:
        return {"changed": True, "missing": True, "segments": [], "issued_text": issued_text}
    cur_text = E.project_clause_text_like_issuance(cur_doc, cid_clause, mapping)
    return {"changed": cur_text != issued_text,
            "segments": P.diff_text_segments(issued_text, cur_text) if cur_text != issued_text else [],
            "issued_text": issued_text, "current_text": cur_text}


def _live_drift(conn, o: dict[str, Any]) -> dict[str, Any]:
    return _drift_for_opinion(conn, o)


def _drift_snapshot(conn, restoration: dict[str, Any], mapping: dict[str, Any]) -> dict[str, Any]:
    if restoration.get("anchor_kind") != "clause":
        return {"changed": False, "segments": []}
    try:
        cur_doc = load_working_doc(conn, CID)
    except Exception:  # noqa: BLE001
        return {"changed": False, "segments": []}
    cid_clause = restoration["original_clause_id"]
    issued_text = next((c.get("issued_text", "") for c in mapping.get("clauses", [])
                        if c["original_clause_id"] == cid_clause), "")
    cur_text = E.project_clause_text_like_issuance(cur_doc, cid_clause, mapping)
    return {"changed": cur_text != issued_text,
            "segments": P.diff_text_segments(issued_text, cur_text) if cur_text != issued_text else []}


# --------------------------------------------------------------------------- #
# 法务：摘要 / 授权 / 引用检查 / 撤权
# --------------------------------------------------------------------------- #
def create_summary(actor: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, ROLE_LEGAL)
    code = (body.get("code") or "").strip()
    source_clause_id = (body.get("source_clause_id") or "").strip()
    approved_text = (body.get("approved_text") or "").strip()
    title = (body.get("title") or code).strip()
    if not code or not re_match_alias(code):
        raise ApiError(422, "VALIDATION", "摘要别名 code 不能为空且只能含字母数字与 _-.")
    if not source_clause_id or not approved_text:
        raise ApiError(422, "VALIDATION", "必须指定被摘要的原条款与法务批准的摘要全文")
    conn = connect()
    try:
        src = conn.execute("SELECT id,title FROM clauses WHERE contract_id=? AND id=?",
                           (CID, source_clause_id)).fetchone()
        if src is None:
            raise ApiError(404, "CLAUSE_NOT_FOUND", f"被摘要条款不存在：{source_clause_id}")
        ver_row = conn.execute("SELECT COALESCE(MAX(version),0)+1 v FROM ext_summaries WHERE contract_id=? AND code=?",
                               (CID, code)).fetchone()
        version = int(ver_row["v"])
        sid = new_id("sum_ext")
        ts = now_iso()
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO ext_summaries(id,contract_id,code,source_clause_id,title,approved_text,version,"
            "status,approved_by,approved_at,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (sid, CID, code, source_clause_id, title, approved_text, version, "approved",
             actor["id"], ts, ts),
        )
        _event(conn, cid=CID, kind="ext_summary_approved", actor=actor,
               detail={"summary_id": sid, "code": code, "version": version,
                       "source_clause_id": source_clause_id}, )
        conn.commit()
        return {"id": sid, "code": code, "version": version, "title": title,
                "source_clause_id": source_clause_id, "approved_text": approved_text,
                "approved_at": ts}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def re_match_alias(code: str) -> bool:
    import re
    return bool(re.fullmatch(r"[A-Za-z0-9_.\-]+", code or ""))


def create_authorization(actor: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, ROLE_LEGAL)
    consultant_id = body.get("consultant_id") or ""
    purpose = (body.get("purpose") or "").strip()
    scopes = body.get("comment_scopes") or []
    grants = body.get("grants") or []
    if not purpose:
        raise ApiError(422, "VALIDATION", "审阅用途不能为空")
    bad_scopes = [s for s in scopes if s not in E.COMMENT_SCOPES]
    if bad_scopes:
        raise ApiError(422, "VALIDATION", f"存在未定义的意见范围：{bad_scopes}")
    if not any(g.get("decision") == "approved" for g in grants):
        raise ApiError(422, "VALIDATION", "法务必须至少批准一个可读条款")
    conn = connect()
    try:
        consultant = fetch_account(conn, consultant_id)
        if consultant is None or consultant.get("role") != E.ROLE_COUNSEL:
            raise ApiError(422, "CONSULTANT_NOT_FOUND", "接收顾问必须是已登记的本地模拟外部顾问账号")
        if body.get("valid_from") and body.get("valid_to"):
            vfrom, vto = body["valid_from"], body["valid_to"]
        else:
            vfrom, vto = _validity_window(int(body.get("valid_days") or 14))
        seq_row = conn.execute("SELECT COUNT(*) n FROM ext_authorizations WHERE contract_id=?", (CID,)).fetchone()
        seq = int(seq_row["n"]) + 1
        auth_no = f"AUTH-EXT-2026-{seq:04d}"
        aid = new_id("auth_ext")
        ts = now_iso()
        scope_tag = body.get("scope_tag") or ("primary" if seq == 1 else "expanded")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO ext_authorizations(id,auth_no,contract_id,consultant_id,purpose,"
            "comment_scopes_json,valid_from,valid_to,protocol,status,scope_tag,created_by,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, auth_no, CID, consultant_id, purpose, _j(scopes), vfrom, vto, E.MODE_ALIAS,
             "approved", scope_tag, actor["id"], ts),
        )
        for g in grants:
            clid = g.get("clause_id")
            if not clid:
                continue
            crow = conn.execute("SELECT position FROM clauses WHERE contract_id=? AND id=?", (CID, clid)).fetchone()
            if crow is None:
                raise ApiError(422, "CLAUSE_NOT_FOUND", f"授权条款不存在：{clid}")
            conn.execute(
                "INSERT INTO ext_auth_clauses(id,authorization_id,contract_id,clause_id,original_no,"
                "decision,summary_id,note) VALUES (?,?,?,?,?,?,?,?)",
                (new_id("ag_ext"), aid, CID, clid, int(crow["position"]) + 1,
                 g.get("decision", "denied"), g.get("summary_id") or None, (g.get("note") or "")),
            )
        _event(conn, cid=CID, kind="ext_authorization_created", actor=actor,
               detail={"auth_no": auth_no, "consultant_id": consultant_id, "scopes": scopes,
                       "approved": [g.get("clause_id") for g in grants if g.get("decision") == "approved"]},
               doc_no="")
        conn.commit()
        return authorization_detail(aid)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def authorization_detail(aid: str) -> dict[str, Any]:
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM ext_authorizations WHERE id=?", (aid,)).fetchone()
        if row is None:
            raise ApiError(404, "AUTH_NOT_FOUND", f"外审授权不存在：{aid}")
        a = _auth_dict(row)
        a["grants"] = [dict(g) for g in conn.execute(
            "SELECT * FROM ext_auth_clauses WHERE authorization_id=? ORDER BY original_no", (aid,))]
        crow = conn.execute("SELECT display_name,org FROM accounts WHERE id=?", (a["consultant_id"],)).fetchone()
        a["consultant_name"] = crow["display_name"] if crow else a["consultant_id"]
        a["docs"] = [{"doc_no": r["doc_no"], "id": r["id"], "status": r["status"], "issued_at": r["issued_at"]}
                     for r in conn.execute("SELECT id,doc_no,status,issued_at FROM ext_review_docs WHERE authorization_id=?",
                                           (aid,))]
        return a
    finally:
        conn.close()


def _load_plan_for_auth(conn, auth: dict[str, Any], *, doc_no: str, issued_at: str,
                        issuer: dict[str, Any]) -> dict[str, Any]:
    grants_rows = conn.execute("SELECT clause_id,decision,summary_id FROM ext_auth_clauses WHERE authorization_id=?",
                               (auth["id"],)).fetchall()
    grants = [{"clause_id": r["clause_id"], "decision": r["decision"], "summary_id": r["summary_id"]}
              for r in grants_rows]
    sum_ids = {r["summary_id"] for r in grants_rows if r["summary_id"]}
    summaries = []
    for sid in sum_ids:
        s = conn.execute("SELECT * FROM ext_summaries WHERE id=?", (sid,)).fetchone()
        if s:
            summaries.append({"id": s["id"], "code": s["code"], "title": s["title"],
                              "source_clause_id": s["source_clause_id"], "approved_text": s["approved_text"],
                              "status": s["status"], "approved_by": s["approved_by"],
                              "approved_at": s["approved_at"]})
    doc = load_working_doc(conn, CID)
    consultant = fetch_account(conn, auth["consultant_id"]) or {"id": auth["consultant_id"],
                                                                "display_name": auth["consultant_id"], "org": ""}
    return E.plan_alias_document(
        doc, doc_no=doc_no, authorization_id=auth["id"], issued_at=issued_at,
        issuer_name=issuer.get("display_name", "法务"), issuer_org="华晟建设发展有限公司法务部",
        recipient={"account_id": consultant["id"], "display_name": consultant["display_name"],
                   "org": consultant.get("org", "")},
        purpose=auth["purpose"], comment_scopes=auth["comment_scopes"],
        valid_from=auth["valid_from"], valid_to=auth["valid_to"],
        grants=grants, summaries=summaries)


def check_authorization(actor: dict[str, Any], aid: str) -> dict[str, Any]:
    require_roles(actor, ROLE_LEGAL, ROLE_OFFICER, "approver")
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM ext_authorizations WHERE id=?", (aid,)).fetchone()
        if row is None:
            raise ApiError(404, "AUTH_NOT_FOUND", f"外审授权不存在：{aid}")
        auth = _auth_dict(row)
        plan = _load_plan_for_auth(conn, auth, doc_no="PREVIEW", issued_at=now_iso(), issuer=actor)
        return {"ok": plan["ok"], "can_issue": bool(plan["ready"]),
                "ready": [{"clause_id": r["clause_id"], "original_no": r["original_no"],
                           "title": r["title"], "external_no": r["external_no"]} for r in plan["ready"]],
                "pending": plan["pending"], "problems": plan["problems"], "closure": plan["closure"],
                "stats": plan["stats"], "artifact_preview": plan["artifact"]}
    finally:
        conn.close()


def revoke_authorization(actor: dict[str, Any], aid: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    require_roles(actor, ROLE_LEGAL)
    reason = (body or {}).get("reason") or "法务撤销本次受限外审授权"
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM ext_authorizations WHERE id=?", (aid,)).fetchone()
        if row is None:
            raise ApiError(404, "AUTH_NOT_FOUND", f"外审授权不存在：{aid}")
        auth = _auth_dict(row)
        ts = now_iso()
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE ext_authorizations SET status='revoked',revoked_by=?,revoked_at=?,revoke_reason=? WHERE id=?",
                     (actor["id"], ts, reason, aid))
        docs = conn.execute("SELECT id,doc_no FROM ext_review_docs WHERE authorization_id=?", (aid,)).fetchall()
        for d in docs:
            conn.execute("UPDATE ext_review_docs SET status='revoked',revoked_by=?,revoked_at=?,revoke_reason=? WHERE id=?",
                         (actor["id"], ts, reason, d["id"]))
            _event(conn, cid=CID, kind="ext_doc_revoked", actor=actor, doc_no=d["doc_no"],
                   detail={"reason": reason, "authorization_id": aid})
        _event(conn, cid=CID, kind="ext_authorization_revoked", actor=actor,
               detail={"auth_no": auth["auth_no"], "reason": reason,
                       "revoked_doc_nos": [d["doc_no"] for d in docs]})
        conn.commit()
        return authorization_detail(aid)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 出具外审文书（真实裁剪 + 回读 + 字节扫描 + 落盘）
# --------------------------------------------------------------------------- #
def _counsel_manifest(artifact: dict[str, Any]) -> dict[str, Any]:
    return {
        "doc_no": artifact["doc_no"], "protocol": artifact["protocol"], "mode": artifact["mode"],
        "clauses": [{"external_no": c["external_no"], "external_id": c["external_id"],
                     "title": c["title"], "chars": c["chars"]} for c in artifact["clauses"]],
        "summaries": [{"alias": s["alias"], "title": s["title"], "chars": s["chars"]}
                      for s in artifact["definition_summaries"]],
        "disclosure_statement": artifact["disclosure_statement"],
    }


def _issue_for_auth(conn, *, actor: dict[str, Any], authorization_id: str,
                   doc_no: str | None = None, doc_seq: int | None = None) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM ext_authorizations WHERE id=?", (authorization_id,)).fetchone()
    if row is None:
        raise ApiError(404, "AUTH_NOT_FOUND", f"外审授权不存在：{authorization_id}")
    auth = _auth_dict(row)
    if auth["status"] == "revoked":
        raise ApiError(409, "EXT_AUTH_REVOKED", "该授权已被法务撤销，不能据此出具新外审文书")
    ts = now_iso()
    plan = _load_plan_for_auth(conn, auth, doc_no=doc_no or "PREVIEW", issued_at=ts, issuer=actor)
    if not plan["ready"]:
        raise ApiError(422, "EXT_NO_READY_CLAUSE",
                       "引用检查未通过：没有任何条款可在摘要闭合后出具，相关条款须列待补授权",
                       details={"problems": plan["problems"], "pending": plan["pending"]})
    if doc_no is None:
        seq_row = conn.execute("SELECT COUNT(*) n FROM ext_review_docs WHERE contract_id=?", (CID,)).fetchone()
        doc_seq = int(seq_row["n"]) + 1
        doc_no = f"ER-2026-{doc_seq:04d}"
    else:
        doc_seq = doc_seq or int(doc_no.split("-")[-1])
    # 用最终文书号重算哈希（plan 内 artifact 的 doc_no 可能是 PREVIEW）
    if plan["artifact"]["doc_no"] != doc_no:
        plan["artifact"]["doc_no"] = doc_no
        plan["artifact"]["artifact_hash"] = E.artifact_hash(plan["artifact"])
        plan["mapping"]["doc_no"] = doc_no

    artifact = plan["artifact"]
    txt = E.render_review_txt(artifact)
    docx = E.build_review_docx(artifact)
    docx_text = E.extract_docx_text(docx)
    scan = E.scan_export_bundle({
        "artifact_json": E.canonical(artifact), "rendered_txt": txt,
        "docx_raw_bytes": docx, "docx_document_text": docx_text,
    })
    if not scan["clean"]:
        # 隐私闸门：扫描命中即拒绝出具（防御性；投影正确时不会发生）
        raise ApiError(422, "EXT_PRIVACY_SCAN_BLOCKED", "外审产物秘密扫描命中，已阻止出具",
                       details={"hits": scan["total_hits"], "results": scan["results"]})
    readback = E.readback_artifact(artifact)
    if not readback["ok"]:
        raise ApiError(422, "EXT_READBACK_FAILED", "文书回读核验失败，已阻止出具",
                       details={"problems": readback["problems"]})

    E.EXT_FILES_DIR.mkdir(parents=True, exist_ok=True)
    docx_path = E.EXT_FILES_DIR / f"{doc_no}.docx"
    txt_path = E.EXT_FILES_DIR / f"{doc_no}.txt"
    docx_path.write_bytes(docx)
    txt_path.write_text(txt, encoding="utf-8")

    pins = {}
    for m in plan["mapping"]["clauses"]:
        crow = conn.execute("SELECT text FROM clauses WHERE contract_id=? AND id=?",
                            (CID, m["original_clause_id"])).fetchone()
        pins[m["original_clause_id"]] = {"original_no": m["original_no"],
                                         "raw_text": crow["text"] if crow else "",
                                         "issued_rendered_text": m["issued_text"]}
    disclosure = {
        "stats": plan["stats"], "privacy_scan": scan, "readback": readback,
        "pending": plan["pending"], "closure_ok": plan["closure"]["ok"],
        "counsel_manifest": _counsel_manifest(artifact),
        "notice": "本件仅含法务授权的可见片段与批准摘要；撤销前已合法下载/导入的副本按本披露清单保留，"
                  "平台不删除已发出副本，也不承诺收回顾问本地文件。",
    }
    did = new_id("ext_doc")
    conn.execute(
        "INSERT INTO ext_review_docs(id,doc_no,contract_id,authorization_id,protocol,status,doc_seq,"
        "mapping_json,artifact_json,rendered_text,docx_path,artifact_hash,disclosure_json,source_pins_json,"
        "issued_by,issued_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (did, doc_no, CID, authorization_id, E.EXT_SPEC, "issued", doc_seq,
         _j(plan["mapping"]), _j(artifact), txt, str(docx_path), artifact["artifact_hash"],
         _j(disclosure), _j(pins), actor["id"], ts),
    )
    _event(conn, cid=CID, kind="ext_doc_issued", actor=actor, doc_no=doc_no,
           detail={"doc_id": did, "authorization_id": authorization_id,
                   "clauses": plan["stats"]["exported_clause_count"],
                   "summaries": plan["stats"]["exported_summary_count"],
                   "visible_text_chars": plan["stats"]["visible_text_chars"],
                   "privacy_clean": True, "readback_ok": True})
    return _doc_dict(conn.execute("SELECT * FROM ext_review_docs WHERE id=?", (did,)).fetchone())


def issue_doc(actor: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, ROLE_LEGAL, ROLE_OFFICER)
    aid = body.get("authorization_id")
    if not aid:
        raise ApiError(422, "VALIDATION", "缺少 authorization_id")
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            d = _issue_for_auth(conn, actor=actor, authorization_id=aid)
            conn.commit()
            return doc_detail(actor, d["doc_no"], _conn=conn)
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


def _get_doc_row(conn, doc_no: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM ext_review_docs WHERE doc_no=?", (doc_no,)).fetchone()
    if row is None:
        raise ApiError(404, "EXT_DOC_NOT_FOUND", f"外审文书不存在：{doc_no}")
    return dict(row)


def _authorize_doc_access(actor: dict[str, Any], drow: dict[str, Any], conn) -> dict[str, Any]:
    auth = _auth_dict(conn.execute("SELECT * FROM ext_authorizations WHERE id=?",
                                   (drow["authorization_id"],)).fetchone())
    if actor.get("role") == E.ROLE_COUNSEL:
        if auth["consultant_id"] != actor["id"]:
            raise ApiError(403, "EXT_NOT_DESIGNATED", "该外审文书未指定给当前顾问账号，无权访问")
    else:
        require_roles(actor, ROLE_LEGAL, ROLE_OFFICER, "approver")
    return auth


def doc_detail(actor: dict[str, Any], doc_no: str, _conn=None) -> dict[str, Any]:
    own = _conn is None
    conn = _conn or connect()
    try:
        drow = _get_doc_row(conn, doc_no)
        auth = _authorize_doc_access(actor, drow, conn)
        d = _doc_dict(drow)
        if actor.get("role") == E.ROLE_COUNSEL:
            brief = _counsel_doc_brief(d, auth)
            if d["status"] == "revoked":
                brief["artifact"] = None
                brief["revoked_notice"] = ("该文书已被法务撤销：停止新的领取与新意见提交；"
                                           "撤销前已合法下载/导入的副本按披露清单保留，平台不收回副本。")
            else:
                brief["artifact"] = d["artifact"]
                brief["readback"] = E.readback_artifact(d["artifact"])
            brief["opinions"] = [_counsel_opinion(_opinion_dict(r)) for r in conn.execute(
                "SELECT * FROM ext_opinions WHERE doc_id=? AND consultant_id=? ORDER BY seq",
                (d["id"], actor["id"])).fetchall()]
            return brief
        ops = [_internal_opinion(conn, _opinion_dict(r)) for r in conn.execute(
            "SELECT * FROM ext_opinions WHERE doc_id=? ORDER BY seq", (d["id"],)).fetchall()]
        auth_detail = authorization_detail(auth["id"])
        return {"view": "internal", "doc": d, "authorization": auth_detail, "opinions": ops,
                "readback": E.readback_artifact(d["artifact"])}
    finally:
        if own:
            conn.close()


def doc_artifact(actor: dict[str, Any], doc_no: str) -> dict[str, Any]:
    conn = connect()
    try:
        drow = _get_doc_row(conn, doc_no)
        _authorize_doc_access(actor, drow, conn)
        d = _doc_dict(drow)
        if actor.get("role") == E.ROLE_COUNSEL and d["status"] == "revoked":
            raise ApiError(409, "EXT_DOC_REVOKED",
                           "文书已撤销，停止新的领取/下载；撤销前已合法取得的副本仍按披露说明保留。")
        return {"doc_no": doc_no, "artifact": d["artifact"], "readback": E.readback_artifact(d["artifact"])}
    finally:
        conn.close()


def download_doc(actor: dict[str, Any], doc_no: str, fmt: str = "json") -> tuple[str, str, bytes]:
    conn = connect()
    try:
        drow = _get_doc_row(conn, doc_no)
        _authorize_doc_access(actor, drow, conn)
        d = _doc_dict(drow)
        if actor.get("role") == E.ROLE_COUNSEL and d["status"] == "revoked":
            raise ApiError(409, "EXT_DOC_REVOKED",
                           "文书已撤销，停止新的领取/下载；撤销前已合法下载的副本按披露说明保留。")
        fmt = (fmt or "json").lower()
        if fmt == "docx":
            path = Path(d["docx_path"])
            if path.exists():
                data = path.read_bytes()
            else:
                data = E.build_review_docx(d["artifact"])
            filename = f"{doc_no}.docx"
            media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        elif fmt == "txt":
            data = d["rendered_text"].encode("utf-8")
            filename = f"{doc_no}.txt"
            media = "text/plain; charset=utf-8"
        else:
            data = E.canonical(d["artifact"]).encode("utf-8")
            filename = f"{doc_no}.json"
            media = "application/json; charset=utf-8"
        ts = now_iso()
        conn.execute("UPDATE ext_review_docs SET download_count=download_count+1,last_download_at=? WHERE id=?",
                     (ts, d["id"]))
        _event(conn, cid=CID, kind="ext_file_downloaded", actor=actor, doc_no=doc_no,
               detail={"format": fmt, "bytes": len(data)})
        conn.commit()
        return filename, media, data
    finally:
        conn.close()


def import_delivered(actor: dict[str, Any], doc_no: str) -> dict[str, Any]:
    """顾问在本地模拟端「导入平台送达的实际审阅文件」：重新解析存储件并回读。"""
    if actor.get("role") != E.ROLE_COUNSEL:
        raise ApiError(403, "FORBIDDEN_ROLE", "仅外部顾问账号可导入顾问端审阅文件")
    conn = connect()
    try:
        drow = _get_doc_row(conn, doc_no)
        auth = _authorize_doc_access(actor, drow, conn)
        d = _doc_dict(drow)
        if d["status"] == "revoked":
            raise ApiError(409, "EXT_DOC_REVOKED",
                           "文书已撤销，不能再从平台新导入；你撤销前已导入的文件可继续在本地查看。")
        artifact = E.parse_imported_file(drow["artifact_json"])
        rb = E.readback_artifact(artifact)
        _event(conn, cid=CID, kind="ext_file_imported", actor=actor, doc_no=doc_no,
               detail={"source": "platform_delivered", "readback_ok": rb["ok"],
                       "clauses": rb["clause_count"], "summaries": rb["summary_count"]})
        conn.commit()
        return {"doc_no": doc_no, "imported": True, "readback": rb, "artifact": artifact,
                "authorization": {"auth_no": auth["auth_no"], "purpose": auth["purpose"],
                                  "valid_to": auth["valid_to"]}}
    finally:
        conn.close()


def import_uploaded_file(actor: dict[str, Any], raw: bytes) -> dict[str, Any]:
    """顾问通过文件选择器导入本地实际审阅文件（JSON），核验协议/哈希/归属。"""
    if actor.get("role") != E.ROLE_COUNSEL:
        raise ApiError(403, "FORBIDDEN_ROLE", "仅外部顾问账号可导入顾问端审阅文件")
    artifact = E.parse_imported_file(raw)
    doc_no = artifact.get("doc_no")
    conn = connect()
    try:
        drow = conn.execute("SELECT * FROM ext_review_docs WHERE doc_no=?", (doc_no,)).fetchone()
        if drow is None:
            raise ApiError(404, "EXT_DOC_NOT_FOUND", f"导入文件对应的文书号 {doc_no} 不在本平台")
        _authorize_doc_access(actor, dict(drow), conn)
        if artifact.get("artifact_hash") != drow["artifact_hash"]:
            raise ApiError(422, "EXT_FILE_MISMATCH", "导入文件的可见核心哈希与平台出具件不一致，文件可能被改动")
        rb = E.readback_artifact(artifact)
        _event(conn, cid=CID, kind="ext_file_imported_upload", actor=actor, doc_no=doc_no,
               detail={"readback_ok": rb["ok"], "bytes": len(raw)})
        conn.commit()
        return {"doc_no": doc_no, "imported": True, "source": "uploaded_file", "readback": rb,
                "revoked": drow["status"] == "revoked", "artifact": artifact}
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 顾问意见提交 + 按本次映射还原
# --------------------------------------------------------------------------- #
def submit_opinion(actor: dict[str, Any], doc_no: str, body: dict[str, Any]) -> dict[str, Any]:
    if actor.get("role") != E.ROLE_COUNSEL:
        raise ApiError(403, "FORBIDDEN_ROLE", "仅指定外部顾问可提交外审意见")
    content = (body.get("content") or "").strip()
    if not content:
        raise ApiError(422, "VALIDATION", "意见正文不能为空")
    conn = connect()
    try:
        drow = _get_doc_row(conn, doc_no)
        auth = _authorize_doc_access(actor, drow, conn)
        if drow["status"] == "revoked" or auth["status"] == "revoked":
            raise ApiError(409, "EXT_DOC_REVOKED",
                            "该外审文书已被法务撤销：停止新的意见提交；撤销前已提交的意见与已下载文书的"
                            "实际披露说明仍保留可查。")
        if not _within_validity(auth):
            raise ApiError(409, "EXT_VALIDITY_EXPIRED",
                           f"该外审授权有效期至 {auth['valid_to']}，已过期，不能提交新意见")
        d = _doc_dict(drow)
        mapping = d["mapping"]
        try:
            restoration = E.restore_opinion_anchor(
                mapping,
                anchor_kind=body.get("anchor_kind", "clause"),
                external_no=body.get("external_no"),
                alias=body.get("alias_code") or body.get("alias"),
                quote=body.get("quote", ""),
                claimed_original_no=body.get("original_no"),
                claimed_clause_id=body.get("target_clause_id"),
            )
        except E.ExtReviewError as exc:
            _event(conn, cid=CID, kind="ext_anchor_rejected", actor=actor, doc_no=doc_no,
                   detail={"code": exc.code, "message": exc.message, "body_anchor": {
                       "anchor_kind": body.get("anchor_kind"), "external_no": body.get("external_no"),
                       "alias": body.get("alias_code") or body.get("alias"),
                       "original_no": body.get("original_no"), "target_clause_id": body.get("target_clause_id")}})
            conn.commit()
            raise _ext_error(exc)

        seq_row = conn.execute("SELECT COALESCE(MAX(seq),0)+1 s FROM ext_opinions WHERE doc_id=?",
                               (d["id"],)).fetchone()
        seq = int(seq_row["s"])
        ts = now_iso()
        anchor_echo = {"anchor_kind": restoration["anchor_kind"]}
        if restoration["anchor_kind"] == "clause":
            anchor_echo.update({"external_no": restoration["external_no"],
                                "external_id": restoration["external_id"]})
        else:
            anchor_echo.update({"alias": restoration["alias"]})
        annotation = {"seq": seq, "anchor": anchor_echo, "quote": body.get("quote", ""),
                      "opinion": content, "suggested_text": (body.get("suggested_text") or "").strip()}
        return_file = E.build_return_file(doc_no=doc_no, return_seq=seq, consultant=actor,
                                          annotation=annotation, submitted_at=ts)
        # 提交时漂移快照（对照在内部采用时实时重算）
        snapshot = _drift_snapshot(conn, restoration, mapping)
        # 迟回判定用单调文书序号（doc_seq），不依赖秒级时间戳字符串比较
        # （两份文书可能在同一秒内出具，issued_at 精度不足以定序）。
        newer = conn.execute(
            "SELECT COUNT(*) n FROM ext_review_docs WHERE contract_id=? AND doc_seq > ?",
            (CID, d["doc_seq"])).fetchone()["n"]
        late = 1 if newer > 0 else 0
        oid = new_id("ext_op")
        conn.execute(
            "INSERT INTO ext_opinions(id,doc_id,doc_no,contract_id,authorization_id,consultant_id,seq,"
            "anchor_kind,external_no,alias_code,quote,content,suggested_text,return_file_json,"
            "restoration_json,quote_match,drift_json,late_after_scope,status,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (oid, d["id"], doc_no, CID, d["authorization_id"], actor["id"], seq,
             restoration["anchor_kind"], restoration.get("external_no"), restoration.get("alias"),
             body.get("quote", ""), content, (body.get("suggested_text") or "").strip(),
             _j(return_file), _j(restoration), 1 if restoration.get("quote_match", True) else 0,
             _j(snapshot), late, "submitted", ts),
        )
        _event(conn, cid=CID, kind="ext_opinion_submitted", actor=actor, doc_no=doc_no,
               detail={"opinion_id": oid, "seq": seq,
                       "external_anchor": anchor_echo,
                       "restored_original_clause_id": restoration.get("original_clause_id"),
                       "restored_original_no": restoration.get("original_no"),
                       "late_after_scope": bool(late), "quote_match": restoration.get("quote_match", True)})
        conn.commit()
        return {"ok": True, "opinion_id": oid, "seq": seq, "return_no": return_file["return_no"],
                "doc_no": doc_no, "accepted_anchor": anchor_echo,
                "quote_match": restoration.get("quote_match", True),
                "late_after_scope": bool(late),
                "receipt": "意见已按本份文书私有映射还原并登记；顾问无权直接修改正式合同。"}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _drift_snapshot(conn, restoration: dict[str, Any], mapping: dict[str, Any]) -> dict[str, Any]:
    if restoration.get("anchor_kind") != "clause":
        return {"changed": False}
    try:
        cur_doc = load_working_doc(conn, CID)
    except Exception:  # noqa: BLE001
        return {"changed": False}
    cid_clause = restoration["original_clause_id"]
    cur = next((c for c in cur_doc["clauses"] if c["id"] == cid_clause), None)
    m = next((c for c in mapping.get("clauses", [])
              if c["original_clause_id"] == cid_clause), None)
    issued_text = (m or {}).get("issued_text", "")
    if cur is None or not issued_text:
        return {"changed": False}
    cur_text = P.render_text(cur["text"], cur_doc)
    return {"changed": cur_text != issued_text,
            "segments": P.diff_text_segments(issued_text, cur_text)}


def list_opinions(actor: dict[str, Any], doc_no: str | None = None) -> dict[str, Any]:
    conn = connect()
    try:
        if actor.get("role") == E.ROLE_COUNSEL:
            rows = conn.execute("SELECT * FROM ext_opinions WHERE consultant_id=? ORDER BY created_at,seq",
                               (actor["id"],)).fetchall()
            return {"opinions": [_counsel_opinion(_opinion_dict(r)) for r in rows]}
        require_roles(actor, ROLE_LEGAL, ROLE_OFFICER, "approver")
        if doc_no:
            rows = conn.execute("SELECT * FROM ext_opinions WHERE doc_no=? ORDER BY seq", (doc_no,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM ext_opinions WHERE contract_id=? ORDER BY created_at,seq",
                                (CID,)).fetchall()
        return {"opinions": [_internal_opinion(conn, _opinion_dict(r)) for r in rows]}
    finally:
        conn.close()


def get_opinion(actor: dict[str, Any], oid: str) -> dict[str, Any]:
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM ext_opinions WHERE id=?", (oid,)).fetchone()
        if row is None:
            raise ApiError(404, "OPINION_NOT_FOUND", f"顾问意见不存在：{oid}")
        o = _opinion_dict(row)
        if actor.get("role") == E.ROLE_COUNSEL:
            if o["consultant_id"] != actor["id"]:
                raise ApiError(403, "EXT_NOT_DESIGNATED", "无权查看其他顾问的意见回件")
            return {"view": "counsel", "opinion": _counsel_opinion(o)}
        require_roles(actor, ROLE_LEGAL, ROLE_OFFICER, "approver")
        return {"view": "internal", "opinion": _internal_opinion(conn, o)}
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 内部取舍 + 候选改稿应用（顾问永不直接覆盖正式合同）
# --------------------------------------------------------------------------- #
def triage_opinion(actor: dict[str, Any], oid: str, body: dict[str, Any]) -> dict[str, Any]:
    require_roles(actor, ROLE_OFFICER)
    decision = body.get("decision") or ""
    if decision not in ("adopt", "modify", "reject"):
        raise ApiError(422, "VALIDATION", "取舍决定必须是 adopt / modify / reject")
    note = (body.get("note") or "").strip()
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM ext_opinions WHERE id=?", (oid,)).fetchone()
        if row is None:
            raise ApiError(404, "OPINION_NOT_FOUND", f"顾问意见不存在：{oid}")
        o = _opinion_dict(row)
        rest = o["restoration"]
        ts = now_iso()
        candidate: dict[str, Any] = {}
        if decision in ("adopt", "modify"):
            if rest.get("anchor_kind") != "clause":
                raise ApiError(422, "EXT_SUMMARY_ANCHOR_NO_CANDIDATE",
                               "该意见锚定的是批准摘要别名（指向未授权定义条款）；"
                               "不能据此直接改原定义条款，须由法务更新摘要/补充授权后另出文书。")
            proposed = (body.get("proposed_text") or o.get("suggested_text") or "").strip()
            if not proposed:
                raise ApiError(422, "VALIDATION",
                              "采纳/修改采纳必须给出内部经办确认后的候选条款文本（在原条款标记命名空间内）")
            candidate = {"clause_id": rest["original_clause_id"], "original_no": rest.get("original_no"),
                         "opinion_id": oid, "doc_no": o["doc_no"], "seq": o["seq"],
                         "proposed_text": proposed, "handler_note": note, "created_at": ts}
            status = "triaged"
        else:
            status = "rejected"
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "UPDATE ext_opinions SET status=?,triage_decision=?,triage_by=?,triage_at=?,triage_note=?,"
            "candidate_json=? WHERE id=?",
            (status, decision, actor["id"], ts, note, _j(candidate), oid),
        )
        _event(conn, cid=CID, kind="ext_opinion_triaged", actor=actor, doc_no=o["doc_no"],
               detail={"opinion_id": oid, "decision": decision, "candidate_clause": candidate.get("clause_id"),
                       "note": note})
        conn.commit()
        return get_opinion(actor, oid)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def apply_candidate(actor: dict[str, Any], oid: str) -> dict[str, Any]:
    require_roles(actor, ROLE_OFFICER)
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM ext_opinions WHERE id=?", (oid,)).fetchone()
        if row is None:
            raise ApiError(404, "OPINION_NOT_FOUND", f"顾问意见不存在：{oid}")
        o = _opinion_dict(row)
        cand = o.get("candidate") or {}
        if not cand.get("proposed_text"):
            raise ApiError(409, "EXT_NO_CANDIDATE", "该意见尚未形成内部候选改稿，请先完成取舍（采纳/修改采纳）")
        if o["status"] == "applied":
            raise ApiError(409, "EXT_CANDIDATE_APPLIED", "该候选改稿已应用到工作稿，不能重复应用")
        cid_clause = cand["clause_id"]
        # 经既有编辑闸门写入正式工作稿（经办权限 + work_revision 乐观递增 + 事实留痕）；
        # 顾问侧从未获得任何条款写接口。
        updated = load_working_doc(conn, CID)  # 仅用于存在性
        if next((c for c in updated["clauses"] if c["id"] == cid_clause), None) is None:
            raise ApiError(404, "CLAUSE_NOT_FOUND", f"候选目标条款已不存在：{cid_clause}")
        conn.close()
        from .services import update_clause
        detail = update_clause(actor, CID, cid_clause, {"text": cand["proposed_text"]})
        conn = connect()
        ts = now_iso()
        conn.execute("UPDATE ext_opinions SET status='applied',applied_at=?,applied_by=?,applied_clause_id=? WHERE id=?",
                     (ts, actor["id"], cid_clause, oid))
        _event(conn, cid=CID, kind="ext_candidate_applied", actor=actor, doc_no=o["doc_no"],
               detail={"opinion_id": oid, "clause_id": cid_clause,
                       "work_revision": detail["contract"]["work_revision"]})
        conn.commit()
        result = get_opinion(actor, oid)
        result["work_revision"] = detail["contract"]["work_revision"]
        return result
    except Exception:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def events(actor: dict[str, Any], cid: str | None = None) -> dict[str, Any]:
    require_roles(actor, ROLE_LEGAL, ROLE_OFFICER, "approver")
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT id,contract_id,doc_no,kind,actor_id,actor_role,detail_json,created_at FROM ext_events "
            "WHERE contract_id=? ORDER BY rowid", (cid or CID,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["detail"] = _lj(d.pop("detail_json", "{}"), {})
            out.append(d)
        return {"events": out}
    finally:
        conn.close()

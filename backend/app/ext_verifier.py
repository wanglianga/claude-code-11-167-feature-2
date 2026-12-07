"""受限合同外审自检电池入口：

- `python -m app.ext_verifier`：进程内运行全流程演示编排（70 项检查）+ 附加完整性检查；
- `POST /api/ext-review/verify`：同一入口，供页面「运行外审自检」与 HTTP 脚本调用。

核心场景与检查在 `app/ext_demo.py`（真实驱动服务层与 SQLite，含字节级隐私扫描）。
"""

from __future__ import annotations

import json
import zipfile
from typing import Any

from . import ext_demo
from . import extreview as E
from .db import connect, init_db


def _extra_checks() -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: Any = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    # 生成的 DOCX 必须是合法 zip 且含三个必需部件
    for doc_no in ("ER-2026-0001", "ER-2026-0002"):
        p = E.EXT_FILES_DIR / f"{doc_no}.docx"
        if p.exists():
            try:
                with zipfile.ZipFile(p) as zf:
                    bad = zf.testzip()
                    names = set(zf.namelist())
                add(f"DOCX 包完整且部件齐全 {doc_no}",
                    bad is None and {"[Content_Types].xml", "_rels/.rels", "word/document.xml",
                                     "docProps/core.xml"} <= names,
                    {"bad": bad, "parts": sorted(names)})
            except Exception as e:  # noqa: BLE001
                add(f"DOCX 包完整且部件齐全 {doc_no}", False, str(e))
        else:
            add(f"DOCX 文件存在 {doc_no}", False, str(p))

    conn = connect()
    try:
        tables = ["ext_authorizations", "ext_auth_clauses", "ext_summaries", "ext_review_docs",
                  "ext_opinions", "ext_events", "ext_source_bundles"]
        counts = {t: conn.execute(f"SELECT COUNT(*) n FROM {t}").fetchone()["n"] for t in tables}
        add("外审七张事实表均有数据（演示终态）",
            all(counts[t] > 0 for t in tables if t != "ext_source_bundles") and counts["ext_source_bundles"] >= 1,
            counts)
        story = conn.execute("SELECT id FROM contracts WHERE id='ct_story_001'").fetchone()
        add("基线故事合同 ct_story_001 未被外审重置影响", story is not None)
        # 顾问账号已入种子
        cn = conn.execute("SELECT COUNT(*) n FROM accounts WHERE role='counsel'").fetchone()["n"]
        add("两个本地模拟外部顾问账号就位", cn == 2, {"counsel_accounts": cn})
    finally:
        conn.close()
    return checks


def run_ext_verification() -> dict[str, Any]:
    report = ext_demo.run_ext_demo()
    extra = _extra_checks()
    report["extra_checks"] = extra
    report["total_checks"] = report["total_checks"] + len(extra)
    report["passed_checks"] = report["passed_checks"] + sum(1 for c in extra if c["ok"])
    report["ok"] = report["ok"] and all(c["ok"] for c in extra)
    report["battery"] = "ext-review-alias/1.0"
    return report


if __name__ == "__main__":
    init_db()
    rep = run_ext_verification()
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    print("\n==== EXT VERIFIER SUMMARY ====")
    print(f"overall_ok={rep['ok']} checks={rep['passed_checks']}/{rep['total_checks']}")
    for c in rep.get("extra_checks", []):
        print(f"[{'PASS' if c['ok'] else 'FAIL'}] extra: {c['name']}")
    raise SystemExit(0 if rep["ok"] else 1)

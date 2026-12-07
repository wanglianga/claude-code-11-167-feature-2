"""SQLite 数据层：连接、schema、幂等种子。

所有协商事实（起草、内部备注、审核、批准、发包、收件、应用、回稿、接受、拒绝、
撤回、退出、定稿）均落库为只追加/可追溯记录；SQLite 文件即本题要求的事实存储。
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "platform.db"
DB_PATH = Path(os.environ.get("PLATFORM_DB", str(DEFAULT_DB_PATH)))

ROLE_OFFICER = "officer"        # 采购经办（我方起草）
ROLE_LEGAL = "legal"            # 法务（内部风险/意见私域）
ROLE_APPROVER = "approver"      # 业务批准人（批准后才能正式回稿）
ROLE_COUNTER = "counterparty"   # 对方模拟账号（本地收件模拟端）
ROLE_COUNSEL = "counsel"        # 外部顾问（受限合同外审，本地模拟，不接真实律师服务）

INTERNAL_ROLES = {ROLE_OFFICER, ROLE_LEGAL, ROLE_APPROVER}
SIDE_BY_ROLE = {
    ROLE_OFFICER: "A",
    ROLE_LEGAL: "A",
    ROLE_APPROVER: "A",
    ROLE_COUNTER: "B",
}

ACCOUNTS_SEED = [
    {
        "id": "acc_officer", "username": "officer", "password": "demo1234",
        "display_name": "王立业", "role": ROLE_OFFICER,
        "org": "华晟建设发展有限公司 · 采购部（采购经办）",
    },
    {
        "id": "acc_legal", "username": "legal", "password": "demo1234",
        "display_name": "李慎言", "role": ROLE_LEGAL,
        "org": "华晟建设发展有限公司 · 法务部（法务）",
    },
    {
        "id": "acc_approver", "username": "approver", "password": "demo1234",
        "display_name": "赵宏图", "role": ROLE_APPROVER,
        "org": "华晟建设发展有限公司 · 工程管理中心（业务批准人）",
    },
    {
        "id": "acc_counter", "username": "counterparty", "password": "demo1234",
        "display_name": "陈慕白", "role": ROLE_COUNTER,
        "org": "宏基建设集团有限公司（对方 · 本地模拟收件端）",
    },
    {
        "id": "acc_counsel_shen", "username": "counsel", "password": "demo1234",
        "display_name": "沈砚秋", "role": ROLE_COUNSEL,
        "org": "明衡律师事务所 · 外部法律顾问（受限外审 · 本地模拟）",
    },
    {
        "id": "acc_counsel_gu", "username": "counsel2", "password": "demo1234",
        "display_name": "顾清言", "role": ROLE_COUNSEL,
        "org": "衡达律师事务所 · 外部法律顾问（受限外审 · 本地模拟）",
    },
]


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
  id TEXT PRIMARY KEY,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  display_name TEXT NOT NULL,
  role TEXT NOT NULL,
  org TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contracts (
  id TEXT PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  party_a TEXT NOT NULL,
  party_b TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'drafting',
  owner_id TEXT NOT NULL,
  base_snapshot_id TEXT,
  work_revision INTEGER NOT NULL DEFAULT 1,
  demo_tag TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  exited_by TEXT,
  exit_reason TEXT,
  exited_at TEXT
);
CREATE TABLE IF NOT EXISTS clauses (
  id TEXT NOT NULL,
  contract_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  title TEXT NOT NULL,
  text TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (contract_id, id)
);
CREATE INDEX IF NOT EXISTS idx_clauses_contract ON clauses(contract_id, position);
CREATE TABLE IF NOT EXISTS variables (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  key TEXT NOT NULL,
  label TEXT NOT NULL,
  kind TEXT NOT NULL,
  value TEXT NOT NULL DEFAULT '',
  unit TEXT NOT NULL DEFAULT '',
  source_clause_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (contract_id, key)
);
CREATE TABLE IF NOT EXISTS legal_notes (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  clause_id TEXT,
  author_id TEXT NOT NULL,
  risk_level TEXT NOT NULL,
  category TEXT NOT NULL,
  content TEXT NOT NULL,
  suggestion TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_rounds (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  submitted_by TEXT NOT NULL,
  submitted_at TEXT NOT NULL,
  work_revision INTEGER NOT NULL,
  work_hash TEXT NOT NULL,
  legal_status TEXT NOT NULL DEFAULT 'pending',
  legal_by TEXT, legal_at TEXT, legal_comment TEXT DEFAULT '',
  decision TEXT NOT NULL DEFAULT 'pending',
  decision_by TEXT, decision_at TEXT, decision_comment TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS snapshots (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  side TEXT NOT NULL,
  author_id TEXT,
  kind TEXT NOT NULL,
  format TEXT,
  doc_json TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  package_id TEXT,
  parent_snapshot_id TEXT,
  round_no INTEGER NOT NULL DEFAULT 0,
  note TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE (contract_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_snapshots_contract ON snapshots(contract_id, seq);
CREATE TABLE IF NOT EXISTS packages (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  direction TEXT NOT NULL,
  sender_side TEXT NOT NULL,
  recipient_side TEXT NOT NULL,
  format TEXT NOT NULL,
  round_no INTEGER NOT NULL,
  spec_version TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  baseline_hash TEXT,
  result_hash TEXT,
  status TEXT NOT NULL DEFAULT 'sent',
  summary TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  applied_snapshot_id TEXT,
  apply_problems_json TEXT,
  applied_at TEXT,
  withdrawn_at TEXT,
  withdrawn_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_packages_contract ON packages(contract_id, created_at);
CREATE TABLE IF NOT EXISTS acceptances (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  side TEXT NOT NULL,
  account_id TEXT NOT NULL,
  snapshot_id TEXT NOT NULL,
  package_id TEXT,
  content_hash TEXT NOT NULL,
  round_no INTEGER,
  comment TEXT NOT NULL DEFAULT '',
  superseded INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rejections (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  side TEXT NOT NULL,
  account_id TEXT NOT NULL,
  snapshot_id TEXT,
  package_id TEXT,
  reason TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS facts (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  kind TEXT NOT NULL,
  account_id TEXT,
  side TEXT,
  detail_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inbox_state (
  contract_id TEXT PRIMARY KEY,
  recipient_side TEXT NOT NULL DEFAULT 'B',
  current_snapshot_id TEXT,
  baseline_hash TEXT,
  cleared INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS final_contracts (
  id TEXT PRIMARY KEY,
  contract_id TEXT UNIQUE NOT NULL,
  content_hash TEXT NOT NULL,
  doc_json TEXT NOT NULL,
  a_acceptance_id TEXT NOT NULL,
  b_acceptance_id TEXT NOT NULL,
  finalized_by TEXT NOT NULL,
  finalized_at TEXT NOT NULL
);
-- ---------------------------------------------------------------------------
-- 受限合同外审（别名编排协议 cc-ext-review-alias/1.0）
-- 授权 / 逐条授权 / 法务批准摘要 / 外审文书（含私有映射）/ 顾问意见与还原 / 事件
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ext_source_bundles (
  contract_id TEXT PRIMARY KEY,
  bundle_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ext_summaries (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  code TEXT NOT NULL,
  source_clause_id TEXT NOT NULL,
  title TEXT NOT NULL,
  approved_text TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'approved',
  approved_by TEXT NOT NULL,
  approved_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (contract_id, code, version)
);
CREATE TABLE IF NOT EXISTS ext_authorizations (
  id TEXT PRIMARY KEY,
  auth_no TEXT UNIQUE NOT NULL,
  contract_id TEXT NOT NULL,
  consultant_id TEXT NOT NULL,
  purpose TEXT NOT NULL,
  comment_scopes_json TEXT NOT NULL,
  valid_from TEXT NOT NULL,
  valid_to TEXT NOT NULL,
  protocol TEXT NOT NULL DEFAULT 'alias',
  status TEXT NOT NULL DEFAULT 'approved',
  scope_tag TEXT NOT NULL DEFAULT 'primary',
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  revoked_by TEXT,
  revoked_at TEXT,
  revoke_reason TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ext_auth_contract ON ext_authorizations(contract_id);
CREATE TABLE IF NOT EXISTS ext_auth_clauses (
  id TEXT PRIMARY KEY,
  authorization_id TEXT NOT NULL,
  contract_id TEXT NOT NULL,
  clause_id TEXT NOT NULL,
  original_no INTEGER NOT NULL,
  decision TEXT NOT NULL,
  summary_id TEXT,
  note TEXT NOT NULL DEFAULT '',
  UNIQUE (authorization_id, clause_id)
);
CREATE INDEX IF NOT EXISTS idx_ext_authclauses_auth ON ext_auth_clauses(authorization_id);
CREATE TABLE IF NOT EXISTS ext_review_docs (
  id TEXT PRIMARY KEY,
  doc_no TEXT UNIQUE NOT NULL,
  contract_id TEXT NOT NULL,
  authorization_id TEXT NOT NULL,
  protocol TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'issued',
  doc_seq INTEGER NOT NULL DEFAULT 1,
  mapping_json TEXT NOT NULL,
  artifact_json TEXT NOT NULL,
  rendered_text TEXT NOT NULL,
  docx_path TEXT NOT NULL DEFAULT '',
  artifact_hash TEXT NOT NULL,
  disclosure_json TEXT NOT NULL,
  source_pins_json TEXT NOT NULL,
  issued_by TEXT NOT NULL,
  issued_at TEXT NOT NULL,
  revoked_by TEXT,
  revoked_at TEXT,
  revoke_reason TEXT NOT NULL DEFAULT '',
  download_count INTEGER NOT NULL DEFAULT 0,
  last_download_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ext_docs_contract ON ext_review_docs(contract_id);
CREATE TABLE IF NOT EXISTS ext_opinions (
  id TEXT PRIMARY KEY,
  doc_id TEXT NOT NULL,
  doc_no TEXT NOT NULL,
  contract_id TEXT NOT NULL,
  authorization_id TEXT NOT NULL,
  consultant_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  anchor_kind TEXT NOT NULL,
  external_no INTEGER,
  alias_code TEXT,
  quote TEXT NOT NULL DEFAULT '',
  content TEXT NOT NULL,
  suggested_text TEXT NOT NULL DEFAULT '',
  return_file_json TEXT NOT NULL,
  restoration_json TEXT NOT NULL,
  quote_match INTEGER NOT NULL DEFAULT 1,
  drift_json TEXT NOT NULL DEFAULT '{}',
  late_after_scope INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'submitted',
  triage_decision TEXT NOT NULL DEFAULT '',
  triage_by TEXT,
  triage_at TEXT,
  triage_note TEXT NOT NULL DEFAULT '',
  candidate_json TEXT NOT NULL DEFAULT '{}',
  applied_at TEXT,
  applied_by TEXT,
  applied_clause_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE (doc_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_ext_opinions_doc ON ext_opinions(doc_id);
CREATE TABLE IF NOT EXISTS ext_events (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  doc_no TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL,
  actor_id TEXT,
  actor_role TEXT,
  detail_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ext_events_contract ON ext_events(contract_id, created_at);
"""


def init_db(seed_story: bool = True) -> None:
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        ts = now_iso()
        for a in ACCOUNTS_SEED:
            conn.execute(
                "INSERT OR IGNORE INTO accounts(id,username,password,display_name,role,org,created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (a["id"], a["username"], a["password"], a["display_name"], a["role"], a["org"], ts),
            )
        if seed_story and conn.execute("SELECT COUNT(*) FROM contracts").fetchone()[0] == 0:
            from . import services  # 延迟导入避免循环
            services.seed_story_contract(conn)
        conn.commit()
    finally:
        conn.close()


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def fetch_account(conn: sqlite3.Connection, account_id: str | None) -> dict[str, Any] | None:
    if not account_id:
        return None
    return row_to_dict(conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone())


def next_fact_seq(conn: sqlite3.Connection, contract_id: str) -> int:
    row = conn.execute("SELECT COALESCE(MAX(seq),0)+1 AS s FROM facts WHERE contract_id=?",
                       (contract_id,)).fetchone()
    return int(row["s"])


def add_fact(conn: sqlite3.Connection, contract_id: str, kind: str, *,
             account_id: str | None = None, side: str | None = None,
             detail: dict[str, Any] | None = None, created_at: str | None = None) -> dict[str, Any]:
    import json
    fid = new_id("fact")
    seq = next_fact_seq(conn, contract_id)
    ts = created_at or now_iso()
    conn.execute(
        "INSERT INTO facts(id,contract_id,seq,kind,account_id,side,detail_json,created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (fid, contract_id, seq, kind, account_id, side,
         json.dumps(detail or {}, ensure_ascii=False), ts),
    )
    return {"id": fid, "seq": seq, "kind": kind, "created_at": ts, "detail": detail or {}}

"""受限合同外审 HTTP 路由（/api/ext-review/*）。

角色约定（纯本地模拟，X-Account-Id 标识会话）：
- legal：逐条授权/摘要/引用检查/出具（与 officer 均可出具）/撤权；
- officer：授权后出具、内部取舍、把候选应用到工作稿；
- approver：只读总览；
- counsel（counsel / counsel2）：仅访问指定给自己的文书，导入文件、提交意见。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import Response

from . import ext_service as S
from . import ext_verifier
from .services import get_account

router = APIRouter(prefix="/api/ext-review", tags=["受限合同外审（别名编排）"])


def _actor(x_account_id: str | None) -> dict[str, Any]:
    return get_account(x_account_id)


@router.get("/overview")
def overview(x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.overview(_actor(x_account_id))


@router.get("/consultants")
def consultants(x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return {"consultants": S.list_consultants(_actor(x_account_id))}


# --------------------------------------------------------------------------- #
# 法务：摘要 / 授权 / 引用检查 / 撤权
# --------------------------------------------------------------------------- #
@router.post("/summaries")
def create_summary(body: dict[str, Any] | None = None,
                   x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.create_summary(_actor(x_account_id), body or {})


@router.post("/authorizations")
def create_authorization(body: dict[str, Any] | None = None,
                         x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.create_authorization(_actor(x_account_id), body or {})


@router.get("/authorizations/{aid}")
def authorization_detail(aid: str, x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return {"authorization": S.authorization_detail(aid)}


@router.post("/authorizations/{aid}/check")
def check_authorization(aid: str, x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.check_authorization(_actor(x_account_id), aid)


@router.post("/authorizations/{aid}/revoke")
def revoke_authorization(aid: str, body: dict[str, Any] | None = None,
                         x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.revoke_authorization(_actor(x_account_id), aid, body or {})


# --------------------------------------------------------------------------- #
# 外审文书：出具 / 详情 / 产物 / 下载 / 导入
# --------------------------------------------------------------------------- #
@router.post("/docs")
def issue_doc(body: dict[str, Any] | None = None,
              x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.issue_doc(_actor(x_account_id), body or {})


@router.get("/docs/{doc_no}")
def doc_detail(doc_no: str, x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.doc_detail(_actor(x_account_id), doc_no)


@router.get("/docs/{doc_no}/artifact")
def doc_artifact(doc_no: str, x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.doc_artifact(_actor(x_account_id), doc_no)


@router.get("/docs/{doc_no}/download")
def download_doc(doc_no: str, fmt: str = "json",
                 x_account_id: str | None = Header(default=None)) -> Response:
    filename, media_type, data = S.download_doc(_actor(x_account_id), doc_no, fmt)
    return Response(content=data, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/docs/{doc_no}/import")
def import_delivered(doc_no: str, x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.import_delivered(_actor(x_account_id), doc_no)


@router.post("/import-file")
async def import_uploaded_file(request: Request,
                               x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    raw = await request.body()
    return S.import_uploaded_file(_actor(x_account_id), raw)


# --------------------------------------------------------------------------- #
# 顾问意见 / 内部还原与采用
# --------------------------------------------------------------------------- #
@router.post("/docs/{doc_no}/opinions")
def submit_opinion(doc_no: str, body: dict[str, Any] | None = None,
                   x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.submit_opinion(_actor(x_account_id), doc_no, body or {})


@router.get("/opinions")
def list_opinions(doc_no: str | None = None,
                  x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.list_opinions(_actor(x_account_id), doc_no)


@router.get("/opinions/{oid}")
def opinion_detail(oid: str, x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.get_opinion(_actor(x_account_id), oid)


@router.post("/opinions/{oid}/triage")
def triage_opinion(oid: str, body: dict[str, Any] | None = None,
                   x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.triage_opinion(_actor(x_account_id), oid, body or {})


@router.post("/opinions/{oid}/apply-candidate")
def apply_candidate(oid: str, x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.apply_candidate(_actor(x_account_id), oid)


@router.get("/events")
def events(cid: str | None = None, x_account_id: str | None = Header(default=None)) -> dict[str, Any]:
    return S.events(_actor(x_account_id), cid)


# --------------------------------------------------------------------------- #
# 演示与自检
# --------------------------------------------------------------------------- #
@router.post("/demo/reset")
def demo_reset() -> dict[str, Any]:
    return S.reset_ext_demo()


@router.post("/demo/run")
def demo_run() -> dict[str, Any]:
    from .ext_demo import run_ext_demo
    return run_ext_demo()


@router.post("/verify")
def verify() -> dict[str, Any]:
    return ext_verifier.run_ext_verification()

// 极简 fetch 封装：统一注入 X-Account-Id、错误规范化、本地账号持久化。
import type { Account } from './types'

const ACCOUNT_KEY = 'cc_platform_account_id'

export function getStoredAccountId(): string | null {
  return localStorage.getItem(ACCOUNT_KEY)
}
export function setStoredAccountId(id: string | null) {
  if (id) localStorage.setItem(ACCOUNT_KEY, id)
  else localStorage.removeItem(ACCOUNT_KEY)
}

export class ApiClientError extends Error {
  status: number
  code: string
  details: any
  constructor(status: number, code: string, message: string, details?: any) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

async function request<T = any>(method: string, path: string, body?: any): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  const accountId = getStoredAccountId()
  if (accountId) headers['X-Account-Id'] = accountId
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  let resp: Response
  try {
    resp = await fetch(path, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
  } catch (e) {
    throw new ApiClientError(0, 'NETWORK', `无法连接后端服务（${(e as Error).message}）。请确认 FastAPI 已在 8000 端口启动。`)
  }
  const text = await resp.text()
  let data: any = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = { _raw: text }
  }
  if (!resp.ok) {
    const err = data?.error || {}
    throw new ApiClientError(resp.status, err.code || `HTTP_${resp.status}`,
      err.message || `请求失败（${resp.status}）`, err.details)
  }
  return data as T
}

export const api = {
  health: () => request('GET', '/api/health'),
  accounts: () => request<{ accounts: Account[] }>('GET', '/api/accounts'),
  login: (username: string, password: string) =>
    request<{ account: Account }>('POST', '/api/auth/login', { username, password }),
  me: () => request<{ account: Account }>('GET', '/api/me'),

  listContracts: () => request<{ contracts: any[] }>('GET', '/api/contracts'),
  createContract: (body: any) => request('POST', '/api/contracts', body),
  getContract: (cid: string) => request<any>('GET', `/api/contracts/${cid}`),
  exitContract: (cid: string, reason: string) =>
    request('POST', `/api/contracts/${cid}/exit`, { reason }),
  timeline: (cid: string) => request<{ timeline: any[] }>('GET', `/api/contracts/${cid}/timeline`),

  addClause: (cid: string, body: any) => request('POST', `/api/contracts/${cid}/clauses`, body),
  updateClause: (cid: string, clid: string, body: any) =>
    request('PATCH', `/api/contracts/${cid}/clauses/${clid}`, body),
  deleteClause: (cid: string, clid: string) =>
    request('DELETE', `/api/contracts/${cid}/clauses/${clid}`),
  moveClause: (cid: string, clid: string, direction: 'up' | 'down') =>
    request('POST', `/api/contracts/${cid}/clauses/${clid}/move`, { direction }),
  reorder: (cid: string, orderedIds: string[]) =>
    request('POST', `/api/contracts/${cid}/clauses/reorder`, { ordered_ids: orderedIds }),

  upsertVariable: (cid: string, body: any) => request('POST', `/api/contracts/${cid}/variables`, body),
  updateVariable: (vid: string, body: any) => request('PATCH', `/api/variables/${vid}`, body),
  deleteVariable: (vid: string) => request('DELETE', `/api/variables/${vid}`),

  validation: (cid: string) => request<any>('GET', `/api/contracts/${cid}/validation`),
  workingDiff: (cid: string) => request<any>('GET', `/api/contracts/${cid}/working-diff`),
  snapshots: (cid: string) => request<{ snapshots: any[] }>('GET', `/api/contracts/${cid}/snapshots`),
  snapshot: (sid: string) => request<any>('GET', `/api/snapshots/${sid}`),
  compare: (cid: string, left: string, right: string) =>
    request<any>('GET', `/api/contracts/${cid}/compare/${left}/${right}`),

  submitReview: (cid: string) => request('POST', `/api/contracts/${cid}/review/submit`),
  addNote: (cid: string, body: any) => request('POST', `/api/contracts/${cid}/notes`, body),
  updateNote: (nid: string, body: any) => request('PATCH', `/api/notes/${nid}`, body),
  legalDecide: (rid: string, body: any) => request('POST', `/api/reviews/${rid}/legal-decide`, body),
  approve: (rid: string, body: any) => request('POST', `/api/reviews/${rid}/approve`, body),

  issuePackage: (cid: string, body: any) => request('POST', `/api/contracts/${cid}/packages`, body),
  withdraw: (cid: string, pid: string) =>
    request('POST', `/api/contracts/${cid}/withdraw/${pid}`),
  getPackage: (pid: string) => request<any>('GET', `/api/packages/${pid}`),
  downloadUrl: (pid: string) => `/api/packages/${pid}/download`,
  async downloadPackageBlob(pid: string): Promise<Blob> {
    const headers: Record<string, string> = { Accept: 'application/json' }
    const accountId = getStoredAccountId()
    if (accountId) headers['X-Account-Id'] = accountId
    const resp = await fetch(`/api/packages/${pid}/download`, { headers })
    if (!resp.ok) {
      let msg = `下载失败（${resp.status}）`
      try { const j = await resp.json(); msg = j?.error?.message || msg } catch { /* ignore */ }
      throw new Error(msg)
    }
    return resp.blob()
  },
  applyPackage: (pid: string) => request<any>('POST', `/api/packages/${pid}/apply`),
  clearBaseline: (cid: string) =>
    request('POST', `/api/contracts/${cid}/inbox/clear-baseline`, {}),
  baselineRequest: (cid: string) =>
    request('POST', `/api/contracts/${cid}/baseline-request`, {}),
  counterReply: (cid: string, body: any) =>
    request('POST', `/api/contracts/${cid}/counter-reply`, body),
  fullReply: (cid: string, body: any) =>
    request('POST', `/api/contracts/${cid}/full-reply`, body),
  rejectPackage: (pid: string, reason: string) =>
    request('POST', `/api/packages/${pid}/reject`, { reason }),
  adoptReply: (pid: string, mode: 'replace' | 'merge_stable') =>
    request('POST', `/api/packages/${pid}/adopt`, { mode }),

  accept: (cid: string, body: any = {}) => request('POST', `/api/contracts/${cid}/accept`, body),
  finalize: (cid: string) => request('POST', `/api/contracts/${cid}/finalize`),
  acceptances: (cid: string) => request<{ acceptances: any[] }>('GET', `/api/contracts/${cid}/acceptances`),

  demoReset: () => request('POST', '/api/demo/reset', {}),
  demoVerify: () => request<any>('POST', '/api/demo/verify', {}),
  demoScenario: (name: string) => request<any>('POST', `/api/demo/scenario/${name}`, {}),

  // ---------------- 受限合同外审（别名编排 cc-ext-review-alias/1.0） ----------------
  extOverview: () => request<any>('GET', '/api/ext-review/overview'),
  extConsultants: () => request<{ consultants: any[] }>('GET', '/api/ext-review/consultants'),
  extCreateSummary: (body: any) => request<any>('POST', '/api/ext-review/summaries', body),
  extCreateAuth: (body: any) => request<any>('POST', '/api/ext-review/authorizations', body),
  extAuthDetail: (id: string) => request<any>('GET', `/api/ext-review/authorizations/${id}`),
  extCheckAuth: (id: string) => request<any>('POST', `/api/ext-review/authorizations/${id}/check`, {}),
  extRevokeAuth: (id: string, reason: string) =>
    request<any>('POST', `/api/ext-review/authorizations/${id}/revoke`, { reason }),
  extIssueDoc: (authorizationId: string) =>
    request<any>('POST', '/api/ext-review/docs', { authorization_id: authorizationId }),
  extDoc: (docNo: string) => request<any>('GET', `/api/ext-review/docs/${encodeURIComponent(docNo)}`),
  extArtifact: (docNo: string) =>
    request<any>('GET', `/api/ext-review/docs/${encodeURIComponent(docNo)}/artifact`),
  extImportDelivered: (docNo: string) =>
    request<any>('POST', `/api/ext-review/docs/${encodeURIComponent(docNo)}/import`, {}),
  extSubmitOpinion: (docNo: string, body: any) =>
    request<any>('POST', `/api/ext-review/docs/${encodeURIComponent(docNo)}/opinions`, body),
  extOpinions: (docNo?: string) =>
    request<{ opinions: any[] }>('GET',
      `/api/ext-review/opinions${docNo ? `?doc_no=${encodeURIComponent(docNo)}` : ''}`),
  extOpinion: (oid: string) => request<any>('GET', `/api/ext-review/opinions/${oid}`),
  extTriage: (oid: string, body: any) =>
    request<any>('POST', `/api/ext-review/opinions/${oid}/triage`, body),
  extApplyCandidate: (oid: string) =>
    request<any>('POST', `/api/ext-review/opinions/${oid}/apply-candidate`, {}),
  extEvents: () => request<{ events: any[] }>('GET', '/api/ext-review/events'),
  extDemoReset: () => request<any>('POST', '/api/ext-review/demo/reset', {}),
  extDemoRun: () => request<any>('POST', '/api/ext-review/demo/run', {}),
  extVerify: () => request<any>('POST', '/api/ext-review/verify', {}),

  async extDownloadBlob(docNo: string, fmt: 'json' | 'txt' | 'docx'): Promise<Blob> {
    const headers: Record<string, string> = { Accept: '*/*' }
    const accountId = getStoredAccountId()
    if (accountId) headers['X-Account-Id'] = accountId
    const resp = await fetch(`/api/ext-review/docs/${encodeURIComponent(docNo)}/download?fmt=${fmt}`, { headers })
    if (!resp.ok) {
      let msg = `下载失败（${resp.status}）`
      try { const j = await resp.json(); msg = j?.error?.message || msg } catch { /* ignore */ }
      throw new Error(msg)
    }
    return resp.blob()
  },

  async extUploadFile(file: File): Promise<any> {
    const headers: Record<string, string> = { 'Content-Type': 'application/json', Accept: 'application/json' }
    const accountId = getStoredAccountId()
    if (accountId) headers['X-Account-Id'] = accountId
    const resp = await fetch('/api/ext-review/import-file', { method: 'POST', headers, body: file })
    const text = await resp.text()
    let data: any = null
    try { data = text ? JSON.parse(text) : null } catch { data = { _raw: text } }
    if (!resp.ok) {
      throw new ApiClientError(resp.status, data?.error?.code || `HTTP_${resp.status}`,
        data?.error?.message || `导入失败（${resp.status}）`, data?.error?.details)
    }
    return data
  },
}

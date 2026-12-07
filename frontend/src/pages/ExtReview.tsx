// 受限合同外审工作台：开发者选定的唯一成稿协议为「别名编排」
// cc-ext-review-alias/1.0（外部连续号 + 本次私有映射）。
// 法务侧：逐条授权/摘要、引用检查、出具、文件预览/映射/扫描、意见还原对照、
//         漂移取舍与候选应用、撤权、一键全流程演示与自检。
// 顾问侧（role=counsel）：指定文书列表、导入实际文件/文件上传回读、
//         别名文书阅读、锚点意见提交、越权试改自检、披露说明。
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiClientError } from '../api'
import { useAuth } from '../auth'
import { Button, Badge, Modal, Tabs, PageHeader, Spinner, ErrorBox, Empty, Field } from '../components/ui'
import { DiffSegmentsView } from '../components/DiffView'
import { toast } from '../components/Toast'
import { fmtTime } from '../protocol'

const CONTRACT_ID = 'ct_ext_review_demo'
const SCOPE_LABELS: Record<string, string> = {
  payment_nodes: '付款节点、比例与金额口径',
  acceptance_procedure: '竣工验收程序与期限',
  settlement_linkage: '结算付款与验收、定义摘要的衔接',
  invoice_tax: '发票开具与税务安排',
  misc_provisions: '争议解决与附则',
}
const CANONICAL_APPROVED_NOS = [2, 4, 8, 10]

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 5000)
}

function statusTone(status: string): 'green' | 'red' | 'amber' | 'gray' | 'blue' {
  if (status === 'issued' || status === 'approved' || status === 'applied' || status === 'adopt') return 'green'
  if (status === 'revoked' || status === 'rejected') return 'red'
  if (status === 'triaged' || status === 'submitted') return 'amber'
  return 'gray'
}

function StatusBadge({ status }: { status: string }) {
  const label: Record<string, string> = {
    issued: '已出具', revoked: '已撤销', approved: '已授权', submitted: '待内部处理',
    triaged: '已取舍·待应用', applied: '候选已应用', rejected: '不采纳', adopt: '采纳',
    modify: '修改后采纳',
  }
  return <Badge tone={statusTone(status)}>{label[status] || status}</Badge>
}

// --------------------------------------------------------------------------- //
// 别名文书正文渲染（顾问与内部预览共用；artifact 已是真实裁剪后的可见件）
// --------------------------------------------------------------------------- //
function ArtifactBody({ a }: { a: any }) {
  if (!a) return <div className="muted">暂无文书内容（撤销后不再提供新的产物正文）。</div>
  return (
    <div className="ex-doc">
      <div className="ex-doc-meta">
        <div><b>文书号：</b><span className="mono">{a.doc_no}</span>　<b>协议：</b><span className="mono">{a.protocol}</span></div>
        <div><b>合同：</b>{a.contract?.title}（{a.contract?.code}）</div>
        <div><b>出具方：</b>{a.issuer?.org} {a.issuer?.name}　<b>接收顾问：</b>{a.recipient?.org} {a.recipient?.name}</div>
        <div><b>审阅用途：</b>{a.purpose}</div>
        <div><b>可提意见范围：</b>{(a.comment_scope_labels || []).join('；')}</div>
        <div><b>有效期：</b>{a.validity?.from} ～ {a.validity?.to}</div>
        <div className="ex-numbering-note">📐 {a.numbering_notice}</div>
      </div>
      {a.clauses?.map((c: any) => (
        <section className="ex-clause" key={c.external_id}>
          <h4>第{c.external_no}条　{c.title}</h4>
          <p>{c.text}</p>
        </section>
      ))}
      {a.definition_summaries?.length > 0 && (
        <div className="ex-sum-block">
          <h4>二、法务批准的定义摘要（必要披露，非原文）</h4>
          {a.definition_summaries.map((s: any) => (
            <section className="ex-summary" key={s.alias}>
              <div className="ex-sum-head"><Badge tone="purple">{s.alias}</Badge><b>{s.title}</b></div>
              <p>{s.text}</p>
            </section>
          ))}
        </div>
      )}
      <p className="ex-statement">📌 {a.disclosure_statement}</p>
      <p className="ex-hash mono">可见核心哈希（完整性校验，非隐私证明）：{a.artifact_hash}</p>
    </div>
  )
}

// --------------------------------------------------------------------------- //
// 页面入口
// --------------------------------------------------------------------------- //
export default function ExtReviewPage() {
  const { account } = useAuth()
  const [ov, setOv] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState<any>(null)

  const reload = async () => {
    setLoading(true)
    try {
      setOv(await api.extOverview())
      setErr(null)
    } catch (e) {
      setErr(e)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void reload() }, [])

  if (loading && !ov) return <div className="main"><Spinner label="正在加载受限外审工作台…" /></div>
  if (err && !ov) return <div className="main"><ErrorBox error={err} onRetry={() => void reload()} /></div>

  const isCounsel = account?.role === 'counsel'
  return (
    <div className="main ex-wrap">
      <PageHeader
        title="受限合同外审"
        subtitle="法务指定接收顾问 / 审阅用途 / 可读条款 / 可提意见范围 / 有效期；真实裁剪、引用闭合检查、文件回读、顾问意见按本次私有映射还原、内部取舍采用。本地模拟，不连接真实邮箱或律师服务。"
        actions={<Badge tone="cyan" title="开发者在两种编排中选定别名模式作为唯一成稿协议；页面不提供模式切换">成稿协议：别名编排 alias/1.0（唯一）</Badge>}
      />
      {isCounsel
        ? <CounselView ov={ov} reload={reload} />
        : <InternalView ov={ov} reload={reload} role={account?.role || ''} />}
      <div className="ex-boundary">
        边界：外审样例合同 10 条中仅原第 2、4、8、10 条经法务授权可读；原第 8 条引用原第 5 条定义，
        仅以法务批准的必要摘要 <span className="mono">SUM-FLOOR-01</span> 闭合。未授权正文、变量值、内部批注、
        Word 元数据/批注、附件索引与编辑历史均在投影阶段剔除；黑块遮挡不算脱敏。
      </div>
    </div>
  )
}

// --------------------------------------------------------------------------- //
// 顾问工作台
// --------------------------------------------------------------------------- //
function CounselView({ ov, reload }: { ov: any; reload: () => Promise<void> }) {
  const docs: any[] = ov?.docs || []
  const [activeNo, setActiveNo] = useState<string | null>(docs[0]?.doc_no || null)
  const [detail, setDetail] = useState<any>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [readback, setReadback] = useState<any>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [attackMsg, setAttackMsg] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const openDoc = async (no: string) => {
    setActiveNo(no)
    setDetailLoading(true)
    setReadback(null)
    setAttackMsg(null)
    try {
      setDetail(await api.extDoc(no))
    } catch (e: any) {
      toast(e.message || '打开文书失败', 'error')
      setDetail(null)
    } finally {
      setDetailLoading(false)
    }
  }
  useEffect(() => { if (activeNo) void openDoc(activeNo) /* eslint-disable-line react-hooks/exhaustive-deps */ }, [activeNo])

  async function importDelivered() {
    if (!activeNo) return
    setBusy('import')
    try {
      const r = await api.extImportDelivered(activeNo)
      setReadback(r.readback)
      setDetail((d: any) => ({ ...d, artifact: r.artifact, readback: r.readback }))
      toast('已导入平台送达的实际审阅文件，回读核验通过', 'success')
    } catch (e: any) { toast(e.message, 'error') } finally { setBusy(null) }
  }

  async function onPickFile(ev: React.ChangeEvent<HTMLInputElement>) {
    const f = ev.target.files?.[0]
    ev.target.value = ''
    if (!f) return
    setBusy('upload')
    try {
      const r = await api.extUploadFile(f)
      setReadback(r.readback)
      toast(`已导入本地文件 ${f.name}：协议/哈希/归属回读通过`, 'success')
      await reload()
      setActiveNo(r.doc_no)
    } catch (e: any) { toast(e.message || '文件导入失败', 'error') } finally { setBusy(null) }
  }

  async function download(fmt: 'json' | 'txt' | 'docx') {
    if (!activeNo) return
    setBusy(`dl-${fmt}`)
    try {
      const blob = await api.extDownloadBlob(activeNo, fmt)
      saveBlob(blob, `${activeNo}.${fmt === 'docx' ? 'docx' : fmt}`)
    } catch (e: any) { toast(e.message, 'error') } finally { setBusy(null) }
  }

  async function attack(kind: 'no5' | 'bypass') {
    if (!activeNo) return
    setAttackMsg(null)
    const payload: any = kind === 'no5'
      ? { anchor_kind: 'clause', external_no: 5, quote: 'x', content: '模拟顾问尝试对文书中不存在的外部第5条提意见' }
      : { anchor_kind: 'clause', external_no: 3, original_no: 3, quote: '任何结算付款在内部审批中不得低于该定义确定的控制口径', content: '模拟顾问绕过别名，直接声称指正式合同原第3条' }
    try {
      await api.extSubmitOpinion(activeNo, payload)
      setAttackMsg('⚠️  unexpectedly accepted')
    } catch (e: any) {
      setAttackMsg(`已被平台拒绝（${e.code || 'ERROR'} · HTTP ${e.status}）：${e.message}`)
      toast(`越权试改被拦截：${e.code}`, 'success')
    }
  }

  const revoked = detail?.status === 'revoked'
  const artifact = detail?.artifact
  const myOpinions: any[] = detail?.opinions || []

  return (
    <div className="ex-counsel-grid">
      <div className="ex-doc-list panel">
        <div className="panel-title">指定给我的外审文书（{docs.length}）</div>
        {docs.length === 0 && <Empty text="当前顾问账号没有被指定任何外审文书" hint="请法务在「授权与摘要」中指定接收顾问" />}
        {docs.map((d: any) => (
          <button key={d.doc_no} className={`ex-doc-card ${activeNo === d.doc_no ? 'active' : ''}`} onClick={() => void openDoc(d.doc_no)}>
            <div className="ex-doc-card-top">
              <span className="mono ex-no">{d.doc_no}</span>
              <StatusBadge status={d.status} />
            </div>
            <div className="ex-doc-purpose">{d.purpose}</div>
            <div className="ex-doc-meta-line">{d.clause_count} 个外部条款 · {d.summary_count} 份批准摘要 · 有效期至 {fmtTime(d.valid_to)}</div>
            <div className="ex-doc-meta-line muted">授权 {d.auth_no} · 出具 {fmtTime(d.issued_at)}</div>
          </button>
        ))}
        <div className="ex-upload-box">
          <input ref={fileRef} type="file" accept=".json,application/json" style={{ display: 'none' }} onChange={(e) => void onPickFile(e)} />
          <Button variant="secondary" size="sm" disabled={busy === 'upload'} onClick={() => fileRef.current?.click()}>
            {busy === 'upload' ? '导入中…' : '📂 导入本地审阅文件（JSON）'}
          </Button>
          <div className="field-hint">选择此前下载的 <span className="mono">ER-xxxx.json</span>；平台重新解析并核验协议标识、哈希与文书归属。</div>
        </div>
      </div>

      <div className="ex-counsel-main">
        {!activeNo && <div className="panel"><Empty text="请选择左侧文书" /></div>}
        {activeNo && detailLoading && <div className="panel"><Spinner label="正在回读文书…" /></div>}
        {activeNo && !detailLoading && detail && (
          <>
            {revoked && (
              <div className="ex-revoked-banner">
                <b>⛔ 该文书已被法务撤销。</b> {detail.revoked_notice || detail.disclosure_notice}
                <div className="field-hint">撤销原因：{detail.revoke_reason || '—'}；撤销时间：{fmtTime(detail.revoked_at)}</div>
              </div>
            )}
            <div className="panel ex-toolbar">
              <div className="ex-toolbar-left">
                <Button size="sm" variant="primary" disabled={revoked || busy === 'import'} onClick={() => void importDelivered()}>
                  {busy === 'import' ? '导入回读中…' : '📥 导入平台送达文件并回读'}
                </Button>
                <Button size="sm" variant="secondary" disabled={revoked || !!busy} onClick={() => void download('json')}>下载 JSON</Button>
                <Button size="sm" variant="secondary" disabled={revoked || !!busy} onClick={() => void download('txt')}>下载 TXT</Button>
                <Button size="sm" variant="secondary" disabled={revoked || !!busy} onClick={() => void download('docx')}>下载 DOCX</Button>
              </div>
              {readback && <Badge tone={readback.ok ? 'green' : 'red'}>回读 {readback.ok ? '通过' : '失败'}：{readback.clause_count} 条 / {readback.summary_count} 摘要</Badge>}
            </div>

            {!revoked && artifact ? (
              <>
                <div className="panel ex-preview-panel"><ArtifactBody a={artifact} /></div>
                <OpinionComposer docNo={activeNo} anchors={artifact.anchors || []} clauses={artifact.clauses || []} onSubmitted={async () => { await reload(); await openDoc(activeNo) }} />
                <div className="panel">
                  <div className="panel-title">我的回件意见（{myOpinions.length}）</div>
                  {myOpinions.length === 0 && <div className="muted">尚未提交意见。</div>}
                  {myOpinions.map((o: any) => (
                    <div key={o.id} className="ex-my-opinion">
                      <div className="ex-my-op-head">
                        <Badge tone="blue">第 {o.seq} 条意见 · {o.return_file?.return_no}</Badge>
                        <StatusBadge status={o.status} />
                        <span className="muted">{fmtTime(o.created_at)}</span>
                      </div>
                      <div className="ex-anchor-echo">锚点：{o.anchor_kind === 'clause' ? `外部第${o.external_no}条` : `摘要 ${o.alias_code}`} ｜ 引用：<span className="ex-quote">“{o.quote}”</span></div>
                      <p>{o.content}</p>
                    </div>
                  ))}
                </div>
                <div className="panel">
                  <div className="panel-title">越权试改自检（模拟顾问越界，平台必须拒绝）</div>
                  <div className="ex-toolbar-left">
                    <Button size="sm" variant="danger" onClick={() => void attack('no5')}>尝试锚定不存在的外部第5条</Button>
                    <Button size="sm" variant="danger" onClick={() => void attack('bypass')}>绕过别名直接声称原第3条</Button>
                  </div>
                  {attackMsg && <div className="ex-attack-msg">{attackMsg}</div>}
                </div>
              </>
            ) : (
              <div className="panel">
                <div className="panel-title">实际披露说明（撤销前合法取得的副本按此保留）</div>
                <div className="ex-manifest">
                  <p>{detail.disclosure_notice}</p>
                  <table className="ex-table">
                    <thead><tr><th>可见片段</th><th>别名/外部号</th><th>标题</th><th>字符数</th></tr></thead>
                    <tbody>
                      {(detail.manifest?.clauses || []).map((c: any) => (
                        <tr key={c.external_id}><td>条款</td><td>外部第{c.external_no}条 / {c.external_id}</td><td>{c.title}</td><td className="mono">{c.chars}</td></tr>
                      ))}
                      {(detail.manifest?.summaries || []).map((s: any) => (
                        <tr key={s.alias}><td>批准摘要</td><td className="mono">{s.alias}</td><td>{s.title}</td><td className="mono">{s.chars}</td></tr>
                      ))}
                    </tbody>
                  </table>
                  <Badge tone={detail.privacy_clean === false ? 'red' : 'green'}>秘密扫描：{detail.privacy_clean === false ? '发现命中' : '零命中'}</Badge>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}

// --------------------------------------------------------------------------- //
// 顾问意见填写（锚定外部号/别名 + 引用 + 意见 + 建议改文）
// --------------------------------------------------------------------------- //
function OpinionComposer({ docNo, anchors, clauses, onSubmitted }: { docNo: string; anchors: any[]; clauses: any[]; onSubmitted: () => Promise<void> }) {
  const clauseAnchors = anchors.filter((a) => a.anchor_kind === 'clause')
  const summaryAnchors = anchors.filter((a) => a.anchor_kind === 'summary')
  const [anchorKind, setAnchorKind] = useState<'clause' | 'summary'>('clause')
  const [externalNo, setExternalNo] = useState<number>(clauseAnchors[0]?.external_no ?? 1)
  const [alias, setAlias] = useState<string>(summaryAnchors[0]?.alias ?? '')
  const [quote, setQuote] = useState('')
  const [content, setContent] = useState('')
  const [suggested, setSuggested] = useState('')
  const [busy, setBusy] = useState(false)

  const currentAnchor = clauseAnchors.find((a) => a.external_no === externalNo)

  async function submit() {
    if (!content.trim()) { toast('请填写意见正文', 'error'); return }
    setBusy(true)
    try {
      const body: any = { anchor_kind: anchorKind, quote, content: content.trim(), suggested_text: suggested.trim() }
      if (anchorKind === 'clause') body.external_no = Number(externalNo)
      else body.alias_code = alias
      const r = await api.extSubmitOpinion(docNo, body)
      toast(`意见 ${r.seq} 已提交并按本份文书映射还原（回件号 ${r.return_no}）`, 'success')
      setContent(''); setSuggested(''); setQuote('')
      await onSubmitted()
    } catch (e: any) {
      toast(e.message || '意见提交失败', 'error')
    } finally { setBusy(false) }
  }

  return (
    <div className="panel ex-composer">
      <div className="panel-title">填写顾问意见（仅可锚定本件外部条号/摘要别名）</div>
      <div className="ex-form-grid">
        <Field label="锚点类型">
          <select value={anchorKind} onChange={(e) => setAnchorKind(e.target.value as any)}>
            <option value="clause">外部条款条号</option>
            {summaryAnchors.length > 0 && <option value="summary">批准定义摘要别名</option>}
          </select>
        </Field>
        {anchorKind === 'clause' ? (
          <Field label="外部条号（本件连续编号）">
            <select value={externalNo} onChange={(e) => setExternalNo(Number(e.target.value))}>
              {clauseAnchors.map((a) => <option key={a.external_id} value={a.external_no}>第{a.external_no}条《{a.title}》</option>)}
            </select>
          </Field>
        ) : (
          <Field label="摘要别名">
            <select value={alias} onChange={(e) => setAlias(e.target.value)}>
              {summaryAnchors.map((a) => <option key={a.alias} value={a.alias}>{a.alias} · {a.title}</option>)}
            </select>
          </Field>
        )}
      </div>
      <Field label="引用原文片段（须与导入文件中的文字一致，用于锚点核验）" hint={anchorKind === 'clause' && currentAnchor ? `可点击「引用整条」自动填入第${currentAnchor.external_no}条全文` : undefined}>
        <textarea rows={2} value={quote} onChange={(e) => setQuote(e.target.value)} placeholder="从审阅文件中复制的片段；留空则不做片段一致性核验" />
      </Field>
      {anchorKind === 'clause' && currentAnchor && (
        <div style={{ marginBottom: 8 }}>
          <Button size="sm" variant="ghost" onClick={() => {
            const cl = clauses.find((c) => c.external_no === externalNo)
            if (cl) setQuote(cl.text)
          }}>引用整条第{externalNo}条全文（填入引用框，保证片段核验一致）</Button>
        </div>
      )}
      <Field label="意见内容（须在法务指定的可提意见范围内）">
        <textarea rows={3} value={content} onChange={(e) => setContent(e.target.value)} placeholder="例如：外部第3条的摘要口径是否足以支撑付款与验收审查？建议明确……" />
      </Field>
      <Field label="建议修改文字（仅作为意见，不直接改动正式合同）">
        <textarea rows={2} value={suggested} onChange={(e) => setSuggested(e.target.value)} placeholder="可选；内部经办取舍后会在原条款命名空间内形成候选改稿" />
      </Field>
      <div className="ex-composer-foot">
        <Button variant="primary" disabled={busy} onClick={() => void submit()}>{busy ? '提交中…' : '提交意见（生成顾问回件）'}</Button>
      </div>
    </div>
  )
}

// --------------------------------------------------------------------------- //
// 内部工作台
// --------------------------------------------------------------------------- //
function InternalView({ ov, reload, role }: { ov: any; reload: () => Promise<void>; role: string }) {
  const [tab, setTab] = useState('auth')
  const [modal, setModal] = useState<any>(null)
  const [report, setReport] = useState<any>(null)
  const [running, setRunning] = useState<string | null>(null)
  const isOfficer = role === 'officer'
  const isLegal = role === 'legal'

  async function runDemo(kind: 'run' | 'verify') {
    setRunning(kind)
    try {
      const r = kind === 'verify' ? await api.extVerify() : await api.extDemoRun()
      setReport(r)
      setModal({ type: 'report' })
      await reload()
    } catch (e: any) { toast(e.message || '演示执行失败', 'error') } finally { setRunning(null) }
  }

  return (
    <>
      <div className="ex-action-bar panel">
        <div>
          <b>样例合同：</b>{ov.contract?.title}
          <span className="muted">（{ov.contract?.code} · 10 条 · 当前 work_revision={ov.contract?.work_revision}）</span>
        </div>
        <div className="ex-toolbar-left">
          <Button variant="primary" disabled={running !== null} onClick={() => void runDemo('run')}>
            {running === 'run' ? '全流程演示执行中…' : '▶ 一键运行外审全流程演示（重建样例+70项检查）'}
          </Button>
          <Button variant="secondary" disabled={running !== null} onClick={() => void runDemo('verify')}>
            {running === 'verify' ? '自检中…' : '🧪 运行外审自检电池（75项）'}
          </Button>
          <Button variant="ghost" onClick={() => void reload()}>刷新</Button>
        </div>
      </div>

      <Tabs active={tab} onChange={setTab} tabs={[
        { key: 'auth', label: `授权与摘要（${ov.authorizations?.length || 0}）` },
        { key: 'docs', label: `外审文书（${ov.docs?.length || 0}）` },
        { key: 'opinions', label: `顾问意见与采用（${ov.opinions?.length || 0}）` },
        { key: 'events', label: '事实时间线' },
        { key: 'demo', label: '规定场景与报告' },
      ]} />

      {tab === 'auth' && <AuthTab ov={ov} isLegal={isLegal} setModal={setModal} reload={reload} />}
      {tab === 'docs' && <DocsTab ov={ov} setModal={setModal} />}
      {tab === 'opinions' && <OpinionsTab ov={ov} setModal={setModal} isOfficer={isOfficer} />}
      {tab === 'events' && <EventsTab ov={ov} />}
      {tab === 'demo' && <DemoTab report={report} setReport={setReport} setModal={setModal} running={running} runDemo={runDemo} />}

      {modal?.type === 'doc' && <DocModal docNo={modal.no} onClose={() => setModal(null)} />}
      {modal?.type === 'opinion' && <OpinionModal oid={modal.id} ov={ov} role={role} isOfficer={isOfficer} onClose={() => { setModal(null); void reload() }} />}
      {modal?.type === 'authForm' && <AuthFormModal ov={ov} onClose={() => setModal(null)} onCreated={(a: any) => { setModal({ type: 'check', auth: a }) }} reload={reload} />}
      {modal?.type === 'check' && <CheckModal auth={modal.auth} onClose={() => setModal(null)} onIssued={(no: string) => { setModal({ type: 'doc', no }); void reload() }} />}
      {modal?.type === 'revoke' && <RevokeModal auth={modal.auth} onClose={() => setModal(null)} onDone={async () => { setModal(null); await reload() }} />}
      {modal?.type === 'report' && <ReportModal report={report} onClose={() => setModal(null)} />}
    </>
  )
}

// --------------------------------------------------------------------------- //
// 授权与摘要
// --------------------------------------------------------------------------- //
function AuthTab({ ov, isLegal, setModal, reload }: { ov: any; isLegal: boolean; setModal: (m: any) => void; reload: () => Promise<void> }) {
  return (
    <div className="ex-stack">
      <div className="panel">
        <div className="panel-title">
          法务逐条授权与批准摘要
          {isLegal
            ? <Button size="sm" variant="primary" onClick={() => setModal({ type: 'authForm' })}>＋ 新建授权（指定顾问/用途/范围/有效期/逐条条款）</Button>
            : <Badge tone="gray">仅法务可创建/撤销授权；当前角色只读</Badge>}
        </div>
        <div className="ex-sum-list">
          {(ov.summaries || []).map((s: any) => (
            <div key={s.id} className="ex-summary-card">
              <div className="ex-sum-head"><Badge tone="purple"><span className="mono">{s.code} v{s.version}</span></Badge><b>{s.title}</b>
                <span className="muted">来源：原第{ov.clauses?.find((c: any) => c.id === s.source_clause_id)?.position + 1 || '?'}条《{ov.clauses?.find((c: any) => c.id === s.source_clause_id)?.title}》（不随文书披露）</span>
              </div>
              <p>{s.approved_text}</p>
            </div>
          ))}
        </div>
      </div>

      {(ov.authorizations || []).map((a: any) => (
        <div key={a.id} className="panel ex-auth-card">
          <div className="ex-auth-head">
            <div>
              <span className="mono ex-no">{a.auth_no}</span>
              <StatusBadge status={a.status} />
              <Badge tone={a.scope_tag === 'expanded' ? 'amber' : 'blue'}>{a.scope_tag === 'expanded' ? '变更范围（独立文书号/映射）' : '样例主范围'}</Badge>
              <span className="muted">{fmtTime(a.created_at)} 由 {a.created_by}</span>
            </div>
            <div className="ex-toolbar-left">
              <Button size="sm" variant="secondary" onClick={async () => {
                try { const res = await api.extCheckAuth(a.id); setModal({ type: 'check', auth: { ...a, _check: res } }) }
                catch (e: any) { toast(e.message, 'error') }
              }}>引用检查</Button>
              {a.status === 'approved' && <Button size="sm" variant="primary" onClick={async () => {
                try { const r = await api.extIssueDoc(a.id); toast(`已出具 ${r.doc.doc_no}`, 'success'); setModal({ type: 'doc', no: r.doc.doc_no }); await reload() }
                catch (e: any) { toast(e.message || '出具失败', 'error') }
              }}>出具外审文书</Button>}
              {isLegal && a.status === 'approved' && <Button size="sm" variant="danger" onClick={() => setModal({ type: 'revoke', auth: a })}>撤销授权</Button>}
            </div>
          </div>
          <div className="ex-auth-meta">
            <span><b>接收顾问：</b>{a.consultant_name}（<span className="mono">{a.consultant_id}</span>）</span>
            <span><b>用途：</b>{a.purpose}</span>
            <span><b>有效期：</b>{fmtTime(a.valid_from)} ～ {fmtTime(a.valid_to)}</span>
          </div>
          <div className="ex-scope-chips">{(a.comment_scopes || []).map((s: string) => <Badge key={s} tone="cyan">{SCOPE_LABELS[s] || s}</Badge>)}</div>
          <table className="ex-table ex-grant-table">
            <thead><tr><th>原条号</th><th>稳定 id</th><th>原条款标题（内部可见）</th><th>授权决定</th><th>闭合摘要</th></tr></thead>
            <tbody>
              {[...(a.grants || [])].sort((x, y) => x.original_no - y.original_no).map((g: any) => (
                <tr key={g.id} className={g.decision === 'approved' ? 'ex-grant-ok' : 'ex-grant-deny'}>
                  <td className="mono">第{g.original_no}条</td>
                  <td className="mono">{g.clause_id}</td>
                  <td>{ov.clauses?.find((c: any) => c.id === g.clause_id)?.title || '—'}</td>
                  <td>{g.decision === 'approved' ? <Badge tone="green">批准可读</Badge> : <Badge tone="gray">不授权</Badge>}</td>
                  <td>{g.summary_id ? <Badge tone="purple">{ov.summaries?.find((s: any) => s.id === g.summary_id)?.code || g.summary_id}</Badge> : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {a.status === 'revoked' && <div className="ex-revoked-line">已撤销：{a.revoke_reason}（{fmtTime(a.revoked_at)}）；关联文书：{(a.docs || []).map((d: any) => `${d.doc_no}(${d.status})`).join('、')}</div>}
          {a.docs?.length > 0 && <div className="ex-auth-docs">关联文书：{a.docs.map((d: any, i: number) => (
            <span key={d.id}>{i > 0 && '、'}<button className="link-like mono" onClick={() => setModal({ type: 'doc', no: d.doc_no })}>{d.doc_no}</button></span>
          ))}</div>}
        </div>
      ))}
    </div>
  )
}

// --------------------------------------------------------------------------- //
// 文书列表
// --------------------------------------------------------------------------- //
function DocsTab({ ov, setModal }: { ov: any; setModal: (m: any) => void }) {
  async function dl(d: any, fmt: 'json' | 'txt' | 'docx') {
    try { const blob = await api.extDownloadBlob(d.doc_no, fmt); saveBlob(blob, `${d.doc_no}.${fmt}`) }
    catch (e: any) { toast(e.message, 'error') }
  }
  return (
    <div className="panel">
      <table className="ex-table">
        <thead><tr><th>外审文书号</th><th>授权</th><th>状态</th><th>出具时间</th><th>实际可见片段</th><th>可见文字</th><th>秘密扫描</th><th>意见</th><th>操作</th></tr></thead>
        <tbody>
          {(ov.docs || []).map((d: any) => (
            <tr key={d.id}>
              <td className="mono"><b>{d.doc_no}</b><div className="muted">{d.protocol}</div></td>
              <td className="mono">{d.authorization_id.slice(0, 16)}…</td>
              <td><StatusBadge status={d.status} /></td>
              <td>{fmtTime(d.issued_at)}</td>
              <td>{d.disclosure?.stats?.exported_clause_count} 条 + {d.disclosure?.stats?.exported_summary_count} 摘要</td>
              <td className="mono">{d.disclosure?.stats?.visible_text_chars} 字</td>
              <td>{d.disclosure?.privacy_scan?.clean ? <Badge tone="green">零命中</Badge> : <Badge tone="red">命中</Badge>}</td>
              <td>{d.opinion_count}</td>
              <td>
                <div className="ex-row-actions">
                  <Button size="sm" variant="primary" onClick={() => setModal({ type: 'doc', no: d.doc_no })}>预览/映射</Button>
                  <Button size="sm" variant="secondary" onClick={() => void dl(d, 'json')}>JSON</Button>
                  <Button size="sm" variant="secondary" onClick={() => void dl(d, 'txt')}>TXT</Button>
                  <Button size="sm" variant="secondary" onClick={() => void dl(d, 'docx')}>DOCX</Button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="field-hint">隐私结论以实际导出文件文本/字节对秘密目录的扫描为准；artifact_hash 只证明完整性，不是隐私证明。别名模式不向顾问披露未给条款的数量与位置；内部映射表仅法务/经办可见。</p>
    </div>
  )
}

// --------------------------------------------------------------------------- //
// 意见列表
// --------------------------------------------------------------------------- //
function OpinionsTab({ ov, setModal, isOfficer }: { ov: any; setModal: (m: any) => void; isOfficer: boolean }) {
  const consultantName = (id: string) => ov.consultants?.find((c: any) => c.id === id)?.display_name || id
  return (
    <div className="panel">
      <table className="ex-table">
        <thead><tr><th>序</th><th>文书/回件</th><th>顾问</th><th>外部锚点</th><th>按本次映射还原（内部）</th><th>引用</th><th>漂移</th><th>迟回</th><th>状态/取舍</th><th></th></tr></thead>
        <tbody>
          {(ov.opinions || []).map((o: any) => {
            const r = o.restoration || {}
            const drift = o.drift_live || {}
            return (
              <tr key={o.id} className={o.late_after_scope ? 'ex-late-row' : ''}>
                <td className="mono">{o.seq}</td>
                <td className="mono">{o.doc_no}<div className="muted">{o.return_file?.return_no}</div></td>
                <td>{consultantName(o.consultant_id)}</td>
                <td>{o.anchor_kind === 'clause' ? `外部第${o.external_no}条` : `摘要 ${o.alias_code}`}</td>
                <td>{r.original_clause_id ? <span className="ex-restore">→ 原第{r.original_no}条《{r.original_title}》<span className="mono">/{r.original_clause_id}</span></span> : '—'}</td>
                <td>{r.quote_match ? <Badge tone="green">片段一致</Badge> : <Badge tone="red">不一致</Badge>}</td>
                <td>{drift.changed ? <Badge tone="amber">原文已改·列差异</Badge> : <Badge tone="gray">无漂移</Badge>}</td>
                <td>{o.late_after_scope ? <Badge tone="amber">变范围后迟回</Badge> : '—'}</td>
                <td><StatusBadge status={o.status} />{o.triage_decision && <div className="muted">{o.triage_decision}{o.triage_note ? `：${o.triage_note.slice(0, 24)}` : ''}</div>}</td>
                <td><Button size="sm" variant="primary" onClick={() => setModal({ type: 'opinion', id: o.id })}>对照/采用</Button></td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {!isOfficer && <p className="field-hint">取舍与候选应用由采购经办（officer）执行；法务/批准人可查看全部还原与对照。</p>}
    </div>
  )
}

// --------------------------------------------------------------------------- //
// 事件时间线
// --------------------------------------------------------------------------- //
function EventsTab({ ov }: { ov: any }) {
  const tone: Record<string, string> = {
    ext_doc_issued: 'green', ext_doc_revoked: 'red', ext_authorization_created: 'blue',
    ext_authorization_revoked: 'red', ext_opinion_submitted: 'cyan', ext_anchor_rejected: 'red',
    ext_opinion_triaged: 'amber', ext_candidate_applied: 'green', ext_file_downloaded: 'gray',
    ext_file_imported: 'gray', ext_file_imported_upload: 'gray', ext_summary_approved: 'purple',
    ext_seed_ready: 'gray',
  }
  return (
    <div className="panel ex-events">
      {(ov.events || []).map((e: any) => (
        <div key={e.id} className="ex-event">
          <Badge tone={(tone[e.kind] as any) || 'gray'}>{e.kind.replace('ext_', '')}</Badge>
          <span className="mono ex-event-no">{e.doc_no || '—'}</span>
          <span className="muted">{fmtTime(e.created_at)} · {e.actor_role || 'system'}{e.actor_id ? `/${e.actor_id.slice(0, 18)}` : ''}</span>
          <span className="ex-event-detail">{JSON.stringify(e.detail)}</span>
        </div>
      ))}
    </div>
  )
}

// --------------------------------------------------------------------------- //
// 规定场景与报告入口
// --------------------------------------------------------------------------- //
function DemoTab({ report, setReport, setModal, running, runDemo }: {
  report: any; setReport: (r: any) => void; setModal: (m: any) => void; running: string | null;
  runDemo: (k: 'run' | 'verify') => void
}) {
  const beats = [
    ['隐藏值在元数据/批注/JSON/附件/历史', '种子风险面含 8 个 CANARY 与底价数值；p10 全产物字节扫描零命中、源头阴性对照全部命中'],
    ['同号不同合同', 'M1 外部第3条=原8(ec08)；M2 外部第3条=原6(ec06)；正式合同原第3条=ec03 从未映射；p5/p6 断言'],
    ['循环摘要引用', 'SUM-CYC-A↔B 环被 E_SUMMARY_CYCLE 检出，ec08 列待补授权且不携带原文；p8'],
    ['变范围后迟回', '第二范围独立文书 ER-2026-0002+M2；旧文书迟回意见仍按 M1 还原 ec08 并标记 late_after_scope；p5/p6'],
    ['顾问试改不在授权内条款', '外部第5条 EXT_ANCHOR_UNKNOWN、声称原第3条 EXT_ALIAS_BYPASS、顾问 PATCH 条款 403；p3'],
    ['批准后撤销', '撤销 AUTH-0001/ER-0001 后新意见/新下载 409；披露清单保留；已下载文件不声称收回；ER-0002 不受影响；p9'],
    ['两条意见两次映射还原 + 内部采用一一对应', 'op1→ec08 采纳应用、op2→ec02 漂移对照后修改采纳；对应矩阵 5 行；p2/p7/p11'],
  ]
  return (
    <div className="ex-stack">
      <div className="panel ex-demo-hero">
        <h3>规定演示场景（本地模拟，无需真实邮箱/律师服务）</h3>
        <p className="muted">一键编排会重建确定性样例并真实执行全部动作与核验，输出 70 项检查 + 5 项附加检查（共 75）。</p>
        <div className="ex-toolbar-left">
          <Button variant="primary" disabled={running !== null} onClick={() => void runDemo('run')}>▶ 运行全流程演示</Button>
          <Button variant="secondary" disabled={running !== null} onClick={() => void runDemo('verify')}>🧪 运行自检电池</Button>
          {report && <Button variant="ghost" onClick={() => setModal({ type: 'report' })}>查看最近报告（{report.passed_checks}/{report.total_checks}）</Button>}
        </div>
        {report && (
          <div className={`ex-report-banner ${report.ok ? 'ok' : 'bad'}`}>
            {report.ok ? '✅ 全部检查通过' : '⚠️ 存在失败检查'}：{report.passed_checks}/{report.total_checks}
            {report.leak_scan?.clean !== undefined && <span>　|　导出产物秘密扫描：{report.leak_scan.clean ? '零命中（13 个产物面）' : '有命中'}</span>}
          </div>
        )}
      </div>
      <div className="panel">
        <div className="panel-title">题目规定的七个演示落点与本实现的对应</div>
        <table className="ex-table">
          <thead><tr><th style={{ width: 260 }}>规定场景</th><th>在本系统中的真实执行与证据</th></tr></thead>
          <tbody>{beats.map(([k, v]) => (
            <tr key={k}><td><b>{k}</b></td><td>{v}</td></tr>
          ))}</tbody>
        </table>
        <div style={{ marginTop: 12 }}>
          <Button size="sm" variant="secondary" onClick={() => setReport(null)}>清除报告缓存</Button>
        </div>
      </div>
    </div>
  )
}

// --------------------------------------------------------------------------- //
// 文书预览弹窗（内部：正文 / JSON / 私有映射 / 披露扫描）
// --------------------------------------------------------------------------- //
function DocModal({ docNo, onClose }: { docNo: string; onClose: () => void }) {
  const [detail, setDetail] = useState<any>(null)
  const [tab, setTab] = useState('body')
  useEffect(() => { api.extDoc(docNo).then(setDetail).catch((e) => toast(e.message, 'error')) }, [docNo])
  const d = detail?.doc
  return (
    <Modal open onClose={onClose} wide title={`外审文书 ${docNo}（内部视角：含私有映射）`}
      footer={<Button variant="secondary" onClick={onClose}>关闭</Button>}>
      {!d ? <Spinner label="加载文书…" /> : (
        <>
          <Tabs active={tab} onChange={setTab} tabs={[
            { key: 'body', label: '实际导出正文' },
            { key: 'json', label: 'JSON 规范件' },
            { key: 'map', label: '本次私有映射（严禁外发）' },
            { key: 'scan', label: '披露统计与秘密扫描' },
          ]} />
          {tab === 'body' && <div className="ex-modal-scroll"><ArtifactBody a={d.artifact} /></div>}
          {tab === 'json' && <pre className="ex-json">{JSON.stringify(d.artifact, null, 2)}</pre>}
          {tab === 'map' && (
            <div className="ex-modal-scroll">
              <div className="ex-map-warn">🔒 本映射是本次文书的私有还原依据，只存服务端内部表、只对法务/经办返回；不在导出文件、不在顾问响应中。新范围必须另开文书号与新映射。</div>
              <table className="ex-table">
                <thead><tr><th>外部号</th><th>外部 id</th><th>原条号</th><th>原稳定 id</th><th>原标题</th></tr></thead>
                <tbody>
                  {d.mapping.clauses.map((m: any) => (
                    <tr key={m.external_id}><td className="mono">第{m.external_no}条</td><td className="mono">{m.external_id}</td>
                      <td className="mono">原第{m.original_no}条</td><td className="mono">{m.original_clause_id}</td><td>{m.original_title}</td></tr>
                  ))}
                </tbody>
              </table>
              <h4>摘要别名映射</h4>
              <table className="ex-table">
                <thead><tr><th>摘要别名</th><th>来源原条</th><th>来源 id</th><th>标题</th></tr></thead>
                <tbody>
                  {d.mapping.summaries.map((s: any) => (
                    <tr key={s.alias}><td className="mono">{s.alias}</td><td className="mono">原第{s.source_original_no}条</td><td className="mono">{s.source_clause_id}</td><td>{s.source_title}</td></tr>
                  ))}
                </tbody>
              </table>
              <h4>引用改写记录</h4>
              <pre className="ex-json">{JSON.stringify(d.mapping.reference_rewrites, null, 2)}</pre>
            </div>
          )}
          {tab === 'scan' && (
            <div className="ex-modal-scroll">
              <div className="ex-stat-cards">
                <div className="ex-stat"><div className="ex-stat-v">{d.disclosure.stats.exported_clause_count}</div><div className="ex-stat-l">导出条款片段</div></div>
                <div className="ex-stat"><div className="ex-stat-v">{d.disclosure.stats.exported_summary_count}</div><div className="ex-stat-l">批准摘要</div></div>
                <div className="ex-stat"><div className="ex-stat-v">{d.disclosure.stats.visible_text_chars}</div><div className="ex-stat-l">可见文字（码点）</div></div>
                <div className="ex-stat"><div className="ex-stat-v">{d.disclosure.stats.internal_not_disclosed_count}</div><div className="ex-stat-l">未披露原条款数（仅内部）</div></div>
              </div>
              <h4>秘密目录扫描（实际产物）</h4>
              {d.disclosure.privacy_scan.results.map((r: any) => (
                <div key={r.target} className={`ex-scan-row ${r.clean ? 'ok' : 'bad'}`}>
                  <Badge tone={r.clean ? 'green' : 'red'}>{r.clean ? '零命中' : `${r.hits.length} 命中`}</Badge>
                  <span className="mono">{r.target}</span><span className="muted">{r.bytes} bytes</span>
                </div>
              ))}
              <h4>回读核验</h4>
              <pre className="ex-json">{JSON.stringify(d.disclosure.readback || detail.readback, null, 2)}</pre>
              {d.disclosure.pending?.length > 0 && (
                <>
                  <h4>待补授权条款</h4>
                  <pre className="ex-json">{JSON.stringify(d.disclosure.pending, null, 2)}</pre>
                </>
              )}
            </div>
          )}
        </>
      )}
    </Modal>
  )
}

// --------------------------------------------------------------------------- //
// 意见对照 + 漂移 + 取舍 + 应用候选
// --------------------------------------------------------------------------- //
function OpinionModal({ oid, ov, role, isOfficer, onClose }: { oid: string; ov: any; role: string; isOfficer: boolean; onClose: () => void }) {
  const [data, setData] = useState<any>(null)
  const [decision, setDecision] = useState('adopt')
  const [note, setNote] = useState('')
  const [proposed, setProposed] = useState('')
  const [busy, setBusy] = useState(false)
  const [appliedMsg, setAppliedMsg] = useState('')

  useEffect(() => {
    api.extOpinion(oid).then((r) => {
      const o = r.opinion
      setData(r)
      const cid = o.restoration?.original_clause_id
      const raw = ov.clauses?.find((c: any) => c.id === cid)?.text || ''
      setProposed(o.candidate?.proposed_text || raw)
      setDecision(o.triage_decision || 'adopt')
      setNote(o.triage_note || '')
    }).catch((e) => toast(e.message, 'error'))
  }, [oid]) // eslint-disable-line react-hooks/exhaustive-deps

  const o = data?.opinion
  const drift = o?.drift_live || {}
  const rest = o?.restoration || {}
  const canTriage = isOfficer && o && (o.status === 'submitted' || o.status === 'triaged')
  const canApply = isOfficer && o?.status === 'triaged' && o.candidate?.proposed_text

  async function submitTriage() {
    setBusy(true)
    try {
      const r = await api.extTriage(oid, { decision, note, proposed_text: decision === 'reject' ? undefined : proposed })
      setData({ ...data, opinion: r.opinion })
      toast('取舍已记录并形成内部候选（未直接覆盖正式合同）', 'success')
    } catch (e: any) { toast(e.message, 'error') } finally { setBusy(false) }
  }
  async function applyCandidate() {
    setBusy(true)
    try {
      const r = await api.extApplyCandidate(oid)
      setData({ ...data, opinion: r.opinion })
      setAppliedMsg(`候选已写入正式工作稿（work_revision=${r.work_revision}）；该修改仍受既有审核/批准闸门约束，顾问从未获得写权限。`)
      toast('候选改稿已应用到工作稿', 'success')
    } catch (e: any) { toast(e.message, 'error') } finally { setBusy(false) }
  }

  return (
    <Modal open onClose={onClose} wide title={`顾问意见对照与内部采用 · ${o?.doc_no || ''} #${o?.seq ?? ''}`}
      footer={<Button variant="secondary" onClick={onClose}>关闭</Button>}>
      {!o ? <Spinner label="加载意见…" /> : (
        <div className="ex-modal-scroll ex-opinion-modal">
          <div className="ex-restore-card">
            <div className="ex-restore-flow">
              <span className="ex-anchor-node">{o.anchor_kind === 'clause' ? `外部第${o.external_no}条` : `摘要 ${o.alias_code}`}</span>
              <span className="ex-arrow">按 {o.doc_no} 私有映射还原 →</span>
              <span className="ex-orig-node">原第{rest.original_no}条《{rest.original_title}》<span className="mono">/{rest.original_clause_id}</span></span>
            </div>
            <div className="ex-restore-meta">
              <Badge tone={rest.quote_match ? 'green' : 'red'}>引用片段核验：{rest.quote_match ? '与出具文本一致' : '不一致'}</Badge>
              {o.late_after_scope ? <Badge tone="amber">变范围后迟回（仍归旧文书映射）</Badge> : null}
              <StatusBadge status={o.status} />
              <span className="muted">回件 {o.return_file?.return_no} · {fmtTime(o.created_at)}</span>
            </div>
          </div>

          <h4>顾问回件原文（批注文书）</h4>
          <div className="ex-return-box">
            <div><b>引用：</b><span className="ex-quote">“{o.quote}”</span></div>
            <p><b>意见：</b>{o.content}</p>
            {o.suggested_text && <div><b>顾问建议改文（仅意见）：</b>{o.suggested_text}</div>}
          </div>

          <h4>外审期间原文漂移对照（回件保原意见，差异并列）</h4>
          {drift.changed ? (
            <div className="ex-drift">
              <Badge tone="amber">检出原文变化</Badge>
              <div className="ex-drift-diff"><DiffSegmentsView segments={drift.segments} /></div>
              <details><summary>出具时可见文本</summary><pre className="ex-json ex-text-block">{drift.issued_text}</pre></details>
              <details><summary>当前原文按同一映射重投影</summary><pre className="ex-json ex-text-block">{drift.current_text}</pre></details>
            </div>
          ) : <div className="muted">该条款自出具以来无实质变化（投影口径一致）。</div>}

          <h4>内部经办取舍 → 候选改稿 → 应用</h4>
          {o.status === 'applied' ? (
            <div className="ex-applied-box">
              <Badge tone="green">候选已应用到 {o.applied_clause_id}</Badge>
              <p>{appliedMsg || `应用时间 ${fmtTime(o.applied_at)}，操作人 ${o.applied_by}`}</p>
              <Link className="btn btn-secondary btn-sm" to={`/contract/${CONTRACT_ID}/edit`}>前往条款编辑器查看/继续走审核发送 →</Link>
            </div>
          ) : (
            <>
              {!isOfficer && <div className="ex-map-warn">当前角色为 {role === 'legal' ? '法务' : role === 'approver' ? '业务批准人' : '内部角色'}，取舍与应用由采购经办（officer / 王立业）执行。</div>}
              <div className="ex-triage-row">
                {[['adopt', '采纳'], ['modify', '修改后采纳'], ['reject', '不采纳']].map(([v, label]) => (
                  <label key={v} className={`ex-radio ${decision === v ? 'on' : ''}`}>
                    <input type="radio" name="triage" checked={decision === v} onChange={() => setDecision(v)} disabled={!canTriage} /> {label}
                  </label>
                ))}
              </div>
              <Field label="经办取舍说明（留痕）">
                <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} disabled={!canTriage} placeholder="例如：金额在外审期间已调整，顾问建议与新值不冲突，候选保留变量标记" />
              </Field>
              {decision !== 'reject' && (
                <Field label="候选条款文本（在原合同标记命名空间内的完整文本；顾问建议不会自动覆盖正式合同）">
                  <textarea rows={8} className="ex-candidate-text" value={proposed} onChange={(e) => setProposed(e.target.value)} disabled={!canTriage} />
                </Field>
              )}
              <div className="ex-composer-foot">
                <Button variant="primary" disabled={!canTriage || busy} onClick={() => void submitTriage()}>{busy ? '处理中…' : '提交取舍并生成候选'}</Button>
                {canApply && <Button variant="success" disabled={busy} onClick={() => void applyCandidate()}>应用候选到正式工作稿</Button>}
              </div>
              {o.candidate?.proposed_text && o.status === 'triaged' && (
                <p className="field-hint">候选已生成（{o.candidate.clause_id}）；应用后才会写入工作稿并递增 work_revision。</p>
              )}
            </>
          )}
        </div>
      )}
    </Modal>
  )
}

// --------------------------------------------------------------------------- //
// 法务新建授权弹窗
// --------------------------------------------------------------------------- //
function AuthFormModal({ ov, onClose, onCreated, reload }: { ov: any; onClose: () => void; onCreated: (a: any) => void; reload: () => Promise<void> }) {
  const consultants: any[] = ov.consultants || []
  const summaries: any[] = ov.summaries || []
  const [consultantId, setConsultantId] = useState(consultants[0]?.id || 'acc_counsel_shen')
  const [purpose, setPurpose] = useState('付款与验收专项法律外审')
  const [scopes, setScopes] = useState<string[]>(['payment_nodes', 'acceptance_procedure', 'settlement_linkage', 'misc_provisions'])
  const [validDays, setValidDays] = useState(14)
  const [decisions, setDecisions] = useState<Record<string, string>>(() => {
    const m: Record<string, string> = {}
    ;(ov.clauses || []).forEach((c: any) => { m[c.id] = CANONICAL_APPROVED_NOS.includes(c.position + 1) ? 'approved' : 'denied' })
    return m
  })
  const [floorSummaryId, setFloorSummaryId] = useState(summaries.find((s: any) => s.code === 'SUM-FLOOR-01')?.id || '')
  const [busy, setBusy] = useState(false)
  const [sumForm, setSumForm] = useState<{ open: boolean; code: string; title: string; source: string; text: string }>({ open: false, code: '', title: '', source: 'ec05', text: '' })
  const [extraSummaries, setExtraSummaries] = useState<any[]>([])

  const allSummaries = [...summaries, ...extraSummaries]
  function toggleScope(k: string) { setScopes((xs) => xs.includes(k) ? xs.filter((x) => x !== k) : [...xs, k]) }

  async function createSummary() {
    if (!sumForm.code || !sumForm.text) { toast('摘要别名与批准文本不能为空', 'error'); return }
    try {
      const s = await api.extCreateSummary({ code: sumForm.code, title: sumForm.title || sumForm.code, source_clause_id: sumForm.source, approved_text: sumForm.text })
      setExtraSummaries((xs) => [...xs, s])
      setFloorSummaryId(s.id)
      setSumForm({ open: false, code: '', title: '', source: 'ec05', text: '' })
      toast('摘要已获法务批准并登记（含引用闭合检查）', 'success')
      await reload()
    } catch (e: any) { toast(e.message, 'error') }
  }

  async function submit() {
    if (!purpose.trim()) { toast('请填写审阅用途', 'error'); return }
    if (scopes.length === 0) { toast('至少选择一个可提意见范围', 'error'); return }
    const grants = (ov.clauses || []).map((c: any) => ({
      clause_id: c.id, decision: decisions[c.id] || 'denied',
      summary_id: c.id === 'ec08' && decisions[c.id] === 'approved' ? floorSummaryId || null : null,
    }))
    if (!grants.some((g: any) => g.decision === 'approved')) { toast('至少批准一个可读条款', 'error'); return }
    setBusy(true)
    try {
      const a = await api.extCreateAuth({ consultant_id: consultantId, purpose, comment_scopes: scopes, valid_days: validDays, grants })
      toast(`授权 ${a.auth_no} 已创建`, 'success')
      await reload()
      onCreated(a)
    } catch (e: any) { toast(e.message || '授权创建失败', 'error') } finally { setBusy(false) }
  }

  return (
    <Modal open onClose={onClose} wide title="法务新建受限外审授权（逐条授权 + 摘要）"
      footer={<><Button variant="ghost" onClick={onClose}>取消</Button><Button variant="primary" disabled={busy} onClick={() => void submit()}>{busy ? '提交中…' : '创建授权并进入引用检查'}</Button></>}>
      <div className="ex-modal-scroll">
        <div className="ex-form-grid">
          <Field label="指定接收顾问">
            <select value={consultantId} onChange={(e) => setConsultantId(e.target.value)}>
              {consultants.map((c) => <option key={c.id} value={c.id}>{c.display_name} · {c.org}（{c.username}）</option>)}
            </select>
          </Field>
          <Field label="有效期（天）">
            <input type="number" min={1} max={90} value={validDays} onChange={(e) => setValidDays(Number(e.target.value))} />
          </Field>
        </div>
        <Field label="审阅用途"><input value={purpose} onChange={(e) => setPurpose(e.target.value)} /></Field>
        <Field label="可提意见范围（法务限定）">
          <div className="ex-scope-checks">
            {Object.entries(SCOPE_LABELS).map(([k, label]) => (
              <label key={k} className={`ex-check ${scopes.includes(k) ? 'on' : ''}`}>
                <input type="checkbox" checked={scopes.includes(k)} onChange={() => toggleScope(k)} /> {label}
              </label>
            ))}
          </div>
        </Field>

        <div className="ex-sum-create">
          <div className="panel-title" style={{ margin: '8px 0' }}>
            引用秘密定义的闭合摘要
            <Button size="sm" variant="secondary" onClick={() => setSumForm((s) => ({ ...s, open: !s.open }))}>{sumForm.open ? '收起' : '＋ 批准新摘要'}</Button>
          </div>
          <Field label="原第8条(ec08)引用原第5条(ec05)时使用的批准摘要">
            <select value={floorSummaryId} onChange={(e) => setFloorSummaryId(e.target.value)}>
              <option value="">（不使用摘要——若引用未闭合，该条将列待补授权）</option>
              {allSummaries.map((s) => <option key={s.id} value={s.id}>{s.code} v{s.version} · {s.title}</option>)}
            </select>
          </Field>
          {sumForm.open && (
            <div className="ex-sum-form">
              <div className="ex-form-grid">
                <Field label="摘要别名 code（外部文书中一致转换）"><input value={sumForm.code} onChange={(e) => setSumForm({ ...sumForm, code: e.target.value })} placeholder="如 SUM-FLOOR-02" /></Field>
                <Field label="摘要标题"><input value={sumForm.title} onChange={(e) => setSumForm({ ...sumForm, title: e.target.value })} placeholder="如 定义摘要二：……" /></Field>
                <Field label="被摘要的原条款"><select value={sumForm.source} onChange={(e) => setSumForm({ ...sumForm, source: e.target.value })}>
                  {(ov.clauses || []).filter((c: any) => (c.position + 1) in { 1: 1, 3: 1, 5: 1, 6: 1, 7: 1, 9: 1 }).map((c: any) => <option key={c.id} value={c.id}>原第{c.position + 1}条《{c.title}》({c.id})</option>)}
                </select></Field>
              </div>
              <Field label="法务批准的必要摘要全文（可使用 ⟦x:别名⟧ 引用其他已批准摘要；循环/断链会被引用检查拦截）">
                <textarea rows={4} value={sumForm.text} onChange={(e) => setSumForm({ ...sumForm, text: e.target.value })} />
              </Field>
              <Button size="sm" variant="success" onClick={() => void createSummary()}>批准并登记摘要</Button>
            </div>
          )}
        </div>

        <div className="panel-title" style={{ margin: '12px 0 6px' }}>逐条授权矩阵（原条号与标题仅内部可见）</div>
        <table className="ex-table ex-grant-table">
          <thead><tr><th>原条号</th><th>标题</th><th>授权决定</th></tr></thead>
          <tbody>
            {(ov.clauses || []).map((c: any) => (
              <tr key={c.id} className={decisions[c.id] === 'approved' ? 'ex-grant-ok' : 'ex-grant-deny'}>
                <td className="mono">第{c.position + 1}条</td>
                <td>{c.title}</td>
                <td>
                  <select value={decisions[c.id]} onChange={(e) => setDecisions((m) => ({ ...m, [c.id]: e.target.value }))}>
                    <option value="approved">批准可读（进入别名文书）</option>
                    <option value="denied">不授权（不披露，别名模式不显示其数量/位置）</option>
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Modal>
  )
}

// --------------------------------------------------------------------------- //
// 引用检查结果弹窗
// --------------------------------------------------------------------------- //
function CheckModal({ auth, onClose, onIssued }: { auth: any; onClose: () => void; onIssued: (no: string) => void }) {
  const [res, setRes] = useState<any>(auth._check || null)
  const [loading, setLoading] = useState(!auth._check)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (auth._check) { setRes(auth._check); setLoading(false); return }
    api.extCheckAuth(auth.id).then(setRes).catch((e) => toast(e.message, 'error')).finally(() => setLoading(false))
  }, [auth.id]) // eslint-disable-line react-hooks/exhaustive-deps

  async function issue() {
    setBusy(true)
    try {
      const r = await api.extIssueDoc(auth.id)
      toast(`已出具 ${r.doc.doc_no}`, 'success')
      onIssued(r.doc.doc_no)
    } catch (e: any) { toast(e.message || '出具被拦截', 'error') } finally { setBusy(false) }
  }

  return (
    <Modal open onClose={onClose} wide title={`引用闭合检查 · ${auth.auth_no}`}
      footer={<><Button variant="ghost" onClick={onClose}>关闭</Button>
        <Button variant="primary" disabled={!res?.can_issue || busy} onClick={() => void issue()}>{busy ? '出具中…' : `通过检查并出具文书${res?.ready?.length ? `（${res.ready.length} 条）` : ''}`}</Button></>}>
      {loading ? <Spinner label="正在做引用/循环/变量闭合检查…" /> : res && (
        <div className="ex-modal-scroll">
          <div className="ex-check-summary">
            <Badge tone={res.can_issue ? 'green' : 'red'}>{res.can_issue ? '可出具' : '不可出具'}</Badge>
            <span>就绪条款 {res.ready?.length}；待补授权 {res.pending?.length}；问题 {res.problems?.length}</span>
          </div>
          {res.ready?.length > 0 && (
            <table className="ex-table"><thead><tr><th>外部号（拟）</th><th>原条</th><th>标题</th></tr></thead>
              <tbody>{res.ready.map((r: any) => <tr key={r.clause_id}><td className="mono">第{r.external_no}条</td><td className="mono">原第{r.original_no}条/{r.clause_id}</td><td>{r.title}</td></tr>)}</tbody></table>
          )}
          {res.pending?.map((p: any) => (
            <div key={p.clause_id} className="ex-problem-card">
              <Badge tone="amber">待补授权</Badge> 原第{p.original_no}条《{p.title}》：{p.reason}
              <ul>{(p.problems || []).map((pp: any, i: number) => <li key={i}><b>[{pp.code}]</b> {pp.message}</li>)}</ul>
            </div>
          ))}
          {res.problems?.length > 0 && <pre className="ex-json">{JSON.stringify(res.problems, null, 2)}</pre>}
          {res.closure?.cycles?.length > 0 && <div className="ex-problem-card"><Badge tone="red">循环摘要</Badge>{JSON.stringify(res.closure.cycles)}</div>}
          {!res.problems?.length && <div className="ex-ok-line">✅ 所有引用均可由获准条款或法务批准摘要闭合，无循环、无未解析别名、无未授权变量值。</div>}
        </div>
      )}
    </Modal>
  )
}

// --------------------------------------------------------------------------- //
// 撤权弹窗
// --------------------------------------------------------------------------- //
function RevokeModal({ auth, onClose, onDone }: { auth: any; onClose: () => void; onDone: () => Promise<void> }) {
  const [reason, setReason] = useState('法务复核：撤销本次受限外审授权，停止新领取与新意见提交。')
  const [busy, setBusy] = useState(false)
  async function confirm() {
    setBusy(true)
    try { await api.extRevokeAuth(auth.id, reason); toast(`已撤销 ${auth.auth_no} 及其文书；历史意见与披露说明保留`, 'success'); await onDone() }
    catch (e: any) { toast(e.message, 'error'); setBusy(false) }
  }
  return (
    <Modal open onClose={onClose} title={`撤销授权 ${auth.auth_no}`}
      footer={<><Button variant="ghost" onClick={onClose}>取消</Button><Button variant="danger" disabled={busy} onClick={() => void confirm()}>{busy ? '处理中…' : '确认撤销（停止新领取/新提交）'}</Button></>}>
      <div className="confirm-message">
        <p>撤销后：指定顾问不能再<b>新领取/下载</b>该文书、不能再提交新意见（409 EXT_DOC_REVOKED）；</p>
        <p>撤销前已合法下载/导入的副本仍按实际披露清单保留，平台<b>不删除已发出文件、不声称能收回副本</b>；旧顾问回件仍归本文书号与映射；若另批范围须用新文书号。</p>
        <Field label="撤销原因（留痕）"><textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
      </div>
    </Modal>
  )
}

// --------------------------------------------------------------------------- //
// 演示报告弹窗
// --------------------------------------------------------------------------- //
function ReportModal({ report, onClose }: { report: any; onClose: () => void }) {
  if (!report) return null
  const [showAll, setShowAll] = useState(false)
  const checks = report.checks || []
  const failed = checks.filter((c: any) => !c.ok)
  return (
    <Modal open onClose={onClose} wide title={`外审全流程报告 · ${report.passed_checks}/${report.total_checks} 通过`}
      footer={<><Button variant="secondary" onClick={() => setShowAll((v) => !v)}>{showAll ? '只看失败/阶段' : `展开全部 ${checks.length} 项检查`}</Button><Button variant="primary" onClick={onClose}>关闭</Button></>}>
      <div className="ex-modal-scroll">
        <div className={`ex-report-banner ${report.ok ? 'ok' : 'bad'}`}>
          {report.ok ? '✅ overall_ok=true：规定场景全部真实执行并核验通过' : `⚠️ ${failed.length} 项失败`}
          <span className="muted">　{report.started_at} → {report.finished_at}</span>
        </div>
        <h4>阶段执行</h4>
        <div className="ex-phase-list">
          {report.phases?.map((p: any) => (
            <div key={p.key} className={`ex-phase ${p.ok ? 'ok' : 'bad'}`}>
              <Badge tone={p.ok ? 'green' : 'red'}>{p.ok ? 'PASS' : 'ERROR'}</Badge>
              <b>{p.title}</b>
              {p.error && <span className="ex-phase-err">{p.error.message}</span>}
            </div>
          ))}
        </div>
        {report.correspondence?.length > 0 && (
          <>
            <h4>原文 / 导出 / 顾问所指 / 内部改稿 一一对应矩阵</h4>
            <table className="ex-table ex-matrix">
              <thead><tr><th>意见</th><th>文书/映射</th><th>外部锚点</th><th>还原原条款</th><th>引用</th><th>迟回</th><th>取舍/应用</th></tr></thead>
              <tbody>
                {report.correspondence.map((c: any) => (
                  <tr key={c.opinion_id}>
                    <td className="mono">#{c.seq}<div className="muted">{c.return_no || ''}</div></td>
                    <td className="mono">{c.doc_no}<div className="muted">{c.mapping}</div></td>
                    <td>{c.anchor_kind === 'clause' ? `第${c.external_no}条` : c.alias}</td>
                    <td>原第{c.restored_original_no}条<br /><span className="mono">{c.restored_clause_id}</span><div className="muted">{c.restored_title}</div></td>
                    <td>{c.quote_match ? <Badge tone="green">一致</Badge> : <Badge tone="red">否</Badge>}</td>
                    <td>{c.late_after_scope ? <Badge tone="amber">迟回</Badge> : '—'}</td>
                    <td>{c.triage || c.status}{c.applied_clause ? <div><Badge tone="green">已应用 {c.applied_clause}</Badge></div> : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
        {report.leak_scan?.targets?.length > 0 && (
          <>
            <h4>实际导出产物秘密扫描（{report.leak_scan.targets.length} 个产物面，命中 {report.leak_scan.total_hits}）</h4>
            <div className="ex-scan-grid">
              {report.leak_scan.targets.map((t: any) => (
                <div key={t.target} className={`ex-scan-row ${t.hits === 0 ? 'ok' : 'bad'}`}>
                  <Badge tone={t.hits === 0 ? 'green' : 'red'}>{t.hits === 0 ? 'clean' : `${t.hits} hits`}</Badge>
                  <span className="mono">{t.target}</span><span className="muted">{t.bytes}B</span>
                </div>
              ))}
            </div>
          </>
        )}
        {(showAll || failed.length > 0) && (
          <>
            <h4>检查明细{showAll ? `（全部 ${checks.length}）` : `（失败 ${failed.length}）`}</h4>
            <div className="ex-check-list">
              {(showAll ? checks : failed).map((c: any, i: number) => (
                <div key={i} className={`ex-check-line ${c.ok ? 'ok' : 'bad'}`}>
                  <span>{c.ok ? '✅' : '❌'}</span><span>{c.name}</span>
                  {!c.ok && <pre className="ex-check-detail">{JSON.stringify(c.detail, null, 2)}</pre>}
                </div>
              ))}
            </div>
          </>
        )}
        <p className="field-hint">{report.privacy_principle}</p>
      </div>
    </Modal>
  )
}

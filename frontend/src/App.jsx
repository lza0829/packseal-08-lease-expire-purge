import React, { useCallback, useEffect, useState } from 'react'

const PAGES = ["装情笺", "暂存匣", "租约簿", "租废簿", "解包阶", "装册本", "文件账", "回滚楔", "装核对", "租废闸"]
const LIST_MAP = {
  求解簿: '求解簿',
  暂存匣: '暂存匣',
  租约簿: '租约簿',
  租废簿: '租废簿',
  解包阶: '解包阶',
  装册本: '装册本',
  文件账: '文件账',
  回滚楔: '回滚楔',
  装核对: null,
  装情笺: null,
  租废闸: null,
}

// 钉死错码与前缀（与后端 lease_void_gate 同源约定；实际条号由后端取号生成）。
const 钉死错码 = '租约过期未清'
const 钉死租废前缀 = '租废-'

function 读错(err) {
  let raw = err?.message || String(err || '')
  if (raw.startsWith('Error: ')) raw = raw.slice(7)
  try {
    const j = JSON.parse(raw)
    const d = j.detail
    if (typeof d === 'string') {
      if (d === 'Not Found') return '接口不存在或路径写错了'
      return d
    }
    if (Array.isArray(d) && d[0]?.msg) return d.map((x) => x.msg).join('；')
    if (j.错码) return String(j.错码)
  } catch (_) { /* 非 JSON */ }
  if (/not found/i.test(raw)) return '接口不存在或路径写错了'
  return raw || '请求失败'
}

async function api(path, opts) {
  const r = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!r.ok) throw new Error(await r.text())
  return r.json()
}

function 回执文案(path, r) {
  if (!r || typeof r !== 'object') return String(r)
  if (r.ok === false) return `未成：${r.错码 || '未知原因'}`
  if (path.includes('清场归零')) return '台面已卸净。装册与文件账归空，08 水位回翻为 0。'
  if (path.includes('求解一撮')) {
    const bag = (r.闭包 || []).join('、')
    return `闭包 ${r.求解号 || ''} 已齐：${bag || '—'}`
  }
  if (path.includes('落入暂存')) return `已入匣 ${(r.行 || []).length} 件。`
  if (path.includes('推进解包')) return `解包阶爬到 ${r.进度 ?? '—'}。`
  if (path.includes('提交装册')) return `已落册入账。楔号 ${r.楔号 || '—'}。`
  if (path.includes('半截提交')) return '已打脏半票，装核对会未齐。'
  if (path.includes('租约注入')) {
    return `短租约 ${r.租约号 || ''} 已挂 ${r.件号 || ''}（世代 ${r.世代 ?? 1}），${r.租期秒 ?? '—'} 秒后到期；到期后点「到期扫废」。`
  }
  if (path.includes('租约扫废')) {
    const s = r.汇总 || {}
    return `扫废同票收口：清成 ${s.清成 || 0} · 幂等已清 ${s.幂等已清 || 0} · 半写补齐 ${s.半写补齐 || 0} · 缺条补条 ${s.缺条补条 || 0} · 未到期 ${s.未到期 || 0}。`
  }
  if (path.includes('租废清残')) return '半写残态已清残：半截租废拉起后不假日活。'
  return '操作完成。'
}

// 活废徽：只认服务端同源态（暂存匣主写）。在/活→绿「活」；废→红「废」；
// 任何未知值给中性「?」——禁止把废件画成活。
function 活废徽({ 态, 活废态 }) {
  const v = 活废态 ?? (态 === '在' ? '活' : 态 === '废' ? '废' : '?')
  const cls = v === '活' ? '徽 live' : v === '废' ? '徽 dead' : '徽 unknown'
  const 文 = v === '活' ? '活' : v === '废' ? '废' : '未知'
  return <span className={cls} aria-label={`活废态：${文}`}>{文}</span>
}

function 闸判标({ 判, 错码 }) {
  const red = !!错码
  return <span className={`判 ${red ? 'bad' : 'ok'}`}>{判 || '—'}</span>
}

// 装核对件列：件号 / 租废条有无 / 租约号 / 活废态 同屏，租约号与租废号并排。
function 件核表({ 件列, 空文 = '暂无租约核对行。先入匣并注入短租约。' }) {
  if (!件列 || !件列.length) return <p className="empty">{空文}</p>
  return (
    <div className="table-wrap">
      <table className="件核">
        <thead>
          <tr>
            <th>件号</th>
            <th>包号</th>
            <th>租约号</th>
            <th>租废条有无</th>
            <th>租废条号</th>
            <th>活废态</th>
            <th>闸判</th>
          </tr>
        </thead>
        <tbody>
          {件列.map((r) => (
            <tr key={r.件号} className={r.活废态 === '废' ? 'row-dead' : ''}>
              <td className="mono">{r.件号}</td>
              <td>{r.包号 || '—'}</td>
              <td className="mono">{r.租约号 || '—'}</td>
              <td>
                <span className={`条态 ${r.租废条有无 === '有' ? 'has' : r.租约号 ? 'none' : 'na'}`}>
                  {r.租废条有无}
                </span>
              </td>
              <td className="mono">{r.条号 || '—'}</td>
              <td><活废徽 活废态={r.活废态} 态={r.匣态} /></td>
              <td><闸判标 判={r.闸判} 错码={r.错码} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function 闸横幅({ 闸 }) {
  if (!闸) return null
  const red = 闸.闸位 === '红'
  const 首违 = (闸.违规 || [])[0]
  return (
    <div className={`attest ${red ? 'bad' : 'ok'}`}>
      <b>{red ? '租废闸：红（失败闭）' : '租废闸：通过'}</b>
      <span>
        {red
          ? <>钉死错码 <code>{闸.错码 || 钉死错码}</code>{首违 ? `：件 ${首违.件号} · 租约 ${首违.租约号}` : ''} —— 到期仍活无条即错，必须扫废清件。</>
          : '到期件已同票钉废并持租废条（件号 / 租约号 / 条号三核一致）；未到期件保持活。'}
      </span>
    </div>
  )
}

export default function App() {
  const [page, setPage] = useState('装情笺')
  const [概, set概] = useState(null)
  const [rows, setRows] = useState([])
  const [核, set核] = useState(null)
  const [闸, set闸] = useState(null)
  const [msg, setMsg] = useState('')
  const [bad, setBad] = useState(false)
  const [busy, setBusy] = useState(false)

  const refresh = useCallback(async () => {
    const g = await api('/api/情概况')
    set概(g)
    if (page === '装核对') {
      set核(await api('/api/装核对'))
      set闸(null)
      setRows([])
    } else if (page === '租废闸') {
      set闸(await api('/api/租约核对'))
      set核(null)
      setRows([])
    } else if (page === '装情笺') {
      set闸(await api('/api/租约核对'))
      set核(null)
      setRows([])
    } else if (page === '暂存匣') {
      // 暂存匣是活废态唯一主写通道；列表同时按件合并闸核的租约号/租废条，
      // 让暂存匣面也直接露出租废条（与装情笺件徽、装核对件列同源）。
      const [rs, g] = await Promise.all([
        api('/api/列表/暂存匣'),
        api('/api/租约核对'),
      ])
      const by = new Map((g.件列 || []).map((r) => [r.件号, r]))
      setRows(rs.map((r) => {
        const gq = by.get(r.件号)
        return gq
          ? { ...r, 租约号: gq.租约号 || '—', 租废条有无: gq.租废条有无, 租废条号: gq.条号 || '—' }
          : { ...r, 租约号: '—', 租废条有无: '无', 租废条号: '—' }
      }))
      set闸(g)
      set核(null)
    } else if (LIST_MAP[page]) {
      setRows(await api('/api/列表/' + LIST_MAP[page]))
      set核(null)
      set闸(null)
    } else {
      setRows([])
      set核(null)
      set闸(null)
    }
  }, [page])

  useEffect(() => {
    refresh()
      .then(() => { setBad(false) })
      .catch((e) => { setBad(true); setMsg(读错(e)) })
  }, [refresh])

  async function act(path, body) {
    setMsg('')
    setBad(false)
    setBusy(true)
    try {
      const r = await api(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined })
      setMsg(回执文案(path, r))
      await refresh()
    } catch (e) {
      setBad(true)
      setMsg(读错(e))
    } finally {
      setBusy(false)
    }
  }

  const cols = rows[0] ? Object.keys(rows[0]) : []
  // 通用列表里，暂存匣的「态」列也用活废徽渲染，废件绝不画活。
  const 是态列 = (c) => c === '态'

  return (
    <div className="shell">
      <header className="mast">
        <div className="brand">
          <h1>装封</h1>
          <p>求解闭包 → 暂存解包 → 装册与文件账同票 · 08 租约到期必清件、租废条可核</p>
        </div>
        <nav className="rail" aria-label="装封导航">
          {PAGES.map((p) => (
            <button
              key={p}
              type="button"
              className={page === p ? 'on' : ''}
              onClick={() => setPage(p)}
            >
              {p}
            </button>
          ))}
        </nav>
      </header>

      <div className="layout">
        <aside className="meters" aria-label="装情概览">
          <div><em>{概?.求解齐 ?? '—'}</em><span>求解齐</span></div>
          <div><em>{概?.暂存在 ?? '—'}</em><span>暂存在（活）</span></div>
          <div><em>{概?.装册活 ?? '—'}</em><span>装册活</span></div>
          <div className={概?.半截脏 ? 'danger' : ''}>
            <em>{概?.半截脏 ? '脏' : '净'}</em>
            <span>半截票</span>
          </div>
          <div className="lease-meter">
            <em>{概?.租废条 ?? '—'}</em><span>租废条</span>
          </div>
        </aside>

        <main className="stage">
          {page === '装情笺' && (
            <section>
              <header className="stage-head">
                <h2>装情笺</h2>
                <p className="hint">闭包齐后入匣，再爬解包阶，最后落册；打脏半票会让装核对未齐。08 租约到期扫废与废件同票，件徽与暂存匣同源。</p>
              </header>
              <div className="ops">
                <button type="button" className="op" disabled={busy} onClick={() => act('/api/清场归零')}>
                  <span className="op-k">01</span>
                  <span className="op-t">卸净台面</span>
                </button>
                <button type="button" className="op" disabled={busy} onClick={() => act('/api/求解一撮', { 目标包: '包甲' })}>
                  <span className="op-k">02</span>
                  <span className="op-t">闭包一撮</span>
                </button>
                <button type="button" className="op" disabled={busy} onClick={() => act('/api/落入暂存')}>
                  <span className="op-k">03</span>
                  <span className="op-t">入匣暂存</span>
                </button>
                <button type="button" className="op" disabled={busy} onClick={() => act('/api/推进解包')}>
                  <span className="op-k">04</span>
                  <span className="op-t">爬解包阶</span>
                </button>
                <button type="button" className="op primary" disabled={busy} onClick={() => act('/api/提交装册')}>
                  <span className="op-k">05</span>
                  <span className="op-t">落册入账</span>
                </button>
                <button type="button" className="op risk" disabled={busy} onClick={() => act('/api/半截提交')}>
                  <span className="op-k">!!</span>
                  <span className="op-t">打脏半票</span>
                </button>
                <button type="button" className="op lease" disabled={busy} onClick={() => act('/api/租约注入', { 租期秒: 2 })}>
                  <span className="op-k">08-注</span>
                  <span className="op-t">注入短租约·2秒</span>
                </button>
                <button type="button" className="op lease primary" disabled={busy} onClick={() => act('/api/租约扫废')}>
                  <span className="op-k">08-扫</span>
                  <span className="op-t">到期扫废清件</span>
                </button>
                <button type="button" className="op lease" disabled={busy} onClick={() => act('/api/租废清残')}>
                  <span className="op-k">08-残</span>
                  <span className="op-t">半写清残</span>
                </button>
              </div>

              <div className="board">
                <div className="board-head">
                  <h3>件徽 · 装情笺同源</h3>
                  <p className="hint">活废徽只认暂存匣主写态；租约号与租废条号同屏，废件不画活。</p>
                </div>
                <闸横幅 闸={闸} />
                <件核表 件列={闸?.件列} />
              </div>
            </section>
          )}

          {LIST_MAP[page] && (
            <section>
              <header className="stage-head"><h2>{page}</h2>
                {page === '租废簿' && <p className="hint">租废条凭证账：条号前缀「租废」，按（件号, 租约号）持条；它不是第二套活废态。</p>}
                {page === '租约簿' && <p className="hint">下载租约世代账：租约号前缀「租约」，记到期钟与世代。</p>}
                {page === '暂存匣' && <p className="hint">活废态唯一权威通道：态=在 为活，扫废同票钉为 废；本表并出每件最新租约号与租废条号，与装情笺件徽同源。</p>}
              </header>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr>
                  </thead>
                  <tbody>
                    {rows.map((r, i) => (
                      <tr key={i}>
                        {cols.map((c) => (
                          <td key={c} className={c.includes('号') ? 'mono' : undefined}>
                            {是态列(c) && (r[c] === '在' || r[c] === '废')
                              ? <活废徽 态={r[c]} />
                              : String(r[c] ?? '')}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!rows.length && <p className="empty">暂无行。</p>}
              </div>
            </section>
          )}

          {page === '装核对' && 核 && (
            <section>
              <header className="stage-head">
                <h2>装核对</h2>
                <p className="hint">逐件列：件号、租废条有无、租约号、活废态；暂存匣主写，装情笺件徽同源，装册本旁听。</p>
              </header>
              <div className={`attest ${核.核对位 === '通过' ? 'ok' : 'bad'}`}>
                <b>{核.核对位}</b>
                <span>求解齐 {核.求解齐} · 暂存在 {核.暂存在} · 装册活 {核.装册活} · 文件挂 {核.文件挂} · 半截脏 {核.半截脏 ? '是' : '否'}</span>
                <span>08 租废闸：<b>{核.租废闸位 ?? '—'}</b>{核.点验08水位 ? ` · 点验08水位 ${核.点验08水位}` : ''}</span>
              </div>
              <div className="board">
                <div className="board-head"><h3>件核明细</h3></div>
                <件核表 件列={核.件列} />
              </div>
            </section>
          )}

          {page === '租废闸' && (
            <section>
              <header className="stage-head">
                <h2>租废闸 · 08 下载租约过期清</h2>
                <p className="hint">租约到期必清件：扫废与废件同票齐成齐败；无条仍活即错，错码钉死「{钉死错码}」；租废条号前缀「{钉死租废前缀}NNNN」。双线程对撞失败闭，邻件票抬不进本件，半写清残禁假活。</p>
              </header>
              <div className="ops ops-lease">
                <button type="button" className="op lease" disabled={busy} onClick={() => act('/api/租约注入', { 租期秒: 1 })}>
                  <span className="op-k">注入</span>
                  <span className="op-t">注入短租约·1秒</span>
                </button>
                <button type="button" className="op lease primary" disabled={busy} onClick={() => act('/api/租约扫废')}>
                  <span className="op-k">扫废</span>
                  <span className="op-t">等到废后扫废</span>
                </button>
                <button type="button" className="op lease risk" disabled={busy} onClick={() => act('/api/租废清残')}>
                  <span className="op-k">清残</span>
                  <span className="op-t">半写清残</span>
                </button>
                <button type="button" className="op" disabled={busy} onClick={() => refresh()}>
                  <span className="op-k">刷新</span>
                  <span className="op-t">重拉件核</span>
                </button>
              </div>
              <div className="board">
                <闸横幅 闸={闸} />
                <件核表 件列={闸?.件列} />
              </div>
              <p className="hint drill">工程演练：<code>python3 scripts/租约扫废对撞.py</code>（真双线程）、<code>python3 scripts/租废条半写.py</code>（半写注入+子进程拉起核验）。</p>
            </section>
          )}

          {msg && <p className={`toast ${bad ? 'err' : ''}`}>{msg}</p>}
        </main>
      </div>
    </div>
  )
}

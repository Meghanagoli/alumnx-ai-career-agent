import { useCallback, useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, count, label, number, RATINGS, rupees } from './api'
import Text from './Text'

const BAR = '#1c7a6c'
const MOOD = { happy: '#0aac23', neutral: '#8a8a8a', not_happy: '#dc3c3d' }
const SOURCE = { human: 'Human Provided', ai: 'AI Evaluated' }
const PAGE = 20
const tick = { fontSize: 12, fill: '#586864' }
const date = (value) => new Date(value).toLocaleString([], { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })

function Card({ title, note, children, className = '' }) {
  return (
    <section className={`min-w-0 rounded-3xl border border-line bg-white p-6 ${className}`}>
      <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
      {note && <p className="mt-0.5 text-sm text-muted">{note}</p>}
      <div className="mt-4">{children}</div>
    </section>
  )
}

function Table({ head, rows, onRow }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead><tr className="border-b border-line text-muted">{head.map((h, i) => <th key={h} className={`px-2 py-2 font-medium ${i ? 'text-right' : ''}`}>{h}</th>)}</tr></thead>
        <tbody>
          {rows.map((cells, r) => (
            <tr key={r} className="border-b border-line/60 last:border-0">
              {cells.map((cell, i) => (
                <td key={i} className={`px-2 py-2 ${i ? 'whitespace-nowrap text-right tabular-nums' : ''}`}>
                  {i === 0 && onRow ? <button onClick={() => onRow(r)} className="max-w-xs truncate text-left text-brand underline">{cell}</button> : cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Mood({ value, source }) {
  if (!value) return <span className="text-muted">Not evaluated</span>
  const { Icon, label: name } = RATINGS[value]
  return <span><Icon size={15} color={MOOD[value]} className="mr-1 inline align-[-2px]" aria-hidden="true" />{name}{source && <span className="text-muted"> ({SOURCE[source]})</span>}</span>
}

function Distribution({ data }) {
  const counts = Object.fromEntries(data.map((d) => [d.sentiment, d.count]))
  const total = data.reduce((sum, d) => sum + d.count, 0)
  if (!total) return <p className="text-sm text-muted">Nothing here yet.</p>
  return (
    <ul className="space-y-3">
      {Object.entries(RATINGS).map(([key, { label: name, Icon }]) => {
        const amount = counts[key] ?? 0
        const share = Math.round((100 * amount) / total)
        return (
          <li key={key} title={`${name}: ${amount} of ${total} (${share}%)`}>
            <div className="flex justify-between text-sm"><span className="flex items-center gap-1.5"><Icon size={17} color={MOOD[key]} aria-hidden="true" />{name}</span><span className="tabular-nums">{number(amount)} <span className="text-muted">({share}%)</span></span></div>
            <div className="mt-1 h-2.5 bg-canvas"><div className="h-full rounded-r" style={{ width: `${share}%`, background: MOOD[key] }} /></div>
          </li>
        )
      })}
    </ul>
  )
}

function Daily({ data, field, format }) {
  return (
    <ResponsiveContainer width="100%" height={200}>
      <BarChart data={data} margin={{ left: 0, right: 8, top: 8 }}>
        <CartesianGrid vertical={false} stroke="#e1e8e6" />
        <XAxis dataKey="day" tickFormatter={(d) => new Date(`${d}T00:00`).toLocaleDateString([], { day: 'numeric', month: 'short' })} tick={tick} tickLine={false} axisLine={{ stroke: '#cfd9d6' }} />
        <YAxis tick={tick} tickLine={false} axisLine={false} tickFormatter={format} width={64} />
        <Tooltip cursor={{ fill: '#f4f7f6' }} formatter={(v) => [format(v), field === 'tokens' ? 'Tokens' : 'Cost']} />
        <Bar dataKey={field} fill={BAR} maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  )
}

function Conversation({ id, onBack }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { api(`/analytics/conversations/${id}`).then(setData).catch((e) => setError(e.message)) }, [id])
  const cost = (queryId) => data.calls.filter((c) => c.query_id === queryId && c.kind === 'gemini')
    .reduce((sum, c) => ({ input: sum.input + c.input_tokens, output: sum.output + c.output_tokens, inr: sum.inr + c.cost_inr }), { input: 0, output: 0, inr: 0 })
  const question = (queryId) => { const n = data.messages.filter((m) => m.role === 'user').findIndex((m) => m.query_id === queryId); return n < 0 ? '–' : n + 1 }
  return (
    <>
      <button onClick={onBack} className="text-sm text-brand underline">Back to dashboard</button>
      {error && <p role="alert" className="text-red-800">{error}</p>}
      {data && (
        <>
          <Card title={data.title} note={`${number(data.usage.input_tokens)} input + ${number(data.usage.output_tokens)} output tokens · ${rupees(data.usage.cost_inr)} in total`}>
            <ul className="space-y-3">
              {data.messages.map((m) => {
                const used = cost(m.query_id)
                return (
                  <li key={m.id} className={`rounded-2xl p-4 text-sm ${m.role === 'user' ? 'bg-mint' : 'bg-canvas'}`}>
                    <p className="text-xs text-muted">
                      {m.role === 'user' ? 'User' : 'Agent'} · {date(m.created_at)}
                      {m.role === 'user' ? ` · ${label(m.category)}` : ` · ${number(used.input)} in + ${number(used.output)} out tokens · ${rupees(used.inr)}`}
                    </p>
                    <div className="mt-1"><Text value={m.content} /></div>
                    {m.rating && <p className="mt-2 text-xs"><b>Human Provided:</b> <Mood value={m.rating} /></p>}
                  </li>
                )
              })}
            </ul>
            {data.ai_sentiment && (
              <p className="mt-4 text-sm"><b>AI Evaluated:</b> <Mood value={data.ai_sentiment.sentiment} />. {data.ai_sentiment.reason}
                {data.messages.some((m) => m.rating) && ' (Not counted, because the user gave a rating.)'}</p>
            )}
          </Card>
          <Card title="Steps" note="Every Gemini call, search and jobs portal call in this chat, with the question it belongs to">
            <Table head={['Step', 'Question', 'Input', 'Output', 'Cost', 'Time', 'Result']} rows={data.calls.map((c) => [
              label(c.stage), question(c.query_id), number(c.input_tokens), number(c.output_tokens), c.kind === 'gemini' ? rupees(c.cost_inr) : '–', `${number(c.latency_ms)} ms`, c.ok ? 'OK' : 'Failed'])} />
          </Card>
        </>
      )}
    </>
  )
}

export default function Dashboard() {
  const [data, setData] = useState(null)
  const [list, setList] = useState([])
  const [more, setMore] = useState(false)
  const [selected, setSelected] = useState(null)
  const [status, setStatus] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    const [overview, conversations] = await Promise.all([api('/analytics/overview'), api(`/analytics/conversations?limit=${PAGE}`)])
    setData(overview); setList(conversations); setMore(conversations.length === PAGE)
  }, [])
  useEffect(() => { load().catch((e) => setStatus(e.message)) }, [load])

  async function run(action) {
    setBusy(true); setStatus('')
    try { await action() } catch (e) { setStatus(e.message) } finally { setBusy(false) }
  }
  const refresh = () => run(async () => {
    const result = await api('/analytics/refresh', { method: 'POST' })
    await load()
    setStatus(`${count(result.evaluated, 'chat')} evaluated by AI.` + (result.remaining > 0 ? ` ${result.remaining} left. Refresh again to continue.` : ''))
  })
  const loadMore = () => run(async () => {
    const next = await api(`/analytics/conversations?limit=${PAGE}&offset=${list.length}`)
    setList([...list, ...next]); setMore(next.length === PAGE)
  })

  const totals = data && [
    ['Chats', number(data.totals.conversations), count(data.totals.users, 'user')],
    ['Questions', number(data.totals.questions), `${number(data.totals.unanswered)} not in the Knowledge Base`],
    ['Tokens', number(data.totals.input_tokens + data.totals.output_tokens), `${number(data.totals.input_tokens)} in, ${number(data.totals.output_tokens)} out`],
    ['Gemini cost', rupees(data.totals.cost_inr), `$${data.totals.cost_usd.toFixed(4)}`],
  ]

  return (
    <main className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto max-w-6xl space-y-5 p-4 sm:p-6">
        {selected ? <Conversation id={selected} onBack={() => setSelected(null)} /> : (
          <>
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="mr-auto text-2xl font-semibold tracking-tight">Dashboard</h1>
              <p role="status" className="text-sm text-muted">{busy ? 'Working…' : status}</p>
              <button onClick={refresh} disabled={busy} className="rounded-full bg-brand px-5 py-2 text-sm font-medium text-white hover:bg-brand-dark disabled:opacity-60">Refresh</button>
            </div>
            {data && (
              <>
                <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                  {totals.map(([name, value, note]) => (
                    <div key={name} className="rounded-3xl border border-line bg-white p-5">
                      <dt className="text-sm text-muted">{name}</dt>
                      <dd className="mt-1 font-display text-3xl font-semibold tracking-tight">{value}</dd>
                      <dd className="mt-0.5 text-xs text-muted">{note}</dd>
                    </div>
                  ))}
                </dl>
                <div className="grid gap-5 lg:grid-cols-2">
                  <Card title="Satisfaction: Human Provided" note="Replies that users rated themselves"><Distribution data={data.human_feedback} /></Card>
                  <Card title="Sentiment: AI Evaluated" note="Chats without a rating, judged by Gemini on refresh"><Distribution data={data.ai_sentiment} /></Card>
                  <Card title="Question categories" note="Number of questions" className="lg:col-span-2">
                    <ResponsiveContainer width="100%" height={Math.max(80, data.categories.length * 36)}>
                      <BarChart layout="vertical" data={data.categories.map((c) => ({ ...c, name: label(c.category) }))} margin={{ right: 40 }}>
                        <XAxis type="number" hide /><YAxis type="category" dataKey="name" width={140} tick={tick} tickLine={false} axisLine={false} />
                        <Tooltip cursor={{ fill: '#f4f7f6' }} formatter={(v) => [number(v), 'Questions']} />
                        <Bar dataKey="count" fill={BAR} barSize={18} radius={[0, 4, 4, 0]} isAnimationActive={false}><LabelList dataKey="count" position="right" fill="#14211f" fontSize={12} /></Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </Card>
                  <Card title="Tokens per day" note="Last 14 days"><Daily data={data.daily} field="tokens" format={number} /></Card>
                  <Card title="Cost per day" note="Last 14 days"><Daily data={data.daily} field="cost_inr" format={rupees} /></Card>
                </div>
                <Card title="Tokens and cost by step" note="Embedding tokens are estimated, because Gemini does not report them.">
                  <Table head={['Step', 'Calls', 'Input', 'Output', 'Cost']} rows={data.stages.map((s) => [label(s.stage), number(s.calls), number(s.input_tokens), number(s.output_tokens), rupees(s.cost_inr)])} />
                  <p className="mt-4 text-sm text-muted">
                    Average Gemini response {number(data.health.avg_gemini_ms)} ms · {count(data.health.cache_hits, 'answer')} from cache · {number(data.health.blocked)} blocked by limits · {count(data.health.errors, 'error')}
                  </p>
                </Card>
                <Card title="Chats" note="Open one to see its messages, cost and steps">
                  <Table head={['Chat', 'Questions', 'Tokens', 'Cost', 'Satisfaction', 'Last active']} onRow={(r) => setSelected(list[r].id)}
                    rows={list.map((c) => [c.title, number(c.questions), number(c.tokens), rupees(c.cost_inr), <Mood value={c.sentiment} source={c.source} />, date(c.updated_at)])} />
                  {more && <button onClick={loadMore} disabled={busy} className="mt-3 text-sm text-brand underline">Show more</button>}
                </Card>
              </>
            )}
          </>
        )}
      </div>
    </main>
  )
}

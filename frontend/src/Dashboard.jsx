import { useCallback, useEffect, useRef, useState } from 'react'
import { CircleHelp, IndianRupee, Layers, MessagesSquare, RefreshCw } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, Cell, LabelList, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, count, label, number, RATINGS, rupees } from './api'
import Text from './Text'

const BAR = '#1c7a6c'
const MOOD = { happy: '#0aac23', neutral: '#8a8a8a', not_happy: '#dc3c3d' }
const SOURCE = { human: 'Human Provided', ai: 'AI Evaluated' }
const PAGE = 20
const PERIODS = [[7, '7 days'], [30, '30 days'], [90, '90 days'], [null, 'All time']]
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

// Phones get one block per row, because a wide table would hide columns.
function Table({ head, rows, onRow }) {
  const first = (cells, r) => (onRow ? <button onClick={() => onRow(r)} className="block max-w-full truncate text-left text-brand underline sm:max-w-xs">{cells[0]}</button> : cells[0])
  return (
    <>
      <ul className="divide-y divide-line sm:hidden">
        {rows.map((cells, r) => (
          <li key={r} className="py-3 text-sm">
            <div className="font-medium">{first(cells, r)}</div>
            <dl className="mt-1.5 grid grid-cols-2 gap-x-4 gap-y-1">
              {cells.slice(1).map((cell, i) => (
                <div key={i} className="flex flex-wrap justify-between gap-x-2"><dt className="text-muted">{head[i + 1]}</dt><dd className="tabular-nums">{cell}</dd></div>
              ))}
            </dl>
          </li>
        ))}
      </ul>
      <table className="w-full text-left text-sm max-sm:hidden">
        <thead><tr className="border-b border-line text-muted">{head.map((h, i) => <th key={h} className={`px-2 py-2 font-medium ${i ? 'text-right' : ''}`}>{h}</th>)}</tr></thead>
        <tbody>
          {rows.map((cells, r) => (
            <tr key={r} className="border-b border-line/60 last:border-0">
              {cells.map((cell, i) => <td key={i} className={`px-2 py-2 ${i ? 'whitespace-nowrap text-right tabular-nums' : ''}`}>{i ? cell : first(cells, r)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

function Loading() {
  return (
    <div role="status" aria-label="Loading" className="animate-pulse space-y-5">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{[1, 2, 3, 4].map((n) => <div key={n} className="h-28 rounded-3xl bg-line/70" />)}</div>
      <div className="grid gap-5 lg:grid-cols-2">{[1, 2].map((n) => <div key={n} className="h-56 rounded-3xl bg-line/70" />)}</div>
      <div className="h-64 rounded-3xl bg-line/70" />
    </div>
  )
}

const spent = (item) => `${number(item.input_tokens)} in + ${number(item.output_tokens)} out tokens · ${rupees(item.cost_inr)}`

function Failed({ item }) {
  return (
    <li className="rounded-2xl border border-red-200 bg-red-50 p-4 text-sm">
      <p className="text-xs text-red-800">No reply · {date(item.created_at)} · {spent(item)}</p>
      <p className="mt-1 break-words">{item.question}</p>
      <p className="mt-1 text-red-800">{item.reason}</p>
    </li>
  )
}

function Mood({ value, source }) {
  if (!value) return <span className="text-muted">Not evaluated</span>
  const { Icon, label: name } = RATINGS[value]
  return <span><Icon size={15} color={MOOD[value]} className="mr-1 inline align-[-2px]" aria-hidden="true" />{name}{source && <span className="text-muted"> ({SOURCE[source]})</span>}</span>
}

// A donut with its exact numbers beside it, so nothing depends on colour alone.
function Mix({ data, unit, empty }) {
  const counts = Object.fromEntries(data.map((d) => [d.sentiment, d.count]))
  const total = data.reduce((sum, d) => sum + d.count, 0)
  if (!total) return <p className="text-sm text-muted">{empty}</p>
  const parts = Object.entries(RATINGS).map(([key, { label: name, Icon }]) => ({ key, name, Icon, value: counts[key] ?? 0, share: Math.round((100 * (counts[key] ?? 0)) / total) }))
  const slices = parts.filter((p) => p.value)
  return (
    <div className="flex flex-wrap items-center justify-center gap-x-6 gap-y-4">
      <div className="relative size-36 shrink-0" role="img" aria-label={parts.map((p) => `${p.name}: ${p.value}`).join(', ')}>
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie data={slices} dataKey="value" nameKey="name" innerRadius="68%" outerRadius="100%" startAngle={90} endAngle={-270}
              stroke="#fff" strokeWidth={slices.length > 1 ? 2 : 0} isAnimationActive={false}>
              {slices.map((p) => <Cell key={p.key} fill={MOOD[p.key]} />)}
            </Pie>
            <Tooltip formatter={(v, name) => [number(v), name]} wrapperStyle={{ zIndex: 1 }} />
          </PieChart>
        </ResponsiveContainer>
        <div className="pointer-events-none absolute inset-0 grid place-content-center text-center">
          <span className="font-display text-3xl font-semibold leading-none">{number(total)}</span>
          <span className="mt-1 text-xs text-muted">{total === 1 ? unit : `${unit}s`}</span>
        </div>
      </div>
      <ul className="min-w-36 flex-1 space-y-2.5 text-sm">
        {parts.map(({ key, name, Icon, value, share }) => (
          <li key={key} className="flex items-center gap-2"><Icon size={18} color={MOOD[key]} aria-hidden="true" />{name}
            <span className="ml-auto tabular-nums">{number(value)} <span className="text-muted">({share}%)</span></span></li>
        ))}
      </ul>
    </div>
  )
}

function Sources({ data }) {
  const total = data.human + data.ai + data.none
  if (!total) return <p className="text-sm text-muted">No chats in this period.</p>
  return (
    <ul className="space-y-4">
      {[[SOURCE.human, data.human], [SOURCE.ai, data.ai], ['Not evaluated yet', data.none]].map(([name, amount]) => (
        <li key={name}>
          <div className="flex justify-between text-sm"><span>{name}</span><span className="tabular-nums">{number(amount)} <span className="text-muted">({Math.round((100 * amount) / total)}%)</span></span></div>
          <div className="mt-1.5 h-2.5 overflow-hidden rounded-r bg-canvas"><div className="h-full rounded-r" style={{ width: `${(100 * amount) / total}%`, background: BAR }} /></div>
        </li>
      ))}
    </ul>
  )
}

function Daily({ data, field, format }) {
  if (!data.length) return <p className="text-sm text-muted">No Gemini use in this period.</p>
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
    .reduce((sum, c) => ({ input_tokens: sum.input_tokens + c.input_tokens, output_tokens: sum.output_tokens + c.output_tokens, cost_inr: sum.cost_inr + c.cost_inr }),
      { input_tokens: 0, output_tokens: 0, cost_inr: 0 })
  // Replies and failed questions in the order they happened. Both use the same question numbers as the steps.
  const items = data ? [...data.messages, ...data.failed.map((f) => ({ ...f, isFailed: true }))].sort((a, b) => new Date(a.created_at) - new Date(b.created_at)) : []
  const numbers = [...new Set(items.map((m) => m.query_id))]
  const question = (queryId) => (numbers.includes(queryId) ? numbers.indexOf(queryId) + 1 : '–')
  return (
    <>
      <button onClick={onBack} className="text-sm text-brand underline">Back to dashboard</button>
      {error && <p role="alert" className="text-red-800">{error}</p>}
      {!data && !error && <Loading />}
      {data && (
        <>
          <Card title={data.title} note={`${number(data.usage.input_tokens)} input + ${number(data.usage.output_tokens)} output tokens · ${rupees(data.usage.cost_inr)} in total`}>
            <ul className="space-y-3">
              {items.map((m) => {
                if (m.isFailed) return <Failed key={m.query_id} item={m} />
                return (
                  <li key={m.id} className={`rounded-2xl p-4 text-sm ${m.role === 'user' ? 'bg-mint' : 'bg-canvas'}`}>
                    <p className="text-xs text-muted">
                      {m.role === 'user' ? `Question ${question(m.query_id)}` : 'Agent'} · {date(m.created_at)}
                      {m.role === 'user' ? ` · ${label(m.category)}` : ` · ${spent(cost(m.query_id))}`}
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
  const [days, setDays] = useState(30)
  const latest = useRef(0)

  const load = useCallback(async () => {
    const turn = ++latest.current
    const period = days ? `days=${days}` : ''
    const [overview, conversations] = await Promise.all([api(`/analytics/overview?${period}`), api(`/analytics/conversations?limit=${PAGE}&${period}`)])
    // If the period was changed again meanwhile, this older result is dropped.
    if (turn !== latest.current) return
    setData(overview); setList(conversations); setMore(conversations.length === PAGE)
  }, [days])
  useEffect(() => { run(load) }, [load])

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
    const next = await api(`/analytics/conversations?limit=${PAGE}&offset=${list.length}${days ? `&days=${days}` : ''}`)
    setList([...list, ...next]); setMore(next.length === PAGE)
  })

  const totals = data && [
    [MessagesSquare, 'Chats', number(data.totals.conversations), count(data.totals.users, 'user')],
    [CircleHelp, 'Questions', number(data.totals.questions), `${number(data.totals.unanswered)} not in the Knowledge Base`],
    [Layers, 'Tokens', number(data.totals.input_tokens + data.totals.output_tokens), `${number(data.totals.input_tokens)} in, ${number(data.totals.output_tokens)} out`],
    [IndianRupee, 'Gemini cost', rupees(data.totals.cost_inr), `$${data.totals.cost_usd.toFixed(4)}`],
  ]

  return (
    <main className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto max-w-6xl space-y-5 p-4 sm:p-6">
        {selected ? <Conversation id={selected} onBack={() => setSelected(null)} /> : (
          <>
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="mr-auto text-2xl font-semibold tracking-tight">Dashboard</h1>
              <p role="status" className="text-sm text-muted">{busy ? 'Working…' : status}</p>
              <div role="group" aria-label="Period" className="flex rounded-full border border-line bg-white p-1 text-sm">
                {PERIODS.map(([value, name]) => (
                  <button key={name} onClick={() => setDays(value)} aria-pressed={days === value}
                    className={`rounded-full px-3 py-1 ${days === value ? 'bg-mint font-medium text-brand-dark' : 'text-muted hover:text-ink'}`}>{name}</button>
                ))}
              </div>
              <button onClick={refresh} disabled={busy} title="Loads the latest data, and lets AI judge new chats that have no rating"
                className="flex items-center gap-2 rounded-full bg-brand px-5 py-2 text-sm font-medium text-white hover:bg-brand-dark disabled:opacity-60"><RefreshCw size={15} aria-hidden="true" />Refresh</button>
            </div>
            {!data && !status && <Loading />}
            {data && (
              <>
                <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                  {totals.map(([Icon, name, value, note]) => (
                    <div key={name} className="rounded-3xl border border-line bg-white p-5">
                      <dt className="flex items-center gap-2 text-sm text-muted"><span className="grid size-8 place-items-center rounded-xl bg-mint text-brand"><Icon size={17} aria-hidden="true" /></span>{name}</dt>
                      <dd className="mt-3 font-display text-3xl font-semibold tracking-tight">{value}</dd>
                      <dd className="mt-0.5 text-xs text-muted">{note}</dd>
                    </div>
                  ))}
                </dl>
                <div className="grid gap-5 lg:grid-cols-3">
                  <Card title="Satisfaction: Human Provided" note="Replies that users rated themselves"><Mix data={data.human_feedback} unit="rating" empty="No ratings in this period." /></Card>
                  <Card title="Sentiment: AI Evaluated" note="Unrated chats, judged on refresh"><Mix data={data.ai_sentiment} unit="chat" empty="Nothing here yet. Press Refresh to judge chats that have no rating." /></Card>
                  <Card title="Feedback source" note="Where each chat's result comes from"><Sources data={data.sources} /></Card>
                </div>
                <div className="grid gap-5 lg:grid-cols-2">
                  <Card title="Tokens per day" note="Input and output together"><Daily data={data.daily} field="tokens" format={number} /></Card>
                  <Card title="Cost per day" note="Estimated Gemini cost"><Daily data={data.daily} field="cost_inr" format={rupees} /></Card>
                  <Card title="Question categories" note="Number of questions">
                    {!data.categories.length && <p className="text-sm text-muted">No questions in this period.</p>}
                    <ResponsiveContainer width="100%" height={data.categories.length * 38}>
                      <BarChart layout="vertical" data={data.categories.map((c) => ({ ...c, name: label(c.category) }))} margin={{ right: 40 }}>
                        <XAxis type="number" hide /><YAxis type="category" dataKey="name" width={140} tick={tick} tickLine={false} axisLine={false} />
                        <Tooltip cursor={{ fill: '#f4f7f6' }} formatter={(v) => [number(v), 'Questions']} />
                        <Bar dataKey="count" fill={BAR} barSize={18} radius={[0, 4, 4, 0]} isAnimationActive={false}><LabelList dataKey="count" position="right" fill="#14211f" fontSize={12} /></Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </Card>
                  <Card title="Tokens and cost by step" note="Embedding tokens are estimated, because Gemini does not report them.">
                    <Table head={['Step', 'Calls', 'Input', 'Output', 'Cost']} rows={data.stages.map((s) => [label(s.stage), number(s.calls), number(s.input_tokens), number(s.output_tokens), rupees(s.cost_inr)])} />
                    <p className="mt-4 text-sm text-muted">
                      Average Gemini response {number(data.health.avg_gemini_ms)} ms · {count(data.health.cache_hits, 'answer')} from cache · {number(data.health.blocked)} blocked by limits · {count(data.health.errors, 'failed call')}
                    </p>
                  </Card>
                </div>
                {data.failed.length > 0 && (
                  <Card title="Questions without a reply" note={`${count(data.health.failed, 'question')} failed in this period. The latest are shown.`}>
                    <ul className="space-y-3">{data.failed.map((f) => <Failed key={f.query_id} item={f} />)}</ul>
                  </Card>
                )}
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

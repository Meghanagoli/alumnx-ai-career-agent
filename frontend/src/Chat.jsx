import { ArrowUp, BookOpen, BriefcaseBusiness, CalendarDays, FileText, Menu, Paperclip, Plus, Trash2, X } from 'lucide-react'
import { Fragment, useCallback, useEffect, useRef, useState } from 'react'
import { api, number, RATINGS, rupees } from './api'
import JobCard from './JobCard'
import Logo from './Logo'
import Text from './Text'

const SUGGESTIONS = [
  ['What programs do you offer?', BookOpen],
  ['When does the next cohort start?', CalendarDays],
  ['Show me Python developer jobs', BriefcaseBusiness],
]
const time = (value) => new Date(value).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })

function day(value) {
  const date = new Date(value)
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(date).setHours(0, 0, 0, 0)) / 86_400_000)
  return days <= 0 ? 'Today' : days === 1 ? 'Yesterday' : date.toLocaleDateString([], { day: 'numeric', month: 'long' })
}

function Message({ message, onRate, ref }) {
  const mine = message.role === 'user'
  const jobs = message.payload?.jobs ?? []
  // "Uploaded resume: cv.pdf", with the user's question on the next line if there is one.
  const uploaded = mine && message.content.startsWith('Uploaded resume: ')
  const [fileName, ...question] = uploaded ? message.content.slice(17).split('\n') : []
  // The numbered list in the content is for the chat history. The cards show the same jobs.
  const text = message.payload?.text ?? (jobs.length ? message.content.replace(/\n1\. [\s\S]*$/, '') : message.content)
  return (
    <li ref={ref} className={`flex scroll-mt-4 animate-rise ${mine ? 'justify-end' : 'justify-start'}`}>
      <div className={`min-w-0 max-w-[90%] rounded-3xl px-4 py-2.5 leading-relaxed shadow-sm shadow-brand/5 sm:max-w-[78%] ${mine ? 'rounded-br-md bg-brand text-white' : 'rounded-bl-md bg-white'}`}>
        {uploaded
          ? <><p className="flex items-center gap-2.5 break-all"><FileText size={20} className="shrink-0" aria-hidden="true" /><span><span className="sr-only">Uploaded resume: </span>{fileName}</span></p>
            {question.length > 0 && <p className="mt-2 whitespace-pre-wrap break-words border-t border-white/20 pt-2">{question.join('\n')}</p>}</>
          : <Text value={text} />}
        {jobs.length > 0 && <ul className="mt-3 space-y-2.5">{jobs.map((job, i) => <Fragment key={i}>{job.heading && <li className={i ? 'pt-3' : ''}>{job.heading}</li>}<JobCard job={job} /></Fragment>)}</ul>}
        {message.payload?.sources?.length > 0 && (
          <p className="mt-2.5 flex items-start gap-1.5 text-xs text-muted"><BookOpen size={13} className="mt-0.5 shrink-0 text-brand" aria-hidden="true" />
            <span>From the Knowledge Base: {message.payload.sources.slice(0, 2).join(' · ')}</span></p>
        )}
        <div className={`mt-1 flex flex-wrap items-center gap-x-1 text-xs ${mine ? 'text-white/80' : 'text-muted'}`}>
          {!mine && message.id && Object.entries(RATINGS).map(([value, { label, Icon }]) => (
            <button key={value} title={label} aria-label={label} aria-pressed={message.rating === value} onClick={() => onRate(message.id, value)}
              className={`grid size-7 place-items-center rounded-full transition-colors ${message.rating === value ? 'bg-brand text-white' : 'hover:bg-mint hover:text-brand'}`}>
              <Icon size={17} aria-hidden="true" />
            </button>
          ))}
          {!mine && message.usage && (
            <span className="ml-1 tabular-nums" title="Gemini tokens and cost for this reply">
              {number(message.usage.input_tokens)} in + {number(message.usage.output_tokens)} out tokens · {rupees(message.usage.cost_inr)}
            </span>
          )}
          <time className="ml-auto pl-3">{time(message.created_at)}</time>
        </div>
      </div>
    </li>
  )
}

function Welcome({ hasResume, onAsk, onUpload }) {
  const option = 'group flex w-full items-center gap-3 rounded-2xl bg-white p-3 text-left text-sm shadow-sm shadow-brand/5 transition hover:-translate-y-0.5 hover:shadow-md hover:shadow-brand/10'
  const badge = 'grid size-9 shrink-0 place-items-center rounded-xl bg-mint text-brand'
  return (
    <div className="mx-auto max-w-lg animate-rise pt-[6vh]">
      <Logo className="size-14" />
      <h2 className="mt-5 text-3xl font-semibold tracking-tight">How can I help?</h2>
      <p className="mt-2 leading-relaxed text-muted">Ask about Alumnx AI Labs, or share your resume and I will find jobs that fit you.</p>
      <p className="mt-1.5 text-sm text-muted">All chats can be read in the dashboard, so please leave out private details.</p>
      <div className="mt-7 grid gap-2.5 sm:grid-cols-2">
        {SUGGESTIONS.map(([text, Icon]) => (
          <button key={text} onClick={() => onAsk(text)} className={option}><span className={badge}><Icon size={18} aria-hidden="true" /></span>{text}</button>
        ))}
        <button onClick={hasResume ? () => onAsk('Find jobs that match my resume') : onUpload} className={option}>
          <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-gold/25 text-ink"><FileText size={18} aria-hidden="true" /></span>
          {hasResume ? 'Find jobs that match my resume' : 'Upload my resume'}
        </button>
      </div>
    </div>
  )
}

export default function Chat({ me }) {
  const [conversations, setConversations] = useState([])
  const [active, setActive] = useState(null)
  const [messages, setMessages] = useState([])
  const [usage, setUsage] = useState(null)
  const [draft, setDraft] = useState('')
  // A chosen resume waits here until the user presses Send, with or without a question.
  const [attached, setAttached] = useState(null)
  const [busy, setBusy] = useState('Opening your last chat…')
  const [error, setError] = useState('')
  const [note, setNote] = useState('')
  const [listOpen, setListOpen] = useState(false)
  const [hasResume, setHasResume] = useState(Boolean(me.resume_updated_at))
  const end = useRef(null)
  const last = useRef(null)
  const pane = useRef(null)
  // True when the user opened this chat from the list, so it continues even after a long gap.
  const continueOld = useRef(false)
  const input = useRef(null)
  const file = useRef(null)

  const loadList = useCallback(() => api('/conversations').then(setConversations).catch((e) => setError(e.message)), [])
  // Like WhatsApp, reopening the app continues the last chat, unless it is too old.
  useEffect(() => {
    let current = true
    api('/conversations').then(async (list) => {
      if (!current) return
      setConversations(list)
      if (!list[0]?.is_open) return
      const data = await api(`/conversations/${list[0].id}`)
      if (current) { setActive(list[0].id); setMessages(data.messages); setUsage(data.conversation_usage) }
    }).catch((e) => current && setError(e.message)).finally(() => current && setBusy(''))
    return () => { current = false }
  }, [])
  useEffect(() => {
    // A long reply, such as job cards, is shown from its start.
    const long = !busy && !error && messages.at(-1)?.role === 'assistant' && last.current?.offsetHeight > pane.current.clientHeight * 0.8
    if (long) last.current.scrollIntoView({ block: 'start' })
    else end.current?.scrollIntoView({ block: 'end' })
  }, [messages, busy, error])

  function startNew() {
    continueOld.current = false
    setAttached(null)
    setActive(null); setMessages([]); setUsage(null); setError(''); setNote(''); setListOpen(false)
    input.current?.focus()
  }

  async function open(id) {
    setListOpen(false); setError(''); setNote(''); setBusy('Opening chat…')
    try {
      const data = await api(`/conversations/${id}`)
      continueOld.current = true
      setActive(id); setMessages(data.messages); setUsage(data.conversation_usage)
    } catch (e) { setError(e.message) } finally { setBusy('') }
  }

  async function removeChat(chat) {
    if (!window.confirm(`Delete the chat "${chat.title}"? This cannot be undone.`)) return
    setError('')
    try {
      await api(`/conversations/${chat.id}`, { method: 'DELETE' })
      setConversations((old) => old.filter((c) => c.id !== chat.id))
      if (chat.id === active) startNew()
    } catch (e) { setError(e.message) }
  }

  // Shows the user's message at once. If the request fails, it is taken back so it can be sent again.
  async function exchange(text, status, request) {
    const mine = { role: 'user', content: text, created_at: new Date().toISOString() }
    setMessages((old) => [...old, mine]); setError(''); setBusy(status)
    try {
      const data = await request()
      const isNew = active && data.conversation_id !== active
      setNote(isNew ? 'It has been a while, so this is a new chat. Your earlier chat is saved in the list.' : '')
      setActive(data.conversation_id)
      setMessages((old) => (isNew ? [mine, data.message] : [...old, data.message]))
      setUsage(data.conversation_usage)
      loadList()
      return true
    } catch (e) {
      setMessages((old) => old.filter((m) => m !== mine)); setError(e.message)
      return false
    } finally { setBusy('') }
  }

  async function send(value) {
    const text = value.trim()
    if ((!text && !attached) || busy) return
    setDraft('')
    if (attached) {
      if (!await sendResume(attached, text)) setDraft(text)
      input.current?.focus()
      return
    }
    const sent = await exchange(text, 'Sending…', () => api('/chat', {
      method: 'POST', json: { message: text, conversation_id: active, continue_old: continueOld.current }, onStatus: setBusy,
    }))
    if (!sent) setDraft(text)
    input.current?.focus()
  }

  function attach(event) {
    const chosen = event.target.files[0]
    event.target.value = ''
    if (!chosen || busy) return
    if (chosen.size > 5 * 1024 * 1024) return setError('Please upload a file smaller than 5 MB.')
    setError(''); setAttached(chosen)
    input.current?.focus()
  }

  async function sendResume(resume, text) {
    const form = new FormData()
    form.append('file', resume)
    form.append('message', text)
    if (active) form.append('conversation_id', active)
    form.append('continue_old', continueOld.current)
    setAttached(null)
    const sent = await exchange(`Uploaded resume: ${resume.name}${text ? `\n${text}` : ''}`, 'Uploading your resume…', () => api('/resume', { method: 'POST', form, onStatus: setBusy }))
    if (sent) setHasResume(true)
    else setAttached(resume)
    return sent
  }

  async function rate(id, rating) {
    const before = messages.find((m) => m.id === id)?.rating
    const show = (value) => setMessages((old) => old.map((m) => (m.id === id ? { ...m, rating: value } : m)))
    show(rating)
    try { await api('/feedback', { method: 'POST', json: { message_id: id, rating } }) } catch (e) { show(before); setError(e.message) }
  }

  async function removeResume() {
    if (!window.confirm('Delete your saved resume profile?')) return
    try { await api('/resume', { method: 'DELETE' }); setHasResume(false) } catch (e) { setError(e.message) }
  }

  return (
    <div className="relative flex h-full">
      {listOpen && <button aria-label="Close chat list" className="absolute inset-0 z-10 bg-ink/40 md:hidden" onClick={() => setListOpen(false)} />}
      <aside className={`${listOpen ? 'flex' : 'hidden'} absolute inset-y-0 left-0 z-20 w-72 flex-col border-r border-line bg-white md:static md:flex`}>
        <div className="flex items-center justify-between px-5 pb-3 pt-5">
          <h2 className="text-xl font-semibold tracking-tight">Chats</h2>
          <button onClick={startNew} disabled={Boolean(busy)} className="flex items-center gap-1 rounded-full bg-mint py-1.5 pl-2.5 pr-3.5 text-sm font-medium text-brand-dark transition-colors hover:bg-brand hover:text-white disabled:opacity-60">
            <Plus size={16} aria-hidden="true" />New chat
          </button>
        </div>
        <nav aria-label="Previous chats" className="min-h-0 flex-1 overflow-y-auto px-2.5 pb-3">
          {conversations.length === 0 && <p className="px-2.5 text-sm text-muted">Your chats will be saved here.</p>}
          {conversations.map((c, i) => (
            <Fragment key={c.id}>
              {(i === 0 || day(c.updated_at) !== day(conversations[i - 1].updated_at)) && <p className="px-2.5 pb-1 pt-3 text-xs text-muted">{day(c.updated_at)}</p>}
              <div className={`group flex items-center rounded-xl pr-1 text-sm transition-colors ${c.id === active ? 'bg-mint font-medium' : 'hover:bg-canvas'}`}>
                <button disabled={Boolean(busy)} onClick={() => open(c.id)} aria-current={c.id === active ? 'true' : undefined}
                  className="flex min-w-0 flex-1 items-baseline gap-2 py-2.5 pl-2.5 pr-1 text-left">
                  <span className="min-w-0 flex-1 truncate">{c.title}</span>
                  <span className="shrink-0 text-xs font-normal text-muted">{time(c.updated_at)}</span>
                </button>
                {/* Appears on hover or keyboard focus. Touch screens have no hover, so it is always shown there. */}
                <button disabled={Boolean(busy)} onClick={() => removeChat(c)} aria-label={`Delete chat: ${c.title}`} title="Delete chat"
                  className="grid size-8 shrink-0 place-items-center rounded-lg text-muted opacity-0 transition hover:bg-white hover:text-red-700 focus-visible:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100">
                  <Trash2 size={15} aria-hidden="true" />
                </button>
              </div>
            </Fragment>
          ))}
        </nav>
        {hasResume && (
          <p className="m-3 flex items-center gap-2 rounded-2xl bg-canvas p-3 text-xs"><FileText size={16} className="text-brand" aria-hidden="true" />Resume profile saved
            <button onClick={removeResume} className="ml-auto text-muted underline hover:text-ink">Delete</button>
          </p>
        )}
      </aside>

      <section className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 border-b border-line bg-white px-4 py-2.5">
          <button onClick={() => setListOpen(true)} aria-label="Open chat list" className="grid size-9 place-items-center rounded-xl hover:bg-canvas md:hidden"><Menu size={20} aria-hidden="true" /></button>
          <div className="min-w-0">
            <p className="font-display font-semibold leading-tight">Alumnx Agent</p>
            <p className="truncate text-xs text-muted">{busy ? 'working on it…' : 'Knowledge and careers'}</p>
          </div>
          {usage && <span className="ml-auto shrink-0 rounded-full bg-canvas px-3 py-1 text-xs tabular-nums text-muted" title={`Gemini tokens for this chat: ${number(usage.input_tokens)} in, ${number(usage.output_tokens)} out`}><span className="max-sm:hidden">This chat: </span>{number(usage.input_tokens + usage.output_tokens)} tokens · {rupees(usage.cost_inr)}</span>}
        </header>
        <div ref={pane} className="doodles min-h-0 flex-1 overflow-y-auto px-3 py-5 sm:px-6">
          {messages.length === 0 && !busy && <Welcome hasResume={hasResume} onAsk={send} onUpload={() => file.current.click()} />}
          {note && <p role="status" className="mx-auto mb-4 w-fit rounded-full bg-white px-4 py-1.5 text-center text-xs text-muted shadow-sm">{note}</p>}
          <ul className="mx-auto max-w-3xl space-y-3" aria-live="polite">
            {messages.map((m, i) => (
              <Fragment key={m.id ?? `new-${i}`}>
                {(i === 0 || day(m.created_at) !== day(messages[i - 1].created_at)) && <li className="mx-auto w-fit rounded-full bg-white/80 px-3 py-1 text-xs text-muted" data-day>{day(m.created_at)}</li>}
                <Message message={m} onRate={rate} ref={i === messages.length - 1 ? last : undefined} />
              </Fragment>
            ))}
          </ul>
          {busy && (
            <p role="status" className="mx-auto mt-3 flex max-w-3xl items-center gap-2.5 text-sm text-muted">
              <span className="flex gap-1 rounded-3xl rounded-bl-md bg-white px-4 py-3.5 shadow-sm" aria-hidden="true">
                {[0, 150, 300].map((delay) => <span key={delay} className="size-1.5 animate-dot rounded-full bg-brand" style={{ animationDelay: `${delay}ms` }} />)}
              </span>
              <span>{busy}</span>
            </p>
          )}
          {error && (
            <p role="alert" className="mx-auto mt-3 flex max-w-3xl items-start gap-2 rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
              <span className="flex-1">{error}</span><button onClick={() => setError('')} aria-label="Close message"><X size={16} aria-hidden="true" /></button>
            </p>
          )}
          <div ref={end} className="h-4" />
        </div>
        <form onSubmit={(e) => { e.preventDefault(); send(draft) }} className="bg-chat px-3 pb-4 sm:px-6">
          <div className="mx-auto max-w-3xl rounded-[1.75rem] border border-line bg-white p-1.5 shadow-lg shadow-brand/5 transition-colors focus-within:border-brand/50">
          {attached && (
            <p className="mb-1 ml-1 mt-0.5 flex w-fit max-w-full items-center gap-2 rounded-2xl bg-mint py-1.5 pl-3 pr-1.5 text-sm text-brand-dark">
              <FileText size={16} className="shrink-0" aria-hidden="true" /><span className="truncate">{attached.name}</span>
              <button type="button" onClick={() => setAttached(null)} aria-label="Remove resume" title="Remove" className="grid size-6 shrink-0 place-items-center rounded-full hover:bg-white"><X size={14} aria-hidden="true" /></button>
            </p>
          )}
          <div className="flex items-end gap-1">
            <input ref={file} type="file" accept=".pdf,.docx,.doc" className="hidden" onChange={attach} aria-label="Resume file" />
            <button type="button" onClick={() => file.current.click()} disabled={Boolean(busy)} title="Upload your resume: PDF or DOCX, up to 5 MB"
              className="flex h-11 shrink-0 items-center gap-1.5 rounded-full px-3.5 text-sm text-muted transition-colors hover:bg-mint hover:text-brand-dark disabled:opacity-50">
              <Paperclip size={18} aria-hidden="true" /><span className="max-sm:sr-only">Resume</span>
            </button>
            <textarea ref={input} rows={1} value={draft} maxLength={1000} onChange={(e) => setDraft(e.target.value)} aria-label="Message" placeholder={attached ? 'Add a question, or just send' : 'Ask about Alumnx or jobs'}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(draft) } }}
              className="field-sizing-content max-h-36 min-h-11 min-w-0 flex-1 resize-none bg-transparent px-2 py-2.5 placeholder:text-muted focus:outline-none" />
            <button disabled={(!draft.trim() && !attached) || Boolean(busy)} aria-label="Send" title="Send"
              className="grid size-11 shrink-0 place-items-center rounded-full bg-brand text-white transition-colors hover:bg-brand-dark disabled:bg-line disabled:text-muted"><ArrowUp size={20} aria-hidden="true" /></button>
          </div>
          </div>
        </form>
      </section>
    </div>
  )
}

import { Frown, Meh, Smile } from 'lucide-react'

const BASE = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '')

// There is no login. This random ID stays in the browser and keeps its chats apart from others.
let visitor
function visitorId() {
  try { visitor ??= localStorage.getItem('visitor_id') } catch { /* Storage is blocked, so the ID lasts until the page is closed. */ }
  if (!visitor) {
    visitor = crypto.randomUUID()
    try { localStorage.setItem('visitor_id', visitor) } catch { /* as above */ }
  }
  return visitor
}

// onStatus: receives short progress texts while the agent works.
export async function api(path, { method = 'GET', json, form, onStatus } = {}) {
  const headers = { 'X-Visitor-Id': visitorId() }
  if (json) headers['Content-Type'] = 'application/json'
  if (onStatus) headers.Accept = 'application/x-ndjson'
  let response
  try {
    response = await fetch(`${BASE}/api${path}`, { method, headers, body: json ? JSON.stringify(json) : form })
  } catch {
    throw new Error('Could not reach the server. Please try again in a minute.')
  }
  if (response.ok && onStatus) return readSteps(response, onStatus)
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : 'Something went wrong. Please try again.')
  return body
}

async function readSteps(response, onStatus) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  try {
    for (;;) {
      const { value, done } = await reader.read()
      buffer += value ?? ''
      const lines = buffer.split('\n')
      buffer = lines.pop()
      for (const line of lines) {
        const step = JSON.parse(line)
        if (step.error) throw Object.assign(new Error(step.error), { shown: true })
        if (step.result) return step.result
        onStatus(step.status)
      }
      if (done) break
    }
  } catch (error) {
    if (error.shown) throw error
  }
  throw new Error('The connection was lost. Please try again.')
}

export const number = (value) => (value ?? 0).toLocaleString('en-IN')
export const rupees = (value) => `₹${(value ?? 0).toFixed(value > 0 && value < 1 ? 3 : 2)}`
export const count = (n, word) => `${number(n)} ${word}${n === 1 ? '' : 's'}`
export const RATINGS = {
  happy: { label: 'Happy', Icon: Smile },
  neutral: { label: 'Neutral', Icon: Meh },
  not_happy: { label: 'Not happy', Icon: Frown },
}
export const label = (category) =>
  ({ general: 'General chat', resume_jobs: 'Jobs from resume', job_search: 'Job search', kb_answer: 'Knowledge Base answer' })[category] ??
  (category || 'other').replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase())

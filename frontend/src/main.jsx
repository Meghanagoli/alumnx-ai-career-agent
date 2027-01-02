import { lazy, StrictMode, Suspense, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ChartNoAxesColumn, MessageCircle } from 'lucide-react'
import { api } from './api'
import Chat from './Chat'
import Logo from './Logo'
import './index.css'

// The dashboard has its own link: /#dashboard
const viewFromLink = () => (window.location.hash === '#dashboard' ? 'dashboard' : 'chat')
const setView = (view) => { window.location.hash = view === 'dashboard' ? 'dashboard' : '' }
const VIEWS = [['chat', 'Chat', MessageCircle], ['dashboard', 'Dashboard', ChartNoAxesColumn]]
const Dashboard = lazy(() => import('./Dashboard'))

function App() {
  const [me, setMe] = useState(null)
  const [view, showView] = useState(viewFromLink)
  const [error, setError] = useState('')
  const [slow, setSlow] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const open = view === 'dashboard'

  useEffect(() => {
    const follow = () => showView(viewFromLink())
    window.addEventListener('hashchange', follow)
    return () => window.removeEventListener('hashchange', follow)
  }, [])

  useEffect(() => {
    setError('')
    let current = true
    const timer = setTimeout(() => setSlow(true), 4000)
    api('/me')
      .then((data) => current && setMe(data))
      .catch((e) => current && setError(e.message))
      .finally(() => { clearTimeout(timer); setSlow(false) })
    return () => { current = false; clearTimeout(timer) }
  }, [attempt])

  if (!me && !open) {
    return (
      <main className="grid h-full content-center justify-items-center gap-5 p-6 text-center">
        <Logo className="size-14 self-end" />
        {error ? (
          <div>
            <p role="alert">{error}</p>
            <button className="mt-4 rounded-full bg-brand px-5 py-2 text-white" onClick={() => setAttempt(attempt + 1)}>Try again</button>
          </div>
        ) : (
          <p className="text-muted">{slow ? 'The server is starting. This can take up to a minute…' : 'Loading…'}</p>
        )}
      </main>
    )
  }

  return (
    <div className="flex h-full flex-col md:flex-row">
      <nav aria-label="Main" className="flex items-center gap-1 border-line bg-white px-3 py-2 max-md:border-b md:w-[4.5rem] md:flex-col md:border-r md:px-0 md:py-4">
        <Logo className="mr-auto size-9 md:mx-auto md:mb-5 md:size-10" />
        <h1 className="sr-only">Alumnx Agent</h1>
        {VIEWS.map(([name, title, Icon]) => (
          <button key={name} aria-label={title} title={title} aria-current={view === name ? 'page' : undefined} onClick={() => setView(name)}
            className={`grid size-11 place-items-center rounded-2xl transition-colors ${view === name ? 'bg-mint text-brand' : 'text-muted hover:bg-canvas hover:text-ink'}`}>
            <Icon size={21} aria-hidden="true" />
          </button>
        ))}
      </nav>
      {me && <div className={`min-h-0 min-w-0 flex-1 ${open ? 'hidden' : ''}`}><Chat me={me} /></div>}
      {open && (
        <Suspense fallback={<p className="p-8 text-muted">Loading dashboard…</p>}><Dashboard /></Suspense>
      )}
    </div>
  )
}

createRoot(document.getElementById('root')).render(<StrictMode><App /></StrictMode>)

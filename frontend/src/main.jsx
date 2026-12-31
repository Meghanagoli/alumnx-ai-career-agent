import { lazy, StrictMode, Suspense, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ChartNoAxesColumn, LogOut, MessageCircle } from 'lucide-react'
import { api } from './api'
import Chat from './Chat'
import Login from './Login'
import Logo from './Logo'
import { supabase } from './supabase'
import './index.css'

const VIEWS = [['chat', 'Chat', MessageCircle], ['dashboard', 'Dashboard', ChartNoAxesColumn]]
const Dashboard = lazy(() => import('./Dashboard'))

function App() {
  const [session, setSession] = useState(undefined)
  const [me, setMe] = useState(null)
  const [view, setView] = useState('chat')
  const [error, setError] = useState('')
  const [slow, setSlow] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [recovering, setRecovering] = useState(false)
  const userId = session?.user.id

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => setSession(data.session))
    const { data } = supabase.auth.onAuthStateChange((event, next) => {
      if (event === 'PASSWORD_RECOVERY') setRecovering(true)
      setSession(next)
    })
    return () => data.subscription.unsubscribe()
  }, [])

  useEffect(() => {
    setMe(null)
    setView('chat')
    setError('')
    if (!userId) return
    let current = true
    const timer = setTimeout(() => setSlow(true), 4000)
    api('/me')
      .then((data) => current && setMe(data))
      .catch((e) => current && setError(e.message))
      .finally(() => { clearTimeout(timer); setSlow(false) })
    return () => { current = false; clearTimeout(timer) }
  }, [userId, attempt])

  if (session === undefined) return null
  if (session && recovering) return <Login key="reset" recovering onRecovered={() => setRecovering(false)} />
  if (!session) return <Login key="login" />
  if (!me) {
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
        {me.is_admin && VIEWS.map(([name, title, Icon]) => (
          <button key={name} aria-label={title} title={title} aria-current={view === name ? 'page' : undefined} onClick={() => setView(name)}
            className={`grid size-11 place-items-center rounded-2xl transition-colors ${view === name ? 'bg-mint text-brand' : 'text-muted hover:bg-canvas hover:text-ink'}`}>
            <Icon size={21} aria-hidden="true" />
          </button>
        ))}
        <button aria-label="Log out" title="Log out" onClick={() => supabase.auth.signOut()}
          className="grid size-11 place-items-center rounded-2xl text-muted transition-colors hover:bg-canvas hover:text-ink md:mt-auto">
          <LogOut size={20} aria-hidden="true" />
        </button>
      </nav>
      <div className={`min-h-0 min-w-0 flex-1 ${view === 'chat' ? '' : 'hidden'}`}><Chat key={userId} me={me} /></div>
      {view === 'dashboard' && (
        <Suspense fallback={<p className="p-8 text-muted">Loading dashboard…</p>}><Dashboard /></Suspense>
      )}
    </div>
  )
}

createRoot(document.getElementById('root')).render(<StrictMode><App /></StrictMode>)

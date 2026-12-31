import { Eye, EyeOff } from 'lucide-react'
import { useState } from 'react'
import Logo from './Logo'
import { supabase } from './supabase'

const MODES = {
  login: { title: 'Welcome back', action: 'Log in' },
  create: { title: 'Create your account', action: 'Create account' },
  forgot: { title: 'Reset your password', action: 'Send reset link' },
  reset: { title: 'Choose a new password', action: 'Save new password' },
}

// recovering: the user came here from the link in a password reset email.
export default function Login({ recovering = false, onRecovered }) {
  const [mode, setMode] = useState(recovering ? 'reset' : 'login')
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [visible, setVisible] = useState(false)
  const newPassword = mode === 'create' || mode === 'reset'

  function change(next) { setMode(next); setNote(''); setVisible(false) }

  async function submit(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const email = form.get('email')?.trim()
    const password = form.get('password')
    setBusy(true)
    setNote('')
    const { data, error } = await {
      login: () => supabase.auth.signInWithPassword({ email, password }),
      create: () => supabase.auth.signUp({ email, password }),
      forgot: () => supabase.auth.resetPasswordForEmail(email, { redirectTo: window.location.origin }),
      reset: () => supabase.auth.updateUser({ password }),
    }[mode]()
    setBusy(false)
    if (error) setNote(error.message)
    else if (mode === 'forgot') setNote('If this email has an account, a reset link is on its way. Please check your inbox and spam folder.')
    else if (mode === 'reset') onRecovered()
    else if (!data.session) setNote('Check your email and open the link to finish creating your account.')
  }

  const field = 'mt-1.5 w-full rounded-xl border border-line bg-canvas px-3.5 py-2.5 font-normal transition-colors focus:border-brand focus:bg-white'
  const link = 'text-sm text-brand hover:underline'
  return (
    <main className="doodles grid h-full place-items-center overflow-y-auto p-4">
      <form onSubmit={submit} className="w-full max-w-sm animate-rise rounded-3xl bg-white p-8 shadow-xl shadow-brand/5">
        <Logo className="size-12" />
        <h1 className="mt-5 text-2xl font-semibold tracking-tight">{MODES[mode].title}</h1>
        <p className="mt-1.5 text-sm leading-relaxed text-muted">
          {mode === 'forgot' ? 'Enter your email and we will send you a link.' : 'Ask about Alumnx AI Labs and find jobs that fit your resume.'}
        </p>
        {mode !== 'reset' && (
          <label className="mt-6 block text-sm font-medium">Email
            <input name="email" type="email" required autoComplete="email" className={field} />
          </label>
        )}
        {mode !== 'forgot' && (
          <div className="mt-4">
            <label htmlFor="password" className="text-sm font-medium">{mode === 'reset' ? 'New password' : 'Password'}</label>
            <div className="relative">
              <input id="password" name="password" type={visible ? 'text' : 'password'} required minLength={newPassword ? 8 : 1} className={`${field} pr-12`}
                autoComplete={newPassword ? 'new-password' : 'current-password'} />
              <button type="button" onClick={() => setVisible(!visible)} aria-label={visible ? 'Hide password' : 'Show password'} title={visible ? 'Hide password' : 'Show password'}
                className="absolute bottom-0.5 right-1 grid size-10 place-items-center rounded-lg text-muted hover:text-ink">
                {visible ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}
              </button>
            </div>
            {mode === 'login' && <button type="button" onClick={() => change('forgot')} className={`${link} mt-2`}>Forgot password?</button>}
          </div>
        )}
        {note && <p role="alert" className="mt-4 rounded-xl bg-canvas p-3 text-sm">{note}</p>}
        <button disabled={busy} className="mt-6 w-full rounded-xl bg-brand py-3 font-medium text-white transition-colors hover:bg-brand-dark disabled:opacity-60">
          {busy ? 'Please wait…' : MODES[mode].action}
        </button>
        {mode !== 'reset' && (
          <button type="button" onClick={() => change(mode === 'login' ? 'create' : 'login')} className={`${link} mt-3 w-full py-1`}>
            {mode === 'login' ? 'Create a new account' : 'Back to log in'}
          </button>
        )}
      </form>
    </main>
  )
}

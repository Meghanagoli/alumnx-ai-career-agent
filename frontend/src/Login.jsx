import { useState } from 'react'
import Logo from './Logo'
import { supabase } from './supabase'

export default function Login() {
  const [creating, setCreating] = useState(false)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')

  async function submit(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const details = { email: form.get('email').trim(), password: form.get('password') }
    setBusy(true)
    setNote('')
    const { data, error } = creating ? await supabase.auth.signUp(details) : await supabase.auth.signInWithPassword(details)
    setBusy(false)
    if (error) setNote(error.message)
    else if (!data.session) setNote('Check your email and open the link to finish creating your account.')
  }

  const field = 'mt-1.5 w-full rounded-xl border border-line bg-canvas px-3.5 py-2.5 font-normal transition-colors focus:border-brand focus:bg-white'
  return (
    <main className="doodles grid h-full place-items-center overflow-y-auto p-4">
      <form onSubmit={submit} className="w-full max-w-sm animate-rise rounded-3xl bg-white p-8 shadow-xl shadow-brand/5">
        <Logo className="size-12" />
        <h1 className="mt-5 text-2xl font-semibold tracking-tight">{creating ? 'Create your account' : 'Welcome back'}</h1>
        <p className="mt-1.5 text-sm leading-relaxed text-muted">Ask about Alumnx AI Labs and find jobs that fit your resume.</p>
        <label className="mt-6 block text-sm font-medium">Email
          <input name="email" type="email" required autoComplete="email" className={field} />
        </label>
        <label className="mt-4 block text-sm font-medium">Password
          <input name="password" type="password" required minLength={creating ? 8 : 1} className={field}
            autoComplete={creating ? 'new-password' : 'current-password'} />
        </label>
        {note && <p role="alert" className="mt-4 rounded-xl bg-canvas p-3 text-sm">{note}</p>}
        <button disabled={busy} className="mt-6 w-full rounded-xl bg-brand py-3 font-medium text-white transition-colors hover:bg-brand-dark disabled:opacity-60">
          {busy ? 'Please wait…' : creating ? 'Create account' : 'Log in'}
        </button>
        <button type="button" onClick={() => { setCreating(!creating); setNote('') }} className="mt-3 w-full py-1 text-sm text-brand hover:underline">
          {creating ? 'I already have an account' : 'Create a new account'}
        </button>
      </form>
    </main>
  )
}

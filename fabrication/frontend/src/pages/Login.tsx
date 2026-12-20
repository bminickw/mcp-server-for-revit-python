import { useState, type FormEvent } from 'react'
import { useAuth } from '../lib/auth'
import { isPreview } from '../api/preview'

export default function Login() {
  const { login } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true); setError(null)
    try { await login(email, password) } catch (err) { setError((err as Error).message) } finally { setBusy(false) }
  }

  return (
    <div className="min-h-full blueprint-bg grid place-items-center p-6">
      <div className="w-full max-w-md">
        <div className="flex items-center gap-4 mb-8">
          <img src="./logo-icon.png" alt="Spatial BIM" className="w-16 h-auto" />
          <div className="leading-none">
            <div className="font-display font-black text-4xl tracking-wide">SPATIAL BIM</div>
            <div className="mono text-xs tracking-[0.3em] text-brand-2 uppercase mt-1">Fabrication</div>
          </div>
        </div>
        <form onSubmit={submit} className="panel-strong p-6 space-y-4">
          <div className="sheet-label"><span className="scan-target" />Sign In</div>
          <div>
            <label className="label">Email</label>
            <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoFocus required />
          </div>
          <div>
            <label className="label">Password</label>
            <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          </div>
          {error && <div className="text-bad text-sm">{error}</div>}
          <button className="btn-primary w-full justify-center" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
          {isPreview && <p className="text-xs text-warn">Preview: sign in as admin@spatialbim.com (any password). Other demo users: brandon@, shop@, qc@, field@, viewer@spatialbim.com.</p>}
          <p className="text-xs text-vellum-mute">Design. Model. Build Smarter. — Shop production tracking from the Revit model to the field.</p>
        </form>
      </div>
    </div>
  )
}

import { NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../lib/auth'

const nav = [
  { to: '/', label: 'Dashboard', icon: '◫', end: true },
  { to: '/projects', label: 'Projects', icon: '▦' },
  { to: '/packages', label: 'Packages', icon: '▤' },
  { to: '/spools', label: 'Spools', icon: '⌇' },
  { to: '/shop', label: 'Shop Floor', icon: '⚙' },
  { to: '/cut-list', label: 'Cut List', icon: '✂' },
  { to: '/shipments', label: 'Shipping', icon: '▶' },
  { to: '/settings', label: 'Settings', icon: '⚒', roles: ['admin', 'office'] },
]

export default function Layout() {
  const { user, logout, can } = useAuth()
  return (
    <div className="min-h-full flex">
      <aside className="w-56 shrink-0 bg-navy-2 border-r border-line flex flex-col">
        <div className="flex items-center gap-3 px-4 py-4 border-b border-line">
          <img src="/logo-icon.png" alt="" className="w-9 h-auto" />
          <div className="leading-none">
            <div className="font-display font-extrabold text-lg tracking-wide">SPATIAL BIM</div>
            <div className="mono text-[0.6rem] tracking-[0.2em] text-brand-2 uppercase">Fabrication</div>
          </div>
        </div>
        <nav className="flex-1 py-3">
          {nav.filter((n) => !n.roles || can(...(n.roles as never[]))).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end}
              className={({ isActive }) => `flex items-center gap-3 px-4 py-2 text-sm border-l-2 ${isActive ? 'border-brand-2 bg-brand/10 text-vellum' : 'border-transparent text-vellum-dim hover:text-vellum hover:bg-navy-3'}`}>
              <span className="w-4 text-center text-brand-2">{n.icon}</span>{n.label}
            </NavLink>
          ))}
        </nav>
        <div className="px-4 py-3 border-t border-line text-xs">
          <div className="font-semibold truncate">{user?.full_name}</div>
          <div className="flex items-center justify-between">
            <span className="mono uppercase tracking-wider text-vellum-mute">{user?.role}</span>
            <button className="text-brand-2 hover:underline" onClick={logout}>Sign out</button>
          </div>
        </div>
      </aside>
      <main className="flex-1 min-w-0 blueprint-bg">
        <div className="max-w-[1400px] mx-auto px-6 py-6">
          <Outlet />
        </div>
      </main>
    </div>
  )
}

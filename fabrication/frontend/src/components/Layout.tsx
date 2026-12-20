import { NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import { isPreview } from '../api/preview'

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
  const links = nav.filter((n) => !n.roles || can(...(n.roles as never[])))
  return (
    <div className="min-h-full md:flex">
      {/* phone header */}
      <header className="md:hidden sticky top-0 z-40 bg-navy-2 border-b border-line">
        <div className="flex items-center justify-between px-3 py-2">
          <div className="flex items-center gap-2">
            <img src="./logo-icon.png" alt="" className="w-7 h-auto" />
            <div className="leading-none">
              <div className="font-display font-extrabold text-base tracking-wide">SPATIAL BIM</div>
              <div className="mono text-[0.55rem] tracking-[0.2em] text-brand-2 uppercase">Fabrication</div>
            </div>
          </div>
          <button className="text-xs text-brand-2" onClick={logout}>{user?.full_name?.split(' ')[0]} · Sign out</button>
        </div>
        <nav className="flex overflow-x-auto gap-1 px-2 pb-2 [scrollbar-width:none]">
          {links.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end}
              className={({ isActive }) => `shrink-0 px-3 py-1.5 text-xs border ${isActive ? 'border-brand-2 bg-brand/15 text-vellum' : 'border-line text-vellum-dim'}`}>
              <span className="text-brand-2 mr-1">{n.icon}</span>{n.label}
            </NavLink>
          ))}
        </nav>
      </header>
      {/* desktop sidebar */}
      <aside className="hidden md:flex w-56 shrink-0 bg-navy-2 border-r border-line flex-col">
        <div className="flex items-center gap-3 px-4 py-4 border-b border-line">
          <img src="./logo-icon.png" alt="" className="w-9 h-auto" />
          <div className="leading-none">
            <div className="font-display font-extrabold text-lg tracking-wide">SPATIAL BIM</div>
            <div className="mono text-[0.6rem] tracking-[0.2em] text-brand-2 uppercase">Fabrication</div>
          </div>
        </div>
        <nav className="flex-1 py-3">
          {links.map((n) => (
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
        {isPreview && (
          <div className="bg-warn/15 border-b border-warn/40 text-warn text-xs px-4 py-1.5 text-center">
            Read-only preview with demo data. Buttons that change status are disabled here; they work on the live server.
          </div>
        )}
        <div className="max-w-[1400px] mx-auto px-3 py-4 md:px-6 md:py-6">
          <Outlet />
        </div>
      </main>
    </div>
  )
}

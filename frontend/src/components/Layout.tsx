import { NavLink, Outlet } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import clsx from 'clsx'

const NAV = [
  { to: '/overview',  label: 'Overview',        icon: '◉' },
  { to: '/sources',   label: 'Sources',          icon: '⬡' },
  { to: '/inventory', label: 'Inventory',        icon: '☰' },
  { to: '/drills',    label: 'Recovery Drills',  icon: '▶' },
  { to: '/reports',   label: 'Reports',          icon: '📄' },
  { to: '/audit',     label: 'Audit Log',        icon: '📋' },
  { to: '/settings',  label: 'Settings',         icon: '⚙' },
]

export default function Layout() {
  const { data: health } = useQuery({
    queryKey: ['health'],
    queryFn: () => api.health.get(),
    refetchInterval: 30_000,
  })

  return (
    <div className="flex min-h-screen">
      {/* Sidebar */}
      <aside
        className="w-60 bg-navy-800 border-r border-slate-700 flex flex-col flex-shrink-0"
        aria-label="Main navigation"
      >
        {/* Logo */}
        <div className="px-5 py-5 border-b border-slate-700">
          <h1 className="text-lg font-bold tracking-tight text-white">
            RECOVER<span className="text-blue-400">X</span>
          </h1>
          <p className="text-xs text-slate-400 mt-0.5">Recovery Verification</p>
        </div>

        {/* Nav links */}
        <nav className="flex-1 py-4 px-3 space-y-0.5" aria-label="Site navigation">
          {NAV.map(({ to, label, icon }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                clsx(
                  'flex items-center gap-3 px-3 py-2 rounded-md text-sm transition-colors',
                  isActive
                    ? 'bg-blue-600 text-white font-medium'
                    : 'text-slate-300 hover:bg-slate-700 hover:text-white',
                )
              }
            >
              <span aria-hidden="true" className="w-5 text-center text-base">
                {icon}
              </span>
              {label}
            </NavLink>
          ))}
        </nav>

        {/* Backend status */}
        <div className="px-4 py-3 border-t border-slate-700">
          <div className="flex items-center gap-2">
            <span
              className={clsx(
                'inline-block w-2 h-2 rounded-full',
                health ? 'bg-green-400' : 'bg-red-500',
              )}
              aria-hidden="true"
            />
            <span className="text-xs text-slate-400">
              {health ? `API v${health.version}` : 'API offline'}
            </span>
          </div>
        </div>
      </aside>

      {/* Main content */}
      <main className="flex-1 overflow-auto bg-navy-900" id="main-content">
        <Outlet />
      </main>
    </div>
  )
}

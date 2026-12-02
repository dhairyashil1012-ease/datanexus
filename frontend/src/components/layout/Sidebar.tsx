import { NavLink } from 'react-router-dom'
import {
  LayoutDashboardIcon,
  FolderKanbanIcon,
  UsersIcon,
  ActivityIcon,
  SettingsIcon,
  PlusIcon,
  LogOutIcon,
  LayersIcon,
} from 'lucide-react'

import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { useAuth } from '@/lib/auth'

export function Sidebar() {
  const { user, logout, hasRole } = useAuth()

  const canCreateProject = !user || hasRole(['DATA_ENGINEER', 'SUPER_ADMIN', 'ADMIN'])

  const navItems = [
    {
      label: 'Dashboard',
      to: '/',
      icon: LayoutDashboardIcon,
      end: true,
    },
    {
      label: 'Projects',
      to: '/projects',
      icon: FolderKanbanIcon,
      end: false,
    },
    {
      label: 'Team',
      to: '/team',
      icon: UsersIcon,
      end: false,
    },
    {
      label: 'Activity',
      to: '/activity',
      icon: ActivityIcon,
      end: false,
    },
    {
      label: 'Settings',
      to: '/settings',
      icon: SettingsIcon,
      end: false,
    },
  ]

  return (
    <aside className="flex h-full w-64 shrink-0 flex-col justify-between border-r bg-card px-3 py-4">
      <div className="space-y-4">
        {/* Brand Header */}
        <div className="px-2 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="flex size-8 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-sm">
              <LayersIcon className="size-4" />
            </div>
            <div>
              <span className="font-extrabold text-base tracking-tight text-foreground block leading-tight">
                DataNexus
              </span>
              <span className="text-[10px] text-muted-foreground font-medium block leading-tight">
                AI Data Platform
              </span>
            </div>
          </div>
          <span className="text-[10px] bg-primary/10 text-primary px-1.5 py-0.5 rounded font-mono font-bold">
            v1.0
          </span>
        </div>

        {/* Primary Action Button */}
        {canCreateProject && (
          <Button asChild size="sm" className="w-full justify-start gap-2 shadow-sm font-semibold">
            <NavLink to="/projects/new">
              <PlusIcon className="size-4" /> New Project
            </NavLink>
          </Button>
        )}

        {/* Consolidated Navigation */}
        <nav className="flex flex-col gap-1 pt-1">
          {navItems.map((item) => {
            const Icon = item.icon
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn(
                    'flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium text-muted-foreground transition-all hover:bg-accent hover:text-accent-foreground',
                    isActive && 'bg-primary/10 text-primary font-semibold'
                  )
                }
              >
                <Icon className="size-4" />
                <span>{item.label}</span>
              </NavLink>
            )
          })}
        </nav>
      </div>

      {/* Footer Profile & Logout */}
      <div className="border-t pt-3 space-y-2">
        {user ? (
          <div className="rounded-md bg-accent/40 p-2.5 flex items-center justify-between">
            <div className="overflow-hidden">
              <p className="text-xs font-semibold text-foreground truncate">{user.username}</p>
              <Badge variant="outline" className="text-[9px] px-1 py-0 font-mono mt-0.5">
                {user.role}
              </Badge>
            </div>
            <Button
              variant="ghost"
              size="icon"
              className="size-7 text-muted-foreground hover:text-destructive"
              onClick={logout}
              title="Sign Out"
            >
              <LogOutIcon className="size-3.5" />
            </Button>
          </div>
        ) : (
          <div className="text-[11px] text-muted-foreground px-2 flex items-center justify-between">
            <span>System Active</span>
            <span className="size-2 rounded-full bg-emerald-500 animate-pulse" />
          </div>
        )}
      </div>
    </aside>
  )
}

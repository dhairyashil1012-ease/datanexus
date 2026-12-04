import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { NasStatusPill } from '@/components/nas/NasStatusPill'
import { useAuth } from '@/lib/auth'
import { useTheme } from '@/theme/redxColors'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { LogOutIcon, UserIcon, LogInIcon, SunIcon, MoonIcon } from 'lucide-react'

export function Topbar({ title, left, right }: { title: string; left?: ReactNode; right?: ReactNode }) {
  const { user, logout } = useAuth()
  const [theme, , toggleTheme] = useTheme()

  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-line-subtlest bg-bg-surface px-6">
      <div className="flex items-center gap-3">
        {left}
        <h1 className="text-base font-semibold whitespace-nowrap text-txt">{title}</h1>
      </div>
      <div className="flex items-center gap-3">
        {right}
        <NasStatusPill />
        <Button
          variant="ghost"
          size="sm"
          onClick={toggleTheme}
          title={theme === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode'}
          aria-label={theme === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode'}
          className="size-7 p-0 text-txt-subtle hover:text-txt"
        >
          {theme === 'dark' ? <SunIcon className="size-3.5" /> : <MoonIcon className="size-3.5" />}
        </Button>
        {user ? (
          <div className="flex items-center gap-2 border-l border-line-subtlest pl-3">
            <div className="flex items-center gap-1.5 text-xs text-txt">
              <UserIcon className="size-3.5 text-txt-subtler" />
              <span className="font-medium">{user.username}</span>
              <Badge variant="outline" className="text-[10px] py-0 px-1.5">
                {user.role}
              </Badge>
            </div>
            <Button
              variant="ghost"
              size="sm"
              onClick={logout}
              title="Sign Out"
              className="size-7 p-0"
            >
              <LogOutIcon className="size-3.5" />
            </Button>
          </div>
        ) : (
          <Button asChild variant="outline" size="sm" className="border-l pl-3">
            <Link to="/login">
              <LogInIcon className="mr-1 size-3.5" /> Sign In
            </Link>
          </Button>
        )}
      </div>
    </header>
  )
}

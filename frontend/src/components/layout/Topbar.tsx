import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { NasStatusPill } from '@/components/nas/NasStatusPill'
import { useAuth } from '@/lib/auth'
import { useTheme } from '@/theme/redxColors'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { getGlobalAssignmentOverview } from '@/api/projects'
import {
  LogOutIcon,
  UserIcon,
  LogInIcon,
  SunIcon,
  MoonIcon,
  BellIcon,
  ArrowRightIcon,
  RefreshCwIcon,
} from 'lucide-react'

interface PendingBatchNotif {
  assignment_id: number
  annotator_username: string
  project_name: string
  pending_review: number
  image_count: number
  status: string
  updated_at?: string | null
}

export function Topbar({ title, left, right }: { title: string; left?: ReactNode; right?: ReactNode }) {
  const { user, logout } = useAuth()
  const [theme, , toggleTheme] = useTheme()
  const [notifOpen, setNotifOpen] = useState(false)
  const [notifications, setNotifications] = useState<PendingBatchNotif[]>([])
  const [loadingNotif, setLoadingNotif] = useState(false)
  const bellRef = useRef<HTMLDivElement>(null)
  const prevNotifsRef = useRef<Map<number, { pending_review: number; updated_at?: string | null }>>(new Map())
  const notifInitRef = useRef(false)

  const canReview = Boolean(
    user && ['SUPER_ADMIN', 'ADMIN', 'DATA_ENGINEER', 'REVIEWER'].includes(user.role),
  )

  const fetchNotifications = async () => {
    if (!canReview) return
    setLoadingNotif(true)
    try {
      const ov = await getGlobalAssignmentOverview()
      const list: PendingBatchNotif[] = []
      for (const ann of ov.annotators || []) {
        for (const b of ann.batches || []) {
          const pend = b.pending_review ?? 0
          if (pend > 0 || b.status === 'SUBMITTED_FOR_REVIEW') {
            list.push({
              assignment_id: b.assignment_id,
              annotator_username: ann.annotator_username,
              project_name: ann.project_name,
              pending_review: pend,
              image_count: b.image_count,
              status: b.status,
              updated_at: b.updated_at ?? null,
            })
          }
        }
      }
      list.sort((a, b) => b.assignment_id - a.assignment_id)
      if (notifInitRef.current) {
        for (const n of list) {
          const prev = prevNotifsRef.current.get(n.assignment_id)
          const isNewOrUpdated =
            !prev ||
            n.pending_review > prev.pending_review ||
            (n.updated_at && prev.updated_at && n.updated_at !== prev.updated_at)
          if (isNewOrUpdated) {
            toast.info(
              `${n.annotator_username} submitted ${n.pending_review > 0 ? `${n.pending_review} image(s) for review` : `Batch #${n.assignment_id}`} (${n.project_name})`,
            )
          }
        }
      }
      prevNotifsRef.current = new Map(
        list.map((n) => [n.assignment_id, { pending_review: n.pending_review, updated_at: n.updated_at }]),
      )
      notifInitRef.current = true
      setNotifications(list)
    } catch {
      // Ignore background polling errors
    } finally {
      setLoadingNotif(false)
    }
  }

  useEffect(() => {
    if (!canReview) return
    fetchNotifications()
    const timer = window.setInterval(fetchNotifications, 15000)
    return () => window.clearInterval(timer)
  }, [canReview])

  useEffect(() => {
    if (!notifOpen) return
    const onDocClick = (e: MouseEvent) => {
      if (bellRef.current && !bellRef.current.contains(e.target as Node)) {
        setNotifOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setNotifOpen(false)
    }
    document.addEventListener('mousedown', onDocClick)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [notifOpen])

  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-line-subtlest bg-bg-surface px-6">
      <div className="flex items-center gap-3">
        {left}
        <h1 className="text-base font-semibold whitespace-nowrap text-txt">{title}</h1>
      </div>
      <div className="flex items-center gap-3">
        {right}
        <NasStatusPill />
        {canReview && (
          <div ref={bellRef} className="relative">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                const next = !notifOpen
                setNotifOpen(next)
                if (next) fetchNotifications()
              }}
              title="Submission Notifications"
              aria-label="Submission Notifications"
              className="relative size-8 p-0 text-txt-subtle hover:text-txt"
            >
              <BellIcon className={`size-4 ${notifications.length > 0 ? 'text-amber-500' : ''}`} />
              {notifications.length > 0 && (
                <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-bold text-white">
                  {notifications.length}
                </span>
              )}
            </Button>

            {notifOpen && (
              <div className="absolute right-0 top-10 z-50 w-80 rounded-lg border border-line-subtlest bg-bg-surface shadow-xl">
                <div className="flex items-center justify-between border-b border-line-subtlest px-3 py-2.5">
                  <div>
                    <p className="text-xs font-semibold text-txt">Submission Notifications</p>
                    <p className="text-[11px] text-txt-subtle">
                      {notifications.length > 0
                        ? `${notifications.length} batch(es) awaiting review`
                        : 'All caught up'}
                    </p>
                  </div>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={fetchNotifications}
                    disabled={loadingNotif}
                    className="size-7 p-0"
                    title="Refresh notifications"
                  >
                    <RefreshCwIcon className={`size-3.5 ${loadingNotif ? 'animate-spin' : ''}`} />
                  </Button>
                </div>

                <div className="max-h-72 overflow-y-auto divide-y divide-line-subtlest">
                  {notifications.length === 0 ? (
                    <p className="px-3 py-6 text-center text-xs text-txt-subtle">
                      No submitted tasks waiting for review.
                    </p>
                  ) : (
                    notifications.map((n) => (
                      <Link
                        key={n.assignment_id}
                        to={`/annotation/assignments/${n.assignment_id}`}
                        onClick={() => setNotifOpen(false)}
                        className="flex items-start justify-between gap-2 px-3 py-2.5 text-xs transition-colors hover:bg-muted/60"
                      >
                        <div className="min-w-0 space-y-0.5">
                          <p className="font-semibold text-txt truncate">
                            {n.annotator_username} submitted Batch #{n.assignment_id}
                          </p>
                          <p className="text-[11px] text-txt-subtle truncate">
                            {n.project_name} •{' '}
                            <span className="font-mono text-amber-500">
                              {n.pending_review > 0 ? `${n.pending_review} to review` : `${n.image_count} images`}
                            </span>
                          </p>
                        </div>
                        <span className="mt-0.5 inline-flex items-center gap-0.5 text-[11px] font-medium text-primary shrink-0">
                          Review <ArrowRightIcon className="size-3" />
                        </span>
                      </Link>
                    ))
                  )}
                </div>
              </div>
            )}
          </div>
        )}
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

import { Badge } from '@/components/ui/badge'
import { useNasStatus } from '@/hooks/useNasStatus'

export function NasStatusPill() {
  const { data: status, isLoading, isError } = useNasStatus()

  if (isLoading && !status) {
    return (
      <Badge variant="outline" className="text-xs text-muted-foreground animate-pulse font-medium">
        NAS Checking...
      </Badge>
    )
  }

  if (isError && !status) {
    return (
      <Badge variant="outline" className="text-xs font-medium text-muted-foreground" title="Unable to fetch NAS health status">
        NAS Unknown
      </Badge>
    )
  }

  if (!status || (!status.configured && status.status !== 'UNKNOWN')) {
    return (
      <Badge variant="secondary" className="text-xs font-medium text-muted-foreground" title="No network attached storage configured">
        NAS Not Configured
      </Badge>
    )
  }

  const healthState = status.status ?? (status.connected ? 'CONNECTED' : 'DISCONNECTED')
  const checkedLabel = status.checked_at ? ` · checked ${new Date(status.checked_at).toLocaleTimeString()}` : ''
  const staleSuffix = status.is_stale ? ' (stale)' : ''

  if (healthState === 'CONNECTED') {
    return (
      <Badge
        variant="success"
        className="text-xs font-medium flex items-center gap-1.5 shadow-sm"
        title={
          (status.latency_ms !== null
            ? `NAS connected (${status.host}:${status.port} · ${status.latency_ms}ms)`
            : `NAS connected (${status.host})`) + checkedLabel
        }
      >
        <span className="relative flex h-2 w-2">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-green-light opacity-75"></span>
          <span className="relative inline-flex rounded-full h-2 w-2 bg-green-lighter"></span>
        </span>
        NAS Connected
      </Badge>
    )
  }

  if (healthState === 'UNKNOWN') {
    return (
      <Badge
        variant="outline"
        className="text-xs font-medium flex items-center gap-1.5 text-muted-foreground"
        title={`${status.message || 'NAS status unknown'}${checkedLabel}${staleSuffix}`}
      >
        <span className="h-2 w-2 rounded-full bg-muted-foreground"></span>
        NAS Unknown{staleSuffix}
      </Badge>
    )
  }

  return (
    <Badge
      variant="destructive"
      className="text-xs font-medium flex items-center gap-1.5 shadow-sm"
      title={`${status.message || `NAS disconnected (${status.host}:${status.port})`}${checkedLabel}${staleSuffix}`}
    >
      <span className="h-2 w-2 rounded-full bg-red-light"></span>
      NAS Disconnected
    </Badge>
  )
}

import { useState, useEffect } from 'react'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { listAuditEvents, AuditEventRecord } from '@/api/annotation'

export function AuditPage() {
  const [events, setEvents] = useState<AuditEventRecord[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    listAuditEvents()
      .then((data) => setEvents(data))
      .catch(() => {})
      .finally(() => setLoading(false))
  }, [])

  return (
    <>
      <Topbar title="Security & Audit Logs" />

      <div className="flex flex-col gap-6 p-6">
        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Immutable Audit Trail</CardTitle>
            <CardDescription>
              Detailed security, login, and administrative action logs.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loading ? (
              <div className="py-8 text-center text-muted-foreground">Loading audit logs...</div>
            ) : events.length === 0 ? (
              <div className="py-8 text-center text-muted-foreground">No audit events recorded.</div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Timestamp</TableHead>
                    <TableHead>Action</TableHead>
                    <TableHead>User</TableHead>
                    <TableHead>Resource</TableHead>
                    <TableHead>Details</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {events.map((ev) => (
                    <TableRow key={ev.id}>
                      <TableCell className="text-xs text-muted-foreground">
                        {new Date(ev.created_at).toLocaleString()}
                      </TableCell>
                      <TableCell className="font-semibold text-xs">{ev.action}</TableCell>
                      <TableCell>{ev.username || (ev.user_id ? `User #${ev.user_id}` : 'System')}</TableCell>
                      <TableCell className="text-xs">
                        {ev.resource_type ? `${ev.resource_type}:${ev.resource_id}` : '—'}
                      </TableCell>
                      <TableCell className="font-mono text-xs max-w-sm truncate">
                        {ev.details ? JSON.stringify(ev.details) : '—'}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>
    </>
  )
}

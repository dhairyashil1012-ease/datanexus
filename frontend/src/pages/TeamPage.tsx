import React, { useState, useEffect } from 'react'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import {
  listUsers,
  createUser,
  toggleUserActive,
  deleteUser,
  listDevices,
  deleteDevice,
  downloadDesktopClient,
  UserRecord,
  DeviceRecord,
} from '@/api/annotation'
import { useAuth } from '@/lib/auth'
import { toast } from 'sonner'
import { UserPlusIcon, PowerIcon, Trash2Icon, LaptopIcon, UsersIcon, ShieldCheckIcon, RefreshCwIcon, DownloadIcon, TerminalIcon, CheckCircle2Icon } from 'lucide-react'

export function TeamPage() {
  const { user: currentUser } = useAuth()
  const [users, setUsers] = useState<UserRecord[]>([])
  const [devices, setDevices] = useState<DeviceRecord[]>([])
  const [loadingUsers, setLoadingUsers] = useState(true)
  const [loadingDevices, setLoadingDevices] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [dialogOpen, setDialogOpen] = useState(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState('ANNOTATOR')
  const [submitting, setSubmitting] = useState(false)

  const [deleteTarget, setDeleteTarget] = useState<UserRecord | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [togglingUserId, setTogglingUserId] = useState<number | null>(null)
  const [downloadingClient, setDownloadingClient] = useState(false)

  const activeSuperAdminCount = users.filter(
    (u) => u.is_active && (u.role === 'SUPER_ADMIN' || u.role === 'ADMIN')
  ).length

  const loadUsersData = async () => {
    try {
      setLoadingUsers(true)
      const data = await listUsers()
      setUsers(data)
      setError(null)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load users')
    } finally {
      setLoadingUsers(false)
    }
  }

  const loadDevicesData = async () => {
    try {
      setLoadingDevices(true)
      const data = await listDevices()
      setDevices(data)
    } catch {
      // ignore if role lacks device list access
    } finally {
      setLoadingDevices(false)
    }
  }

  const handleRefresh = async () => {
    setRefreshing(true)
    await Promise.all([loadUsersData(), loadDevicesData()])
    setRefreshing(false)
  }

  useEffect(() => {
    loadUsersData()
    loadDevicesData()
  }, [])

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    setSubmitting(true)
    try {
      const created = await createUser({ username: username.trim(), password, role })
      setDialogOpen(false)
      setUsername('')
      setPassword('')
      setRole('ANNOTATOR')
      toast.success(`User "${created.username}" created (${created.role})`)
      await loadUsersData()
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : 'Failed to create user')
    } finally {
      setSubmitting(false)
    }
  }

  const handleToggle = async (target: UserRecord) => {
    setTogglingUserId(target.id)
    try {
      const updated = await toggleUserActive(target.id, !target.is_active)
      toast.success(
        `User "${updated.username}" ${updated.is_active ? 'activated' : 'deactivated'}`
      )
      await loadUsersData()
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : 'Failed to toggle user status')
    } finally {
      setTogglingUserId(null)
    }
  }

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return
    setDeleting(true)
    try {
      const res = await deleteUser(deleteTarget.id)
      toast.success(res?.message || `User "${deleteTarget.username}" deleted`)
      setDeleteTarget(null)
      await Promise.all([loadUsersData(), loadDevicesData()])
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : 'Failed to delete user')
    } finally {
      setDeleting(false)
    }
  }

  const handleRemoveDevice = async (device: DeviceRecord) => {
    try {
      await deleteDevice(device.id)
      toast.success(`Workstation "${device.name}" unregistered`)
      await loadDevicesData()
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : 'Failed to remove workstation')
    }
  }

  const handleDownloadClient = async () => {
    setDownloadingClient(true)
    try {
      await downloadDesktopClient()
      toast.success('Downloading DataNexus Annotator Desktop Client')
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : 'Failed to download desktop client')
    } finally {
      setDownloadingClient(false)
    }
  }

  return (
    <>
      <Topbar
        title="Team & Workstations"
        right={
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={refreshing}
              onClick={handleRefresh}
            >
              <RefreshCwIcon className={`mr-1.5 size-3.5 ${refreshing ? 'animate-spin' : ''}`} /> Refresh
            </Button>
            <Button onClick={() => setDialogOpen(true)} size="sm">
              <UserPlusIcon className="mr-2 size-4" /> Add User
            </Button>
          </div>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        {error && (
          <div className="rounded-md border border-line-red bg-red-lightest p-4 text-sm text-red-text">{error}</div>
        )}

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <Card className="p-4">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-primary/10 p-2 text-primary">
                <UsersIcon className="size-5" />
              </div>
              <div>
                <p className="text-xs text-muted-foreground font-medium">Total Team Members</p>
                <p className="text-2xl font-bold">{users.length}</p>
              </div>
            </div>
          </Card>
          <Card className="p-4">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-green-lightest p-2 text-green-text">
                <ShieldCheckIcon className="size-5" />
              </div>
              <div>
                <p className="text-xs text-muted-foreground font-medium">Active Accounts</p>
                <p className="text-2xl font-bold">{users.filter((u) => u.is_active).length}</p>
              </div>
            </div>
          </Card>
          <Card className="p-4">
            <div className="flex items-center gap-3">
              <div className="rounded-lg bg-primary-lightest p-2 text-primary-text">
                <LaptopIcon className="size-5" />
              </div>
              <div>
                <p className="text-xs text-muted-foreground font-medium">Enrolled Workstations</p>
                <p className="text-2xl font-bold">{devices.length}</p>
              </div>
            </div>
          </Card>
        </div>

        <Tabs defaultValue="users" className="w-full">
          <TabsList className="mb-4">
            <TabsTrigger value="users" className="flex items-center gap-2">
              <UsersIcon className="size-4" /> Platform Users ({users.length})
            </TabsTrigger>
            <TabsTrigger value="devices" className="flex items-center gap-2">
              <LaptopIcon className="size-4" /> Desktop Workstations ({devices.length})
            </TabsTrigger>
            <TabsTrigger value="desktop-app" className="flex items-center gap-2">
              <DownloadIcon className="size-4" /> Annotator Desktop Client
            </TabsTrigger>
          </TabsList>

          <TabsContent value="users">
            <Card>
              <CardHeader>
                <CardTitle className="text-base font-semibold">User Directory & Roles</CardTitle>
                <CardDescription>
                  Configure access levels across Data Engineering, Annotation, and Administration.
                </CardDescription>
              </CardHeader>
              <CardContent>
                {loadingUsers ? (
                  <div className="py-8 text-center text-muted-foreground text-sm">Loading users...</div>
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>ID</TableHead>
                        <TableHead>Username</TableHead>
                        <TableHead>Role</TableHead>
                        <TableHead>Status</TableHead>
                        <TableHead>Created</TableHead>
                        <TableHead className="text-right">Actions</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {users.map((u) => {
                        const isSelf = currentUser?.username === u.username || currentUser?.id === u.id
                        const isLastSuperAdmin =
                          u.is_active &&
                          (u.role === 'SUPER_ADMIN' || u.role === 'ADMIN') &&
                          activeSuperAdminCount <= 1
                        return (
                          <TableRow key={u.id}>
                            <TableCell className="font-mono text-xs">{u.id}</TableCell>
                            <TableCell className="font-semibold">
                              {u.username}
                              {isSelf && (
                                <span className="ml-2 text-[10px] font-normal text-muted-foreground">(You)</span>
                              )}
                            </TableCell>
                            <TableCell>
                              <Badge
                                variant={
                                  u.role === 'SUPER_ADMIN' || u.role === 'ADMIN'
                                    ? 'default'
                                    : u.role === 'DATA_ENGINEER'
                                    ? 'secondary'
                                    : 'outline'
                                }
                              >
                                {u.role}
                              </Badge>
                            </TableCell>
                            <TableCell>
                              <Badge variant={u.is_active ? 'default' : 'destructive'}>
                                {u.is_active ? 'Active' : 'Disabled'}
                              </Badge>
                            </TableCell>
                            <TableCell className="text-xs text-muted-foreground">
                              {new Date(u.created_at).toLocaleDateString()}
                            </TableCell>
                            <TableCell className="text-right space-x-1">
                              <Button
                                variant="ghost"
                                size="sm"
                                disabled={isSelf || isLastSuperAdmin || togglingUserId === u.id}
                                onClick={() => handleToggle(u)}
                                aria-label={u.is_active ? `Disable ${u.username}` : `Enable ${u.username}`}
                                title={
                                  isSelf
                                    ? 'Cannot disable your own account'
                                    : isLastSuperAdmin
                                    ? 'Cannot disable the last active SUPER_ADMIN'
                                    : u.is_active
                                    ? 'Disable User'
                                    : 'Enable User'
                                }
                              >
                                <PowerIcon
                                  className={`size-4 ${
                                    u.is_active ? 'text-yellow-text' : 'text-green-text'
                                  }`}
                                />
                              </Button>
                              <Button
                                variant="ghost"
                                size="sm"
                                disabled={isSelf || isLastSuperAdmin}
                                onClick={() => setDeleteTarget(u)}
                                aria-label={`Delete ${u.username}`}
                                title={
                                  isSelf
                                    ? 'Cannot delete your own account'
                                    : isLastSuperAdmin
                                    ? 'Cannot delete the last active SUPER_ADMIN'
                                    : 'Delete User'
                                }
                              >
                                <Trash2Icon className="size-4 text-destructive" />
                              </Button>
                            </TableCell>
                          </TableRow>
                        )
                      })}
                    </TableBody>
                  </Table>
                )}
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="devices">
            <Card>
              <CardHeader>
                <CardTitle className="text-base font-semibold">Desktop Annotation Workstations</CardTitle>
                <CardDescription>
                  Devices paired with the desktop client with lease heartbeats and offline sync capabilities.
                </CardDescription>
              </CardHeader>
              <CardContent>
                {loadingDevices ? (
                  <div className="py-8 text-center text-muted-foreground text-sm">Loading devices...</div>
                ) : devices.length === 0 ? (
                  <div className="py-12 text-center text-muted-foreground">
                    <LaptopIcon className="mx-auto size-10 stroke-1 mb-2 opacity-50" />
                    <p className="font-medium">No desktop workstations enrolled yet.</p>
                    <p className="text-xs mt-1">
                      Annotators connecting through the desktop app (port 8080) will be registered automatically.
                    </p>
                  </div>
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Device ID</TableHead>
                        <TableHead>Device Name</TableHead>
                        <TableHead>Paired User</TableHead>
                        <TableHead>Status</TableHead>
                        <TableHead>Last Heartbeat</TableHead>
                        <TableHead className="text-right">Actions</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {devices.map((d) => (
                        <TableRow key={d.id}>
                          <TableCell className="font-mono text-xs">{d.device_identifier}</TableCell>
                          <TableCell className="font-medium">{d.name}</TableCell>
                          <TableCell>{d.username || `User #${d.user_id}`}</TableCell>
                          <TableCell>
                            <Badge variant={d.is_active ? 'default' : 'secondary'}>
                              {d.is_active ? 'Online' : 'Offline'}
                            </Badge>
                          </TableCell>
                          <TableCell className="text-xs text-muted-foreground">
                            {d.last_seen_at ? new Date(d.last_seen_at).toLocaleString() : 'Never'}
                          </TableCell>
                          <TableCell className="text-right">
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => handleRemoveDevice(d)}
                              aria-label={`Remove workstation ${d.name}`}
                              title="Unregister Workstation"
                            >
                              <Trash2Icon className="size-4 text-destructive" />
                            </Button>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                )}
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="desktop-app" className="space-y-6">
            <Card>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <div>
                    <CardTitle className="text-base font-semibold">DataNexus Annotator Desktop Application</CardTitle>
                    <CardDescription>
                      Standalone enterprise client with AI pre-annotations, integrated labeling canvas, and local caching.
                    </CardDescription>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant="outline" className="font-mono text-xs">v2.4.0 Production</Badge>
                    <Button size="sm" onClick={handleDownloadClient} disabled={downloadingClient}>
                      <DownloadIcon className="mr-1.5 size-3.5" />
                      {downloadingClient ? 'Packaging...' : 'Download Client (.zip)'}
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-6">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  <div className="p-4 border rounded-lg bg-card space-y-2">
                    <div className="flex items-center gap-2 font-semibold text-sm">
                      <LaptopIcon className="size-4 text-primary" /> Multi-Platform
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Runs natively on Linux (Ubuntu 20.04/22.04/24.04), Windows 10/11, and macOS.
                    </p>
                  </div>
                  <div className="p-4 border rounded-lg bg-card space-y-2">
                    <div className="flex items-center gap-2 font-semibold text-sm">
                      <CheckCircle2Icon className="size-4 text-green-text" /> Offline Resilient
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Leases batch images locally, enables uninterrupted work without network connectivity, and syncs upon reconnection.
                    </p>
                  </div>
                  <div className="p-4 border rounded-lg bg-card space-y-2">
                    <div className="flex items-center gap-2 font-semibold text-sm">
                      <TerminalIcon className="size-4 text-primary-text" /> Zero Config Sync
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Auto-detects backend at <code className="bg-muted px-1 py-0.5 rounded text-[11px]">http://&lt;server-ip&gt;:8081</code> with secure token auth.
                    </p>
                  </div>
                </div>

                <div className="space-y-3">
                  <h4 className="font-semibold text-sm">Quick Installation & Launch</h4>
                  
                  <div className="space-y-2">
                    <span className="text-xs font-medium text-foreground">Linux / macOS Workstations:</span>
                    <pre className="p-3 bg-muted/60 rounded-md text-xs font-mono text-foreground overflow-x-auto">
{`# 1. Navigate to the desktop client directory
cd local-app

# 2. Run the automated installer and GUI launcher
chmod +x run_gui.sh
./run_gui.sh`}
                    </pre>
                  </div>

                  <div className="space-y-2 pt-2">
                    <span className="text-xs font-medium text-foreground">Windows Workstations (PowerShell / Command Prompt):</span>
                    <pre className="p-3 bg-muted/60 rounded-md text-xs font-mono text-foreground overflow-x-auto">
{`# Double-click or run run_gui.bat
cd local-app
.\\run_gui.bat`}
                    </pre>
                  </div>
                </div>

                <div className="p-4 border rounded-lg bg-muted/30 space-y-2">
                  <h4 className="font-semibold text-xs">Workstation Configuration (config.env)</h4>
                  <p className="text-xs text-muted-foreground">
                    Edit <code className="bg-muted px-1 py-0.5 rounded text-[11px]">local-app/config.env</code> to point to this DataNexus host:
                  </p>
                  <pre className="p-2.5 bg-background border rounded text-xs font-mono">
{`CENTRAL_SERVER_URL=${typeof window !== 'undefined' ? window.location.origin : 'http://localhost:8082'}
ANNOTATOR_USERNAME=${currentUser?.username || 'admin'}
WORKSPACE_DIR=./work_data`}
                  </pre>
                </div>
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      </div>

      {/* Add User Dialog */}
      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add New Team Member</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleCreate} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="username">Username</Label>
              <Input
                id="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="e.g. john_doe"
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">Password</Label>
              <Input
                id="password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="role">Role</Label>
              <Select value={role} onValueChange={setRole}>
                <SelectTrigger>
                  <SelectValue placeholder="Select Role" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="ANNOTATOR">ANNOTATOR (Image Labeling)</SelectItem>
                  <SelectItem value="DATA_ENGINEER">DATA_ENGINEER (Data Sourcing & Curation)</SelectItem>
                  <SelectItem value="ADMIN">ADMIN (Workspace Management)</SelectItem>
                  <SelectItem value="SUPER_ADMIN">SUPER_ADMIN (Full Platform Access)</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setDialogOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={submitting}>
                {submitting ? 'Creating...' : 'Create Member'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Delete User Confirmation Dialog */}
      <Dialog open={Boolean(deleteTarget)} onOpenChange={(open) => !open && !deleting && setDeleteTarget(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete User Account</DialogTitle>
          </DialogHeader>
          {deleteTarget && (
            <div className="space-y-3 text-sm">
              <p>
                Are you sure you want to permanently delete{' '}
                <span className="font-semibold">{deleteTarget.username}</span>{' '}
                (<span className="font-mono text-xs">{deleteTarget.role}</span>)?
              </p>
              <p className="text-xs text-muted-foreground">
                This action cannot be undone. Accounts linked to existing assignments or annotation submissions cannot be deleted and should be disabled instead.
              </p>
            </div>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" disabled={deleting} onClick={() => setDeleteTarget(null)}>
              Cancel
            </Button>
            <Button type="button" variant="destructive" disabled={deleting} onClick={handleConfirmDelete}>
              {deleting ? 'Deleting...' : 'Delete User'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

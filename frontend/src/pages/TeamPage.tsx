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
import { listUsers, createUser, toggleUserActive, deleteUser, UserRecord } from '@/api/annotation'
import { UserPlusIcon, PowerIcon, Trash2Icon, LaptopIcon, UsersIcon, ShieldCheckIcon, RefreshCwIcon, DownloadIcon, TerminalIcon, CheckCircle2Icon } from 'lucide-react'

interface DeviceRecord {
  id: number
  user_id: number
  username: string | null
  device_identifier: string
  name: string
  is_active: boolean
  last_seen_at: string | null
}

export function TeamPage() {
  const [users, setUsers] = useState<UserRecord[]>([])
  const [devices, setDevices] = useState<DeviceRecord[]>([])
  const [loadingUsers, setLoadingUsers] = useState(true)
  const [loadingDevices, setLoadingDevices] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [dialogOpen, setDialogOpen] = useState(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState('ANNOTATOR')
  const [submitting, setSubmitting] = useState(false)

  const loadUsersData = async () => {
    try {
      setLoadingUsers(true)
      const data = await listUsers()
      setUsers(data)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load users')
    } finally {
      setLoadingUsers(false)
    }
  }

  const loadDevicesData = async () => {
    try {
      setLoadingDevices(true)
      const res = await fetch('/api/v1/users/devices/list', { credentials: 'include' })
      if (res.ok) {
        const data = await res.json()
        setDevices(data)
      }
    } catch {
      // ignore
    } finally {
      setLoadingDevices(false)
    }
  }

  useEffect(() => {
    loadUsersData()
    loadDevicesData()
  }, [])

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    setSubmitting(true)
    try {
      await createUser({ username, password, role })
      setDialogOpen(false)
      setUsername('')
      setPassword('')
      setRole('ANNOTATOR')
      loadUsersData()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to create user')
    } finally {
      setSubmitting(false)
    }
  }

  const handleToggle = async (userId: number, currentActive: boolean) => {
    try {
      await toggleUserActive(userId, !currentActive)
      loadUsersData()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to toggle user status')
    }
  }

  const handleDelete = async (userId: number, targetUsername: string) => {
    if (!window.confirm(`Delete user "${targetUsername}"? This action cannot be undone.`)) {
      return
    }
    try {
      await deleteUser(userId)
      loadUsersData()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to delete user')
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
              onClick={() => {
                loadUsersData()
                loadDevicesData()
              }}
            >
              <RefreshCwIcon className="mr-1.5 size-3.5" /> Refresh
            </Button>
            <Button onClick={() => setDialogOpen(true)} size="sm">
              <UserPlusIcon className="mr-2 size-4" /> Add User
            </Button>
          </div>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        {error && (
          <div className="rounded-md bg-destructive/15 p-4 text-sm text-destructive">{error}</div>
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
              <div className="rounded-lg bg-emerald-500/10 p-2 text-emerald-600">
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
              <div className="rounded-lg bg-blue-500/10 p-2 text-blue-600">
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
                      {users.map((u) => (
                        <TableRow key={u.id}>
                          <TableCell className="font-mono text-xs">{u.id}</TableCell>
                          <TableCell className="font-semibold">{u.username}</TableCell>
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
                              onClick={() => handleToggle(u.id, u.is_active)}
                              title={u.is_active ? 'Disable User' : 'Enable User'}
                            >
                              <PowerIcon
                                className={`size-4 ${
                                  u.is_active ? 'text-amber-500' : 'text-emerald-500'
                                }`}
                              />
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => handleDelete(u.id, u.username)}
                              title="Delete User"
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
                  <Badge variant="outline" className="font-mono text-xs">v2.4.0 Production</Badge>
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
                      <CheckCircle2Icon className="size-4 text-emerald-600" /> Offline Resilient
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Leases batch images locally, enables uninterrupted work without network connectivity, and syncs upon reconnection.
                    </p>
                  </div>
                  <div className="p-4 border rounded-lg bg-card space-y-2">
                    <div className="flex items-center gap-2 font-semibold text-sm">
                      <TerminalIcon className="size-4 text-blue-600" /> Zero Config Sync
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
{`CENTRAL_SERVER_URL=http://192.168.1.8:8081
ANNOTATOR_USERNAME=admin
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
    </>
  )
}

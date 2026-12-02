import { useState } from 'react'
import { Topbar } from '@/components/layout/Topbar'
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Skeleton } from '@/components/ui/skeleton'
import { HardDriveIcon, KeyIcon, ShieldCheckIcon } from 'lucide-react'

import { NasConfigForm } from '@/components/nas/NasConfigForm'
import { NasConnectionCard } from '@/components/credentials/NasConnectionCard'
import { NasFileExplorer } from '@/components/nas/NasFileExplorer'
import { CredentialList } from '@/components/credentials/CredentialList'
import { CredentialFormDialog } from '@/components/credentials/CredentialFormDialog'
import { useNasConfig } from '@/hooks/useNasConfig'
import { useCredentials } from '@/hooks/useCredentials'
import type { NasTestResult } from '@/api/types'

export function SettingsPage() {
  const { data: nasConfig, isLoading: nasLoading, isError: nasError } = useNasConfig()
  const { data: credentials, isLoading: credsLoading } = useCredentials()
  const [, setTestResult] = useState<NasTestResult | null>(null)

  return (
    <>
      <Topbar
        title="Platform Settings"
        right={
          <div className="flex items-center gap-2">
            <CredentialFormDialog />
          </div>
        }
      />

      <div className="flex flex-col gap-6 p-6">
        <Tabs defaultValue="nas" className="w-full">
          <TabsList className="mb-4">
            <TabsTrigger value="nas" className="flex items-center gap-2">
              <HardDriveIcon className="size-4" /> Central NAS Storage
            </TabsTrigger>
            <TabsTrigger value="credentials" className="flex items-center gap-2">
              <KeyIcon className="size-4" /> Source API Credentials ({credentials?.length || 0})
            </TabsTrigger>
            <TabsTrigger value="security" className="flex items-center gap-2">
              <ShieldCheckIcon className="size-4" /> Security & Policies
            </TabsTrigger>
          </TabsList>

          {/* NAS Storage Tab */}
          <TabsContent value="nas" className="space-y-6">
            <NasConnectionCard />

            <NasFileExplorer />

            <Card>
              <CardHeader>
                <CardTitle className="text-base font-semibold">NAS Network Connection Configuration</CardTitle>
                <CardDescription>
                  Configure NFS, SMB/CIFS, or Local Mount storage where raw downloads and standardized curated datasets reside.
                </CardDescription>
              </CardHeader>
              <CardContent>
                {nasLoading && (
                  <div className="flex flex-col gap-4">
                    <Skeleton className="h-48 w-full" />
                    <Skeleton className="h-32 w-full" />
                  </div>
                )}
                {nasError && (
                  <p className="text-sm text-destructive">Failed to load current NAS configuration.</p>
                )}
                {nasConfig && <NasConfigForm config={nasConfig} onTestResult={setTestResult} />}
              </CardContent>
            </Card>
          </TabsContent>

          {/* API Credentials Tab */}
          <TabsContent value="credentials">
            <Card>
              <CardHeader className="flex flex-row items-center justify-between">
                <div>
                  <CardTitle className="text-base font-semibold">Data Source API Keys</CardTitle>
                  <CardDescription>
                    Encrypted credentials for Kaggle, Roboflow, YouTube Data API, and cloud services.
                  </CardDescription>
                </div>
                <CredentialFormDialog />
              </CardHeader>
              <CardContent className="px-0">
                <CredentialList credentials={credentials} isLoading={credsLoading} />
              </CardContent>
            </Card>
          </TabsContent>

          {/* Security & Policies Tab */}
          <TabsContent value="security">
            <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
              <Card>
                <CardHeader>
                  <CardTitle className="text-base font-semibold">Authentication & Sessions</CardTitle>
                  <CardDescription>Role-based access and workstation lease rules</CardDescription>
                </CardHeader>
                <CardContent className="space-y-3 text-sm">
                  <div className="flex justify-between border-b pb-2">
                    <span className="text-muted-foreground">Password Hashing</span>
                    <span className="font-mono font-medium">Argon2id (RFC 9106)</span>
                  </div>
                  <div className="flex justify-between border-b pb-2">
                    <span className="text-muted-foreground">JWT Token Expiry</span>
                    <span className="font-mono font-medium">12 Hours (Rolling)</span>
                  </div>
                  <div className="flex justify-between border-b pb-2">
                    <span className="text-muted-foreground">Workstation Lease Timeout</span>
                    <span className="font-mono font-medium">300 Seconds (Heartbeat Renewed)</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">CSRF Protection</span>
                    <Badge variant="default" className="bg-emerald-600">Active (Double-Submit Cookie)</Badge>
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="text-base font-semibold">Storage & Data Protection</CardTitle>
                  <CardDescription>Centralized storage integrity controls</CardDescription>
                </CardHeader>
                <CardContent className="space-y-3 text-sm">
                  <div className="flex justify-between border-b pb-2">
                    <span className="text-muted-foreground">Perceptual Hash Deduplication</span>
                    <span className="font-mono font-medium">pHash (Hamming Dist &le; 6)</span>
                  </div>
                  <div className="flex justify-between border-b pb-2">
                    <span className="text-muted-foreground">Annotation Formats</span>
                    <span className="font-mono font-medium">JSON, COCO, YOLO, Pascal VOC</span>
                  </div>
                  <div className="flex justify-between border-b pb-2">
                    <span className="text-muted-foreground">Desktop Compatibility Port</span>
                    <span className="font-mono font-medium">8080 (Mapped via Nginx Gateway)</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Audit Log Immutability</span>
                    <Badge variant="default" className="bg-emerald-600">Enforced via Postgres Trigger</Badge>
                  </div>
                </CardContent>
              </Card>
            </div>
          </TabsContent>
        </Tabs>
      </div>
    </>
  )
}

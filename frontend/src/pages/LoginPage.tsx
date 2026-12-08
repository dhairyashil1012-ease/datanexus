import React, { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '@/lib/auth'
import {
  CheckCircle2Icon,
  DatabaseIcon,
  EyeIcon,
  EyeOffIcon,
  LockIcon,
  LogInIcon,
  MoonIcon,
  SparklesIcon,
  SunIcon,
  TagIcon,
  UserIcon,
} from 'lucide-react'
import { getTheme, setTheme, type ThemeMode } from '@/theme/redxColors'

const REMEMBERED_USER_KEY = 'dn_remembered_username'

function DataNexusMark({ className = 'size-9' }: { className?: string }) {
  const gradId = React.useId()
  return (
    <svg viewBox="0 0 48 48" fill="none" className={className} aria-hidden="true">
      <defs>
        <linearGradient id={gradId} x1="4" y1="6" x2="44" y2="42" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="var(--rx-bg-primary-light)" />
          <stop offset="55%" stopColor="var(--rx-bg-primary)" />
          <stop offset="100%" stopColor="var(--rx-bg-purple)" />
        </linearGradient>
      </defs>
      <path
        d="M8 9C8 7.34315 9.34315 6 11 6H23C33.4934 6 42 14.5066 42 25C42 35.4934 33.4934 44 23 44H11C9.34315 44 8 42.6569 8 41V34.5L19.5 25L8 15.5V9Z"
        fill={`url(#${gradId})`}
      />
      <path
        d="M17 16H23C27.9706 16 32 20.0294 32 25C32 29.9706 27.9706 34 23 34H17L24.5 25L17 16Z"
        fill="currentColor"
        opacity="0.92"
      />
      <path
        d="M5 17.5L15.5 25L5 32.5V17.5Z"
        fill={`url(#${gradId})`}
      />
    </svg>
  )
}

function NeuralHeroCanvas() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const pointerRef = useRef({ x: 0, y: 0, active: false })

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

    // Build Fibonacci 3D neural sphere nodes
    const sphereNodes: Array<{ x: number; y: number; z: number; phase: number; size: number }> = []
    const nodeCount = 72
    const goldenAngle = Math.PI * (3 - Math.sqrt(5))
    for (let i = 0; i < nodeCount; i++) {
      const y = 1 - (i / (nodeCount - 1)) * 2
      const r = Math.sqrt(Math.max(0, 1 - y * y))
      const theta = goldenAngle * i
      sphereNodes.push({
        x: Math.cos(theta) * r,
        y,
        z: Math.sin(theta) * r,
        phase: i * 0.45,
        size: i % 5 === 0 ? 3.1 : 1.9,
      })
    }

    // Precompute neighboring edges on the sphere
    const sphereEdges: Array<[number, number]> = []
    for (let i = 0; i < nodeCount; i++) {
      for (let j = i + 1; j < nodeCount; j++) {
        const dx = sphereNodes[i].x - sphereNodes[j].x
        const dy = sphereNodes[i].y - sphereNodes[j].y
        const dz = sphereNodes[i].z - sphereNodes[j].z
        if (dx * dx + dy * dy + dz * dz < 0.36) {
          sphereEdges.push([i, j])
        }
      }
    }

    // Ambient floating stardust sparks
    const sparks = Array.from({ length: 46 }, (_, i) => ({
      rx: ((i * 73) % 100) / 100,
      ry: ((i * 37) % 100) / 100,
      speed: 0.008 + (i % 7) * 0.003,
      r: 0.9 + (i % 4) * 0.45,
      phase: i * 0.7,
    }))

    let width = 0
    let height = 0
    const resize = () => {
      const parent = canvas.parentElement
      if (!parent) return
      const dpr = Math.min(window.devicePixelRatio || 1, 2)
      width = parent.clientWidth
      height = parent.clientHeight
      canvas.width = Math.max(1, Math.floor(width * dpr))
      canvas.height = Math.max(1, Math.floor(height * dpr))
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    }

    resize()
    window.addEventListener('resize', resize)

    const onPointerMove = (e: PointerEvent) => {
      if (!width || !height) return
      pointerRef.current = {
        x: (e.clientX / width - 0.5) * 2,
        y: (e.clientY / height - 0.5) * 2,
        active: true,
      }
    }
    window.addEventListener('pointermove', onPointerMove, { passive: true })

    let rafId = 0
    const startTime = performance.now()

    const renderFrame = (now: number) => {
      const t = (now - startTime) * 0.001
      ctx.clearRect(0, 0, width, height)
      const isDesktop = width >= 1024

      // Keep artwork centered inside the visible polygon region (0..58% top, 0..44% bottom on desktop)
      const sphereCx = isDesktop ? width * 0.45 : width * 0.82
      const sphereCy = isDesktop ? height * 0.25 : height * 0.18
      const sphereRadius = isDesktop ? Math.min(width, height) * 0.25 : Math.min(width, height) * 0.23

      const mx = pointerRef.current.active ? pointerRef.current.x * 0.22 : 0
      const my = pointerRef.current.active ? pointerRef.current.y * 0.18 : 0

      // 1. Sphere ambient radial aura
      const aura = ctx.createRadialGradient(sphereCx, sphereCy, sphereRadius * 0.1, sphereCx, sphereCy, sphereRadius * 1.45)
      aura.addColorStop(0, 'rgba(56, 189, 248, 0.28)')
      aura.addColorStop(0.45, 'rgba(79, 70, 229, 0.16)')
      aura.addColorStop(1, 'rgba(13, 26, 68, 0)')
      ctx.fillStyle = aura
      ctx.beginPath()
      ctx.arc(sphereCx, sphereCy, sphereRadius * 1.45, 0, Math.PI * 2)
      ctx.fill()

      // 2. Project rotating 3D sphere nodes
      const rotY = t * 0.26 + mx
      const rotX = 0.32 + Math.sin(t * 0.35) * 0.12 + my
      const cosY = Math.cos(rotY)
      const sinY = Math.sin(rotY)
      const cosX = Math.cos(rotX)
      const sinX = Math.sin(rotX)

      const projected = sphereNodes.map((n) => {
        const x1 = n.x * cosY - n.z * sinY
        const z1 = n.x * sinY + n.z * cosY
        const y2 = n.y * cosX - z1 * sinX
        const z2 = n.y * sinX + z1 * cosX
        const depth = (z2 + 1.4) / 2.4
        return {
          sx: sphereCx + x1 * sphereRadius,
          sy: sphereCy + y2 * sphereRadius,
          depth,
          z: z2,
          phase: n.phase,
          size: n.size,
        }
      })

      // Sphere wireframe connections
      ctx.lineWidth = 1
      for (let k = 0; k < sphereEdges.length; k++) {
        const [ia, ib] = sphereEdges[k]
        const a = projected[ia]
        const b = projected[ib]
        const avgDepth = (a.depth + b.depth) * 0.5
        if (avgDepth < 0.25) continue
        const alpha = Math.min(0.68, avgDepth * 0.52)
        ctx.strokeStyle = k % 3 === 0 ? `rgba(129, 140, 248, ${alpha})` : `rgba(56, 189, 248, ${alpha})`
        ctx.beginPath()
        ctx.moveTo(a.sx, a.sy)
        ctx.lineTo(b.sx, b.sy)
        ctx.stroke()
      }

      // Outer luminous orbital rings on sphere
      ctx.save()
      ctx.translate(sphereCx, sphereCy)
      ctx.rotate(t * 0.08)
      ctx.strokeStyle = 'rgba(96, 165, 250, 0.22)'
      ctx.lineWidth = 1.1
      ctx.beginPath()
      ctx.ellipse(0, 0, sphereRadius * 1.12, sphereRadius * 0.42, 0.48, 0, Math.PI * 2)
      ctx.stroke()
      ctx.strokeStyle = 'rgba(167, 139, 250, 0.18)'
      ctx.beginPath()
      ctx.ellipse(0, 0, sphereRadius * 1.06, sphereRadius * 0.36, -0.62, 0, Math.PI * 2)
      ctx.stroke()
      ctx.restore()

      // Sphere glowing vertices
      for (const p of projected) {
        const pulse = 0.72 + 0.28 * Math.sin(t * 2.2 + p.phase)
        const r = Math.max(1.1, p.size * p.depth * pulse)
        const alpha = Math.min(0.98, p.depth * 0.95)
        ctx.fillStyle = p.depth > 0.65 ? `rgba(125, 211, 252, ${alpha})` : `rgba(96, 165, 250, ${alpha * 0.75})`
        ctx.beginPath()
        ctx.arc(p.sx, p.sy, r, 0, Math.PI * 2)
        ctx.fill()
        if (p.size > 2.5 && p.depth > 0.62) {
          ctx.fillStyle = `rgba(56, 189, 248, ${0.24 * pulse})`
          ctx.beginPath()
          ctx.arc(p.sx, p.sy, r * 3.1, 0, Math.PI * 2)
          ctx.fill()
        }
      }

      // 3. Flowing 3D bioluminescent particle wave along bottom of visible hero panel
      const waveSpan = isDesktop ? width * 0.50 : width
      const waveCols = 48
      const waveRows = 14
      const baseTop = height * 0.67

      for (let row = 0; row < waveRows; row++) {
        const rowRatio = row / (waveRows - 1)
        const yBase = baseTop + rowRatio * (height * 0.27)
        for (let col = 0; col < waveCols; col++) {
          const u = col / (waveCols - 1)
          const x = u * waveSpan
          const crest =
            Math.sin(u * 6.5 - t * 1.15 + row * 0.36) * (24 + row * 2.2) +
            Math.cos(u * 10.5 + t * 0.75 - row * 0.22) * 10
          const y = yBase + crest

          const edgeFade = isDesktop ? Math.max(0, 1 - Math.max(0, u - 0.78) / 0.22) : 1
          const twinkle = 0.65 + 0.35 * Math.sin(t * 2.4 + col * 0.31 + row * 0.5)
          const alpha = (0.28 + (1 - rowRatio) * 0.62) * twinkle * edgeFade
          const dotRadius = (1.35 + (1 - rowRatio) * 1.55) * (0.85 + twinkle * 0.25)

          if (alpha <= 0.03) continue
          const hueMix = u * 0.6 + rowRatio * 0.4
          if (hueMix < 0.45) {
            ctx.fillStyle = `rgba(56, 189, 248, ${alpha})`
          } else if (hueMix < 0.75) {
            ctx.fillStyle = `rgba(99, 102, 241, ${alpha})`
          } else {
            ctx.fillStyle = `rgba(168, 85, 247, ${alpha})`
          }

          ctx.beginPath()
          ctx.arc(x, y, dotRadius, 0, Math.PI * 2)
          ctx.fill()

          if (row % 3 === 0 && col % 4 === 0 && alpha > 0.45) {
            ctx.fillStyle = `rgba(125, 211, 252, ${alpha * 0.24})`
            ctx.beginPath()
            ctx.arc(x, y, dotRadius * 2.8, 0, Math.PI * 2)
            ctx.fill()
          }
        }
      }

      // 4. Subtle drifting bokeh sparks
      for (const s of sparks) {
        const yPos = ((s.ry - t * s.speed) % 1 + 1) % 1
        const sx = s.rx * waveSpan
        const sy = yPos * height
        const blink = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * 1.8 + s.phase))
        ctx.fillStyle = `rgba(147, 197, 253, ${0.42 * blink})`
        ctx.beginPath()
        ctx.arc(sx, sy, s.r, 0, Math.PI * 2)
        ctx.fill()
      }

      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(renderFrame)
      }
    }

    rafId = window.requestAnimationFrame(renderFrame)

    return () => {
      window.cancelAnimationFrame(rafId)
      window.removeEventListener('resize', resize)
      window.removeEventListener('pointermove', onPointerMove)
    }
  }, [])

  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden="true">
      <canvas ref={canvasRef} className="h-full w-full" />
    </div>
  )
}

const FEATURE_PILLARS = [
  { icon: DatabaseIcon, label: 'Multi-Source\nData Collection' },
  { icon: SparklesIcon, label: 'AI Filtering\n& Deduplication' },
  { icon: TagIcon, label: 'Auto & Manual\nAnnotation' },
  { icon: CheckCircle2Icon, label: 'QA Review\n& NAS Export' },
]

export function LoginPage() {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [rememberMe, setRememberMe] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [forgotInfo, setForgotInfo] = useState(false)
  const [loading, setLoading] = useState(false)
  const [theme, setThemeState] = useState<ThemeMode>(() => getTheme())
  const { login } = useAuth()
  const navigate = useNavigate()

  const toggleTheme = () => {
    const next: ThemeMode = theme === 'dark' ? 'light' : 'dark'
    setTheme(next)
    setThemeState(next)
  }

  useEffect(() => {
    const saved = localStorage.getItem(REMEMBERED_USER_KEY)
    if (saved) {
      setUsername(saved)
      setRememberMe(true)
    }
  }, [])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setForgotInfo(false)
    setLoading(true)

    try {
      const resp = await fetch('/api/v1/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ username: username.trim(), password }),
      })

      if (!resp.ok) {
        const data = await resp.json().catch(() => ({}))
        throw new Error(data.detail || `Login failed with status ${resp.status}`)
      }

      if (rememberMe) {
        localStorage.setItem(REMEMBERED_USER_KEY, username.trim())
      } else {
        localStorage.removeItem(REMEMBERED_USER_KEY)
      }

      const data = await resp.json()
      login(data.access_token, {
        id: data.user_id,
        username: data.username || username.trim(),
        role: data.role,
      })

      navigate('/')
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Login failed')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="dn-login-root relative flex min-h-screen w-full flex-col overflow-hidden lg:flex-row">
      {/* Top-right Dark / Light Mode Toggle */}
      <button
        type="button"
        onClick={toggleTheme}
        aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
        title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
        className="dn-login-card fixed right-5 top-5 z-30 flex items-center gap-2 rounded-full px-3.5 py-2 text-xs font-semibold shadow-md transition-transform hover:scale-105 cursor-pointer sm:right-7 sm:top-7"
      >
        {theme === 'dark' ? (
          <>
            <SunIcon className="size-4 text-amber-400" />
            <span>Light</span>
          </>
        ) : (
          <>
            <MoonIcon className="size-4 text-indigo-600" />
            <span>Dark</span>
          </>
        )}
      </button>

      {/* Ambient floating light orbs on the right side */}
      <div className="pointer-events-none absolute inset-0 hidden overflow-hidden lg:block" aria-hidden="true">
        <div className="dn-login-orb-1 absolute right-[10%] top-[8%] size-[380px] rounded-full" />
        <div className="dn-login-orb-2 absolute bottom-[6%] right-[18%] size-[420px] rounded-full" />
      </div>

      {/* Left Diagonal Dark-Tech Hero Backdrop */}
      <div className="dn-login-hero-bg dn-login-hero-clip relative flex w-full flex-col justify-between px-8 py-9 lg:absolute lg:inset-0 lg:px-14 lg:py-12 xl:px-20">
        <NeuralHeroCanvas />

        {/* Top-left Logo (Big Brand Header) */}
        <div className="dn-login-fade-up relative z-10 flex items-center gap-4">
          <div className="text-txt-button-invert">
            <DataNexusMark className="size-14 sm:size-16 lg:size-20" />
          </div>
          <div className="leading-tight">
            <div className="text-3xl font-extrabold tracking-tight sm:text-4xl lg:text-5xl">
              DATA <span className="dn-login-accent">NEXUS</span>
            </div>
          </div>
        </div>

        {/* Center 4 Workflow Pillars */}
        <div className="dn-login-fade-up relative z-10 my-10 w-full lg:my-auto lg:max-w-[44%] lg:pb-16">
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 lg:gap-5">
            {FEATURE_PILLARS.map(({ icon: Icon, label }) => (
              <div
                key={label}
                className="dn-login-feature-card flex flex-col items-center justify-center rounded-2xl px-4 py-6 text-center lg:px-5 lg:py-7"
              >
                <Icon className="dn-login-icon-gradient mb-3.5 size-8 stroke-[1.8] lg:size-9" />
                <span className="whitespace-pre-line text-sm font-semibold leading-snug lg:text-[15px]">
                  {label}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="relative z-10 hidden h-8 lg:block" />
      </div>

      {/* Right Column: Centered Sign-In Card */}
      <div className="relative z-20 flex flex-1 items-center justify-center px-5 py-10 lg:ml-[46%] lg:px-10">
        <div className="dn-login-card dn-login-fade-up w-full max-w-[clamp(400px,32vw,580px)] rounded-3xl p-8 sm:p-10 lg:p-12">
          {/* Card Header */}
          <div className="flex flex-col items-center text-center">
            <h2 className="text-[clamp(1.65rem,2.1vw,2.25rem)] font-extrabold tracking-tight">Welcome Back!</h2>
            <p className="dn-login-muted mt-1.5 text-[clamp(0.875rem,1vw,1.05rem)]">
              Sign in to access the Data Nexus platform
            </p>
          </div>

          {/* Form */}
          <form onSubmit={handleSubmit} className="mt-6 space-y-5">
            {error && (
              <div className="dn-login-error rounded-xl px-4 py-3 text-sm font-medium" role="alert">
                {error}
              </div>
            )}

            {forgotInfo && (
              <div className="dn-login-info rounded-xl px-4 py-3 text-sm">
                Password resets are managed by your workspace administrator under <strong>Team</strong> settings.
              </div>
            )}

            <div className="space-y-2">
              <label htmlFor="username" className="flex items-center gap-2 text-sm font-semibold lg:text-[15px]">
                <UserIcon className="dn-login-muted size-4" />
                <span>Username</span>
              </label>
              <input
                id="username"
                type="text"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="Enter your username"
                autoComplete="username"
                className="dn-login-input h-12 w-full rounded-xl px-4 text-base transition-all lg:h-[52px] lg:text-[16px]"
              />
            </div>

            <div className="space-y-2">
              <label htmlFor="password" className="flex items-center gap-2 text-sm font-semibold lg:text-[15px]">
                <LockIcon className="dn-login-muted size-4" />
                <span>Password</span>
              </label>
              <div className="relative">
                <input
                  id="password"
                  type={showPassword ? 'text' : 'password'}
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  autoComplete="current-password"
                  className="dn-login-input h-12 w-full rounded-xl pl-4 pr-12 text-base transition-all lg:h-[52px] lg:text-[16px]"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  className="dn-login-muted absolute inset-y-0 right-0 flex items-center px-3.5 hover:opacity-80"
                >
                  {showPassword ? <EyeOffIcon className="size-5" /> : <EyeIcon className="size-5" />}
                </button>
              </div>
            </div>

            <div className="flex items-center justify-between pt-1 text-sm lg:text-[15px]">
              <label className="flex cursor-pointer items-center gap-2.5 select-none">
                <input
                  type="checkbox"
                  checked={rememberMe}
                  onChange={(e) => setRememberMe(e.target.checked)}
                  className="size-4 rounded accent-primary cursor-pointer"
                />
                <span className="font-medium">Remember me</span>
              </label>

              <button
                type="button"
                onClick={() => setForgotInfo((prev) => !prev)}
                className="dn-login-link font-semibold hover:underline cursor-pointer"
              >
                Forgot password?
              </button>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="dn-login-submit mt-2 flex h-12 w-full items-center justify-center gap-2.5 rounded-xl text-base font-bold transition-all cursor-pointer lg:h-[54px] lg:text-lg"
            >
              <LogInIcon className="size-5" />
              <span>{loading ? 'Signing in...' : 'Sign In'}</span>
            </button>
          </form>
        </div>
      </div>
    </div>
  )
}

import fs from 'node:fs'
import path from 'node:path'

const SRC_DIR = path.resolve(import.meta.dirname, '..', 'src')
const ALLOWED_FILES = new Set([
  path.join(SRC_DIR, 'styles', 'redx-colors.css'),
  path.join(SRC_DIR, 'theme', 'redxColors.ts'),
])

// Allowed media-frame, photo-caption scrim, and annotation class palette exceptions
const ALLOWED_LINE_PATTERNS = [
  /rounded-lg border bg-black flex items-center justify-center/,
  /bg-gradient-to-t from-black\/80 to-transparent text-white/,
  /'#3B82F6', '#10B981', '#F59E0B'/,
  /'#6366F1', '#14B8A6', '#F97316'/,
]

// Alpha REDX tokens must never be combined with Tailwind /opacity modifiers (double-transparency)
const ALPHA_OPACITY_RE = /\b(?:ring-ring-(?:primary|secondary|red|green|yellow|purple)|(?:bg|text|border)-(?:bg-disabled|txt-disabled|line-disabled|backdrop))\/\d+/g

const RAW_COLOR_RE =
  /#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch)\([^)]+\)|\b(?:bg|text|border|ring|fill|stroke|divide|outline|from|to|via|accent|placeholder|shadow)-(?:slate|gray|zinc|neutral|stone|amber|lime|emerald|teal|cyan|sky|blue|indigo|violet|fuchsia|rose|white|black)(?:-[a-z0-9/]+)?\b|\bdark:[^\s"'`]+/g

const violations = []

function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const fullPath = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      walk(fullPath)
      continue
    }
    if (!/\.(ts|tsx|css)$/.test(entry.name) || ALLOWED_FILES.has(fullPath)) {
      continue
    }
    const lines = fs.readFileSync(fullPath, 'utf8').split('\n')
    lines.forEach((line, idx) => {
      if (ALLOWED_LINE_PATTERNS.some((rx) => rx.test(line))) return
      const matches = line.match(RAW_COLOR_RE)
      if (matches) {
        violations.push(`${path.relative(SRC_DIR, fullPath)}:${idx + 1}: ${matches.join(', ')}`)
      }
      const alphaMatches = line.match(ALPHA_OPACITY_RE)
      if (alphaMatches) {
        violations.push(`${path.relative(SRC_DIR, fullPath)}:${idx + 1}: alpha token with /opacity: ${alphaMatches.join(', ')}`)
      }
    })
  }
}

walk(SRC_DIR)

if (violations.length > 0) {
  console.error('Raw or non-REDX color usage detected outside redx-colors.css / redxColors.ts:')
  for (const v of violations) console.error(`  ${v}`)
  process.exit(1)
}

console.log('check:colors passed — zero raw colors outside REDX token files.')

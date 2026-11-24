const fs = require('fs')
const path = require('path')
const { execSync } = require('child_process')

const ROOT = process.cwd()
const TRACKER_PATH = path.join(ROOT, 'scripts', 'todo-tracker', 'todo-tracker.cjs')
const PROBE_PATH = path.join(ROOT, 'apps', 'web', 'src', 'todo-tracker-pattern-probe.ts')
const REPORT_DIR = path.join(ROOT, 'docs', 'todo-tracker')

function readFile(p) {
  return fs.readFileSync(p, 'utf8')
}

function extractRegexByType(sourceText) {
  const regexByType = new Map()
  const pattern = /regex:\s*\/((?:\\\/|[^\/])+)\/([gimsuy]*)\s*,\s*type:\s*"([A-Z0-9_]+)"/g

  let match
  while ((match = pattern.exec(sourceText)) !== null) {
    const src = match[1]
    const flags = match[2] || ''
    const type = match[3]
    if (!regexByType.has(type)) regexByType.set(type, [])
    regexByType.get(type).push({ src, flags })
  }

  return regexByType
}

function heuristicFromType(type) {
  return type
    .toLowerCase()
    .split('_')
    .join(' ')
    .replace(/\bpython\b/g, 'python')
}

function heuristicFromRegex(regexSource) {
  const cleaned = regexSource
    .replace(/\\b|\\s\*|\\s\+|\\s|\\w|\\d|\\.|\\/g, ' ')
    .replace(/\(\?:/g, ' ')
    .replace(/[\[\]\(\)\{\}\?\+\*\|\^\$,:;]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()

  const words = cleaned
    .split(' ')
    .map(w => w.trim())
    .filter(w => /^[a-zA-Z][a-zA-Z0-9_-]{2,}$/.test(w))

  return words.slice(0, 8).join(' ')
}

function regexToCandidate(regexSource) {
  const withoutEscapes = regexSource
    .replace(/\\b|\\A|\\Z|\^|\$/g, ' ')
    .replace(/\\s\*|\\s\+|\\s/g, ' ')
    .replace(/\\d\+|\\d/g, '123')
    .replace(/\\w\+|\\w/g, 'word')
    .replace(/\\\//g, '/')

  const simplifiedGroups = withoutEscapes
    .replace(/\(\?:([^)]*)\)/g, '$1')
    .replace(/\(([^)]*)\)/g, '$1')
    .split('|')[0]

  const cleaned = simplifiedGroups
    .replace(/\[[^\]]*\]/g, 'x')
    .replace(/[{}?+*().,;:]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()

  if (!cleaned) return ''
  return cleaned.slice(0, 180)
}

function testRegexViability(regexByType) {
  const covered = new Set()
  const missing = []

  for (const [type, regexList] of regexByType.entries()) {
    let matched = false
    for (const item of regexList) {
      let re
      try {
        re = new RegExp(item.src, item.flags)
      } catch (e) {
        continue
      }

      const c1 = regexToCandidate(item.src)
      const c2 = heuristicFromRegex(item.src)
      const c3 = `${heuristicFromType(type)} ${c1}`.trim()
      const candidates = [c1, c2, c3, item.src].filter(Boolean)

      for (const candidate of candidates) {
        if (re.test(candidate)) {
          matched = true
          break
        }
      }

      if (matched) break
    }

    if (matched) covered.add(type)
    else missing.push(type)
  }

  return { covered, missing: missing.sort() }
}

function buildProbeContent(targetTypes, regexByType, mode) {
  const lines = []
  lines.push('// AUTO-GENERATED PROBE FILE FOR TODO TRACKER PATTERN COVERAGE VERIFICATION')
  lines.push('// Safe to regenerate/delete.')
  lines.push('')

  let i = 0
  for (const type of targetTypes) {
    i += 1
    const regexSamples = regexByType.get(type) || []
    const firstRegex = regexSamples.length > 0 ? regexSamples[0].src : ''
    const fromRegex = firstRegex ? heuristicFromRegex(firstRegex) : ''
    const fromType = heuristicFromType(type)

    let payload = fromRegex || fromType || type
    if (!payload || payload.length < 3) payload = type

    if (mode === 'raw-regex' && firstRegex) {
      payload = firstRegex.replace(/\\\//g, '/')
    }

    if (mode === 'type-and-regex' && firstRegex) {
      payload = `${fromType} ${firstRegex.replace(/\\\//g, '/')}`
    }

    lines.push(`// TYPE: ${type}`)
    lines.push(`export const probe_${i}_${type} = ${JSON.stringify(payload)};`)

    // Add a comment variant as some patterns are comment-oriented
    lines.push(`// ${payload}`)
    lines.push('')
  }

  return lines.join('\n')
}

function runTrackerOnProbe() {
  execSync('node scripts/todo-tracker/todo-tracker.cjs --exit-code=never --focus=apps/web/src/todo-tracker-pattern-probe.ts --format=json --summary --no-console', {
    cwd: ROOT,
    stdio: 'inherit'
  })
}

function getLatestReportPath() {
  const candidates = fs
    .readdirSync(REPORT_DIR)
    .filter(f => f.startsWith('Comprehensive_TODO_Analysis_') && f.endsWith('.json'))

  let latestFile = null
  let latestMtime = -1
  for (const file of candidates) {
    const mtime = fs.statSync(path.join(REPORT_DIR, file)).mtimeMs
    if (mtime > latestMtime) {
      latestMtime = mtime
      latestFile = file
    }
  }

  if (!latestFile) throw new Error('No TODO tracker report found')
  return path.join(REPORT_DIR, latestFile)
}

function getDetectedTypes(reportPath) {
  const report = JSON.parse(readFile(reportPath))
  const issues = Array.isArray(report.issues) ? report.issues : []
  return [...new Set(issues.map(i => i.type).filter(Boolean))].sort()
}

function main() {
  const trackerSource = readFile(TRACKER_PATH)
  const regexByType = extractRegexByType(trackerSource)
  const declaredTypes = [...regexByType.keys()].sort()

  const regexCheck = testRegexViability(regexByType)
  console.log('regex_viability_total=' + declaredTypes.length)
  console.log('regex_viability_covered=' + regexCheck.covered.size)
  console.log('regex_viability_missing=' + regexCheck.missing.length)
  if (regexCheck.missing.length > 0) {
    console.log('regex_viability_missing_types=')
    console.log(regexCheck.missing.join('\n'))
  }

  const modes = ['keywords', 'raw-regex', 'type-and-regex']
  let covered = new Set()
  let missing = [...declaredTypes]

  for (const mode of modes) {
    const probe = buildProbeContent(missing, regexByType, mode)
    fs.writeFileSync(PROBE_PATH, probe)

    runTrackerOnProbe()

    const reportPath = getLatestReportPath()
    const detected = getDetectedTypes(reportPath)
    for (const t of detected) covered.add(t)

    missing = declaredTypes.filter(t => !covered.has(t))
    console.log(`mode=${mode} covered=${covered.size} missing=${missing.length}`)

    if (missing.length === 0) break
  }

  console.log('scanner_declared_types=' + declaredTypes.length)
  console.log('scanner_covered_types=' + covered.size)
  if (missing.length > 0) {
    console.log('scanner_missing_types=' + missing.length)
    console.log(missing.join('\n'))
  } else {
    console.log('all_scanner_pattern_types_covered=true')
  }
}

main()

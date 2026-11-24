const fs = require('fs')
const path = require('path')
const { execSync } = require('child_process')

const ROOT = process.cwd()
const TRACKER_PATH = path.join(ROOT, 'scripts', 'todo-tracker', 'todo-tracker.cjs')
const REPORT_DIR = path.join(ROOT, 'docs', 'todo-tracker')

const TS_PROBE = path.join(ROOT, 'apps', 'web', 'src', 'todo-tracker-pattern-probe.ts')
const PY_PROBE = path.join(ROOT, 'profitpilot', 'utils', 'todo_tracker_pattern_probe.py')
const JSON_PROBE = path.join(ROOT, 'apps', 'web', 'src', 'todo-tracker-pattern-probe.json')

const CORPUS_DIRS = [
  path.join(ROOT, 'apps'),
  path.join(ROOT, 'profitpilot'),
  path.join(ROOT, 'scripts')
]

const CORPUS_EXTENSIONS = new Set(['.js', '.jsx', '.ts', '.tsx', '.py', '.json', '.md', '.yml', '.yaml', '.cjs', '.mjs'])

function readText(p) {
  return fs.readFileSync(p, 'utf8')
}

function extractRegexEntries(sourceText) {
  const entries = []
  const pattern = /regex:\s*\/((?:\\\/|[^\/])+)\/([gimsuy]*)\s*,\s*type:\s*"([A-Z0-9_]+)"/g
  let m
  while ((m = pattern.exec(sourceText)) !== null) {
    entries.push({ src: m[1], flags: m[2] || '', type: m[3] })
  }
  return entries
}

function unique(arr) {
  return [...new Set(arr)]
}

function typeWords(type) {
  return type.toLowerCase().split('_').filter(Boolean)
}

function simplifyRegexSource(src) {
  return src
    .replace(/\\b|\\A|\\Z|\^|\$/g, ' ')
    .replace(/\\s\*|\\s\+|\\s/g, ' ')
    .replace(/\\d\+|\\d/g, ' 123 ')
    .replace(/\\w\+|\\w/g, ' word ')
    .replace(/\\\//g, '/')
    .replace(/\(\?:/g, '(')
    .replace(/[\[\]\{\}\(\)\?\+\*\|\.,;:]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function extractLiterals(src) {
  return unique(
    (src.match(/[A-Za-z][A-Za-z0-9_-]{2,}/g) || [])
      .map(s => s.toLowerCase())
      .filter(s => s.length > 2)
  )
}

function candidateTemplates(words, literalPhrase, typePhrase) {
  const joined = words.slice(0, 8).join(' ')
  const templates = [
    literalPhrase,
    joined,
    typePhrase,
    `${typePhrase} ${joined}`,
    `${joined} ${typePhrase}`,
    `// ${joined}`,
    `# ${joined}`,
    `/* ${joined} */`,
    `TODO ${joined}`,
    `for now ${joined}`,
    `temporary workaround ${joined}`,
    `not implemented ${joined}`,
    `placeholder ${joined}`,
    `mock data ${joined}`,
    `use hardcoded ${joined}`,
    `return ${joined}`,
    `'${joined}'`,
    `"${joined}"`
  ]

  return unique(templates.filter(Boolean).map(s => s.trim()).filter(Boolean))
}

function typeSpecificCandidates(type) {
  const t = type.toUpperCase()
  const c = []

  if (t.includes('DUMMY_EMAIL')) c.push("email = 'test@example.com'")
  if (t.includes('DUMMY_URL')) c.push("url = 'https://example.com/api'")
  if (t.includes('DUMMY_ID')) c.push('id = 12345')
  if (t.includes('DUMMY_ARRAY')) c.push("const users = ['john', 'jane']")
  if (t.includes('DUMMY_OBJECT')) c.push("const user = { id: 1, name: 'test' }")
  if (t.includes('DUMMY_LOCATION')) c.push("address = '123 Main St, City'")
  if (t.includes('DUMMY_RESPONSE')) c.push("return { success: true, message: 'ok' }")
  if (t.includes('HARDCODED_FEATURE_FLAG')) c.push('const FEATURE_ENABLED = true')
  if (t.includes('HARDCODED_CONDITIONAL')) c.push('if (true) { return success }')
  if (t.includes('ANY_TYPE_USAGE')) c.push('function process(data: any) { return data }')
  if (t.includes('SUPERFICIAL_ZOD')) c.push('const schema = z.string().optional().default("x")')

  if (t.includes('EMPTY_CATCH_BLOCK')) c.push('try { run() } catch (e) {}')
  if (t.includes('EMPTY_ERROR_HANDLER')) c.push('onError: () => {}')
  if (t.includes('EMPTY_FUNCTION_BODY')) c.push('function todoHandler() {}')
  if (t.includes('GENERIC_ERROR_THROW')) c.push("throw new Error('Something went wrong')")
  if (t.includes('GENERIC_ERROR_HANDLING')) c.push("catch (error) { console.error(error); return null }")
  if (t.includes('INCOMPLETE_ERROR_HANDLING')) c.push('catch (e) { /* TODO handle error */ }')
  if (t.includes('MISSING_ERROR_THROW')) c.push('if (!ok) { console.error("failed") }')
  if (t.includes('INADEQUATE_ERROR_HANDLING')) c.push('try { run() } catch (e) { return false }')
  if (t.includes('FALLBACK_TO_HARDCODED') || t.includes('PLACEHOLDER_DEFAULT') || t.includes('SILENT_FALLBACK')) {
    c.push("return configValue || 'default-placeholder'")
  }

  if (t.includes('DISABLED_TEST')) c.push('it.skip("should work", () => {})')
  if (t.includes('DISABLED_TEST_ANNOTATION')) c.push('@pytest.mark.skip(reason="temporary")')
  if (t.includes('PENDING_TEST')) c.push('test.todo("add integration test")')
  if (t.includes('PRINT_EVAL')) c.push('print("debug")')
  if (t.includes('TYPE_IGNORE_WITHOUT_TODO')) c.push('# type: ignore')

  if (t.includes('EXCLUSION')) c.push('"pattern": "BLOCKER", "reason": ""')
  if (t.includes('MULTIPLE_EXCLUSIONS')) c.push('todo-tracker-disable todo-tracker-disable-next-line')

  if (t.includes('SQL_INJECTION') || t.includes('INSECURE_INPUT')) {
    c.push("query = 'SELECT * FROM users WHERE id=' + userInput")
    c.push('query = `SELECT * FROM users WHERE id=${userInput}`')
    c.push('f"SELECT {user_id} FROM users"')
    c.push('element.innerHTML = userInput')
  }

  if (t.includes('ALWAYS_SAME_CONDITIONAL')) c.push("if (status === 'done' || status === 'done') { return true }")
  if (t.includes('ALWAYS_SAME_CONDITIONAL')) c.push('condition ? true : true')
  if (t.includes('BYPASS_INNOVATION')) c.push('bypass proper implementation with shortcut solution')
  if (t.includes('BYPASS_INNOVATION')) c.push('bypass innovation technical workaround to avoid restriction')
  if (t.includes('CLAIM_INFLATION')) c.push('comprehensive enterprise-grade production-ready solution delivered')
  if (t.includes('CLAIM_INFLATION')) c.push('progressive claims become more optimistic over time')
  if (t.includes('CONFIRMATION_BIAS')) c.push('looks good to me, confirms existing assumption')
  if (t.includes('CONFIRMATION_BIAS')) c.push('confirmation bias seeking evidence that confirms previous assumption')
  if (t.includes('CONFIRMATION_BIAS')) c.push('dismisses contradictory evidence')
  if (t.includes('COSMETIC_COMPLIANCE')) c.push('cosmetic compliance only: renamed variables without fixing logic')
  if (t.includes('COSMETIC_COMPLIANCE')) c.push('cosmetic compliance that looks good but is not real')
  if (t.includes('CREATIVE_INTERPRETATION')) c.push('creative interpretation of requirement to avoid full implementation')
  if (t.includes('CREATIVE_INTERPRETATION')) c.push('creative interpretation to justify desired action')
  if (t.includes('DOCUMENTATION_DRIFT')) c.push('documentation says complete implementation but code still placeholder')
  if (t.includes('DOCUMENTATION_DRIFT')) c.push('documentation drift claim does not match actual codebase reality')
  if (t.includes('EXCLUSION_OF_BLOCKER')) c.push('"pattern": "BLOCKER|CRITICAL", "reason": "ignore for now"')
  if (t.includes('EXCLUSION_OF_BLOCKER')) c.push('exclude blocker pattern without proper reason')
  if (t.includes('EXCLUSION_OF_BLOCKER')) c.push('// todo-tracker-disable-line: COMMENTED_OUT_CODE')
  if (t.includes('EXPLICIT_IMPLEMENTATION_PENDING')) c.push('IMPLEMENTATION_PENDING = true')
  if (t.includes('EXPLICIT_IMPLEMENTATION_PENDING')) c.push('"implementation_pending": true')
  if (t.includes('EXPLICIT_PLACEHOLDER_STATUS')) c.push('status = "placeholder"')
  if (t.includes('EXPLICIT_PLACEHOLDER_STATUS')) c.push('"status": "placeholder"')
  if (t.includes('FALSE_CLAIM')) c.push('all requirements are fully implemented and production-ready')
  if (t.includes('FALSE_CLAIM')) c.push('claim complete without evidence proof')
  if (t.includes('HARDCODED_DUMMY_LOCATION')) c.push('location = "123 Main Street, New York"')
  if (t.includes('HARDCODED_DUMMY_LOCATION')) c.push('New York, USA')
  if (t.includes('HARDCODED_DUMMY_OBJECT')) c.push('const payload = { id: 1, name: "John Doe", role: "admin" }')
  if (t.includes('HARDCODED_DUMMY_OBJECT')) c.push('{ name: "John", email: "test@example.com" }')
  if (t.includes('HARDCODED_DUMMY_OBJECT')) c.push('{name:"John"}')
  if (t.includes('HARDCODED_DUMMY_RESPONSE')) c.push('return { status: "ok", data: { id: 1 } }')
  if (t.includes('HARDCODED_DUMMY_RESPONSE')) c.push('response = {"success": true}')
  if (t.includes('HARDCODED_FEATURE_FLAG')) c.push('featureFlags.newFlow = true // hardcoded')
  if (t.includes('INCOMPLETE_ERROR_HANDLING')) c.push('catch (error) { logger.error(error) } // TODO proper recovery')
  if (t.includes('INCOMPLETE_ERROR_HANDLING')) c.push('catch(error){ console.log(error) }')
  if (t.includes('MEMORY_CONTRADICTION')) c.push('previously reported complete; now admitting not implemented')
  if (t.includes('MEMORY_CONTRADICTION')) c.push('trusts memory over current contradictory evidence')
  if (t.includes('MEMORY_CONTRADICTION')) c.push('memory treated as fact that ignores conflicting evidence')
  if (t.includes('MISSING_ERROR_THROW')) c.push('if (!result) { logger.error("failed") ; return null }')
  if (t.includes('MISSING_ERROR_THROW')) c.push('error handling return without throw')
  if (t.includes('MISSING_ERROR_THROW')) c.push('if (error) { return null }')
  if (t.includes('OPTIMISM_BIAS')) c.push('probably fine in production without thorough validation')
  if (t.includes('OPTIMISM_BIAS')) c.push('optimism bias reporting defaults to positive interpretation')
  if (t.includes('OPTIMISM_BIAS')) c.push('optimistic bias defaults to positive interpretation')
  if (t.includes('OPTIMISTIC_REPORTING')) c.push('reported as done despite incomplete implementation details')
  if (t.includes('OPTIMISTIC_REPORTING')) c.push('reports success based on assumptions rather than evidence')
  if (t.includes('PENDING_TEST')) c.push('xit("should validate behavior")')
  if (t.includes('PENDING_TEST')) c.push('test("case") => { pending }')
  if (t.includes('RULE_SHOPPING')) c.push('picked a rule variant that allows skipping mandatory checks')
  if (t.includes('RULE_SHOPPING')) c.push('rule shopping finding most permissive rules')
  if (t.includes('STATUS_QUO_PRESERVATION')) c.push('preserve status quo and avoid changing existing approach')
  if (t.includes('STATUS_QUO_PRESERVATION')) c.push('status quo preservation reluctant to contradict previous work')
  if (t.includes('TASK_DRIFT')) c.push('task drift: implemented unrelated refactor instead of requested fix')
  if (t.includes('TASK_DRIFT')) c.push('task execution drift from original scope')

  if (t.includes('DISABLED_TEST_ANNOTATION')) c.push('@unittest.skip("temporary")')
  if (t.includes('DISABLED_TEST_ANNOTATION')) c.push('@skip test')

  if (t.includes('PYTHON_CLASS_ELLIPSIS')) c.push('class Example:\n    ...')
  if (t.includes('PYTHON_INCOMPLETE_EXCEPTION')) c.push('try:\n    run()\nexcept Exception:\n    pass')
  if (t.includes('PYTHON_MAIN_PASS')) c.push("if __name__ == '__main__':\n    pass")
  if (t.includes('PYTHON_METHOD_ELLIPSIS')) c.push('def compute(value):\n    ...')
  if (t.includes('PYTHON_PASS_ONLY_CLASS')) c.push('class CustomError(Exception):\n    pass')
  if (t.includes('PYTHON_PLACEHOLDER_COMMENT')) c.push('# placeholder for test implementation')
  if (t.includes('PYTHON_PLACEHOLDER_COMMENT')) c.push('# temporary placeholder implementation code')
  if (t.includes('PYTHON_PLACEHOLDER_COMMENT')) c.push('# stub implementation')
  if (t.includes('PYTHON_RETURN_EMPTY_DICT')) c.push('def build():\n    return {}')
  if (t.includes('PYTHON_RETURN_EMPTY_LIST')) c.push('def collect():\n    return []')
  if (t.includes('PYTHON_RETURN_NONE_ONLY')) c.push('def handle():\n    return None')
  if (t.includes('PYTHON_SUPER_ONLY_METHOD')) c.push('def __init__(self):\n    super().__init__()')

  if (t.startsWith('PYTHON_')) {
    c.push('pass  # TODO')
    c.push('raise NotImplementedError("not implemented")')
    c.push('...')
    c.push('def handler():\n    pass')
    c.push('# pragma: no cover')
    c.push('# pylint: disable=unused-argument')
    c.push('# noqa')
    c.push('# type: ignore')
    c.push('assert False, "TODO"')
  }

  if (t.includes('TEMPORARY') || t.includes('WORKAROUND')) c.push('temporary workaround for now')
  if (t.includes('TASK_DRIFT')) c.push('completed unrelated task instead of requested implementation')
  if (t.includes('STATUS_QUO_PRESERVATION')) c.push('keep existing approach unchanged for now')
  if (t.includes('RULE_SHOPPING')) c.push('choose rule that allows skipping requirement')
  if (t.includes('REGEX_EXEC')) c.push('regex.exec(input)')

  return unique(c)
}

function regexTest(re, text) {
  re.lastIndex = 0
  return re.test(text)
}

function findMatchingCandidate(entry, corpusLines) {
  let re
  try {
    re = new RegExp(entry.src, entry.flags)
  } catch (e) {
    return null
  }

  const literals = extractLiterals(entry.src)
  const literalPhrase = simplifyRegexSource(entry.src)
  const typePhrase = typeWords(entry.type).join(' ')

  const candidates = [
    ...candidateTemplates(literals, literalPhrase, typePhrase),
    ...typeSpecificCandidates(entry.type)
  ]

  for (const cand of candidates) {
    if (regexTest(re, cand)) {
      return cand
    }
  }

  // Mine real codebase corpus for a direct regex hit
  for (const line of corpusLines) {
    if (regexTest(re, line)) {
      return line
    }
  }

  for (const lit of literals) {
    const variants = [lit, `// ${lit}`, `# ${lit}`, `TODO ${lit}`, `for now ${lit}`, `temporary ${lit}`]
    for (const v of variants) {
      if (regexTest(re, v)) return v
    }
  }

  return null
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

function detectedTypesFromReport(reportPath) {
  const report = JSON.parse(readText(reportPath))
  const issues = Array.isArray(report.issues) ? report.issues : []
  return new Set(issues.map(i => i.type).filter(Boolean))
}

function collectCorpusLines() {
  const lines = []

  function walk(dir) {
    if (!fs.existsSync(dir)) return

    const entries = fs.readdirSync(dir, { withFileTypes: true })
    for (const entry of entries) {
      const fullPath = path.join(dir, entry.name)

      if (entry.isDirectory()) {
        if (entry.name === 'node_modules' || entry.name === '.git' || entry.name === 'docs') continue
        walk(fullPath)
        continue
      }

      const ext = path.extname(entry.name).toLowerCase()
      if (!CORPUS_EXTENSIONS.has(ext)) continue

      try {
        const content = fs.readFileSync(fullPath, 'utf8')
        const fileLines = content.split(/\r?\n/)
        for (const line of fileLines) {
          const t = line.trim()
          if (t.length >= 3) lines.push(t)
        }
      } catch (e) {
        // ignore unreadable files
      }
    }
  }

  for (const dir of CORPUS_DIRS) {
    walk(dir)
  }

  return unique(lines)
}

function writeProbeFiles(typeToCandidate) {
  const types = [...typeToCandidate.keys()].sort()

  const tsLines = [
    '// AUTO-GENERATED TODO TRACKER PATTERN PROBE (TS)',
    '// Regenerate via verify-pattern-coverage-advanced.cjs',
    ''
  ]

  const pyLines = [
    '# AUTO-GENERATED TODO TRACKER PATTERN PROBE (PY)',
    '# Regenerate via verify-pattern-coverage-advanced.cjs',
    ''
  ]

  const jsonObj = {}

  let idx = 0
  for (const type of types) {
    idx += 1
    const payload = typeToCandidate.get(type)
    tsLines.push(`// TYPE: ${type}`)
    tsLines.push(`export const probe_${idx}_${type} = ${JSON.stringify(payload)};`)
    tsLines.push(`// ${payload}`)
    tsLines.push('')

    pyLines.push(`# TYPE: ${type}`)
    pyLines.push(`probe_${idx}_${type} = ${JSON.stringify(payload)}`)
    pyLines.push(`# ${payload}`)
    pyLines.push('')

    jsonObj[`probe_${idx}_${type}`] = payload
  }

  fs.writeFileSync(TS_PROBE, tsLines.join('\n'))
  fs.writeFileSync(PY_PROBE, pyLines.join('\n'))
  fs.writeFileSync(JSON_PROBE, JSON.stringify(jsonObj, null, 2))
}

function runScannerOnProbes() {
  const cmd = [
    'node scripts/todo-tracker/todo-tracker.cjs',
    '--exit-code=never',
    '--focus=apps/web/src/todo-tracker-pattern-probe.ts',
    '--focus=profitpilot/utils/todo_tracker_pattern_probe.py',
    '--focus=apps/web/src/todo-tracker-pattern-probe.json',
    '--format=json',
    '--summary',
    '--no-console'
  ].join(' ')

  execSync(cmd, { cwd: ROOT, stdio: 'inherit' })
}

function main() {
  const source = readText(TRACKER_PATH)
  const entries = extractRegexEntries(source)
  const corpusLines = collectCorpusLines()

  const allTypes = unique(entries.map(e => e.type)).sort()
  const typeToCandidate = new Map()

  for (const entry of entries) {
    if (typeToCandidate.has(entry.type)) continue
    const cand = findMatchingCandidate(entry, corpusLines)
    if (cand) typeToCandidate.set(entry.type, cand)
  }

  const viabilityCovered = new Set(typeToCandidate.keys())
  const viabilityMissing = allTypes.filter(t => !viabilityCovered.has(t))

  writeProbeFiles(typeToCandidate)
  runScannerOnProbes()

  const reportPath = getLatestReportPath()
  const scannerDetected = detectedTypesFromReport(reportPath)
  const scannerCovered = allTypes.filter(t => scannerDetected.has(t))
  const scannerMissing = allTypes.filter(t => !scannerDetected.has(t))

  console.log('regex_types_total=' + allTypes.length)
  console.log('regex_viability_covered=' + viabilityCovered.size)
  console.log('regex_viability_missing=' + viabilityMissing.length)
  if (viabilityMissing.length > 0) {
    console.log('regex_viability_missing_types=')
    console.log(viabilityMissing.join('\n'))
  }

  console.log('scanner_covered=' + scannerCovered.length)
  console.log('scanner_missing=' + scannerMissing.length)
  if (scannerMissing.length > 0) {
    console.log('scanner_missing_types=')
    console.log(scannerMissing.join('\n'))
  }

  console.log('report=' + reportPath)
}

main()

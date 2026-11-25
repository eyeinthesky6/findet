#!/usr/bin/env node

// TODO Tracker
// Scans codebase for TODO markers, deceptive language patterns, incomplete implementations,
// commented out code, and lazy coding patterns

// ============================================================================
// ⚠️  IMPORTANT: EXCLUSION PATTERNS WARNING
// ============================================================================
//
// DO NOT MODIFY EXCLUSION PATTERNS IN THIS FILE!
//
// All exclusion patterns should be configured via:
//   - .todo-tracker.config.js (project root) - Recommended
//   - .todo-tracker.exclude (simple line-based format)
//   - .todo-tracker.exclusions.json (JSON format)
//   - Command line flags (--include, --exclude)
//
// The exclusion patterns defined below are DEFAULT patterns only.
// They can be overridden by configuration files.
//
// To add project-specific exclusions:
//   1. Create/edit .todo-tracker.config.js in project root
//   2. Add patterns to exclude.custom array
//   3. See scripts/todo-tracker/docs/CONFIG_GUIDE.md for details
//
// Modifying exclusion patterns in this core file will:
//   - Break when the script is updated
//   - Make it harder to maintain project-specific exclusions
//   - Violate separation of concerns
//
// ============================================================================

const fs = require("fs")
const path = require("path")
const { execFileSync } = require("child_process")
const crypto = require("crypto")

// Try to load AST parser (optional - falls back to regex if not available)
let parser = null
try {
  parser = require("@typescript-eslint/parser")
  parser.available = true
} catch (e) {
  parser = { available: false }
}

const AST_SUPPORTED_EXTENSIONS = new Set(['.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs'])

const FAST_SCAN_HINT_TOKENS = [
  'todo',
  'fixme',
  'hack',
  'xxx',
  'tbd',
  'tbc',
  'nyi',
  'wip',
  'not implemented',
  'not finished',
  'not complete',
  'incomplete',
  'unfinished',
  'would need',
  'would require',
  'should be implemented',
  'full implementation',
  'implementation_pending',
  'placeholder',
  'stub',
  'mock',
  'dummy',
  'fake',
  'pretend',
  'simulated',
  'synthetic',
  'temporary',
  'workaround',
  'for now',
  'quick fix',
  'quick hack',
  'minimal',
  'simplified',
  'fallback',
  'bypass',
  'skipped',
  'skipping',
  'disabled',
  'disabling',
  'ignored',
  'ignoring',
  'override',
  'hardcoded',
  'hard-coded',
  'deprecated',
  'obsolete',
  'legacy',
  'no-verify',
  'no check',
  'lorem ipsum',
  'example.com',
  'password',
  'secret',
  'credential',
  'api_key',
  'api-key',
  'token',
  'not available',
  'coming soon',
  'future work',
  'future sprint',
  'future release',
  'known issue',
  'basic version',
  'basic implementation',
  'copy paste',
  'copy-paste',
  'edge case',
]
const FAST_SCAN_HINT_REGEXES = [
  /return\s+(?:null|undefined|None|True|False|true|false|\[\]|\{\}|NotImplemented)/i,
  /^\s*pass\s*(?:#.*)?$/im,
  /raise\s+NotImplementedError/i,
  /throw\s+new\s+Error/i,
  /panic!?\s*\(/i,
  /abort\s*\(/i,
  /z\.(?:string|number|boolean|object)\s*\(/i,
  /(?:it|test|describe|context)\.(?:skip|only|todo)/i,
  /@(?:deprecated|skip|ignore|disabled)/i,
  /console\.|debugger/i,
  /todo-tracker-disable/i,
  /SELECT\s+\*/i,
  /\b(?:timeout|delay|retry|max|min|limit|threshold)\s*[:=]\s*\d+/i,
  /\b(?:maybe|probably|possibly|could be|might be|seems like|appears to be|seems complete|appears complete|looks complete|probably works|maybe works|possibly works)\b/i,
]
const COMMENTED_CODE_HINT_REGEX =
  /^\s*(?:\/\/|#)\s*(?:export\s+|async\s+)?(?:function|class|const|let|var|if|for|while|return|throw|def|import|await|<)/im
const EXPLICIT_LINE_HINT_REGEX = /(?:\b(?:TODO|FIXME|HACK|XXX|TBD|TBC|NYI|WIP)\b|\bP\d+-BUG-FIX\b|\[(?:WIP|STUB|TODO|FIXME|HACK|XXX|BUG))/i
const DECEPTIVE_LINE_HINT_REGEX =
  /\b(?:TODO|FIXME|HACK|XXX|BUG|TBD|TBC|NYI|WIP|for now|would need|would require|should be|not hardcoded|not implemented|unsupported|full implementation|partial|future|planned|basic version|first version|mvp|simple|minimal|placeholder|stub|mock|dummy|fake|hardcoded|hard-coded|password|secret|credential|token|api[_-]?key|sql|injection|except|catch|missing|skip|skipped|skipping|only|deprecated|legacy|old|magic number|workaround|quick fix|quick hack|duplicate|copy paste|copy-paste|complex|disabled|slow|n\+1|edge case|notimplemented|ellipsis|done|complete|finished|ready|overreport|overconfidence|without verification|without evidence|without proof|no-verify|bypass|circumvent|override|shortcut|known issue|source attribution|success|fallback|default|assume|assuming|assumption|limitation|seems|appears|probably|maybe|possibly|could be|might be|works but|production would use|proper implementation would|in a real implementation|temporary for build)\b|return\s+(?:success|ok|filled|placed|complete|completed|null|undefined|None|True|False|true|false|\[\]|\{\}|NotImplemented)|raise\s+NotImplementedError|throw\s+new\s+Error|panic!?\s*\(|abort\s*\(|z\.(?:string|number|boolean|object)\s*\(|(?:it|test|describe|context)\.(?:skip|only|todo)|@(?:deprecated|skip|ignore|disabled)|console\.|debugger|SELECT\s+\*/i
const TEMPORARY_LINE_HINT_REGEX =
  /\b(?:temporarily disabled|temp disabled|disabled temporarily|quick fix|quick hack|temporary fix|workaround|for now|placeholder|stub|mock|temporary|temp)\b|console\.|debugger|alert\s*\(|print\s*\(|logging\.|logger\.|System\.out\.|fmt\.Print|println!\s*\(|debug\s*\(|dump\s*\(|trace\s*\(/i
const INCOMPLETE_LINE_HINT_REGEX =
  /\b(?:not implemented|not yet implemented|temporarily unavailable|coming soon|TODO|FIXME|HACK|XXX|BUG|implement|complete|stub|placeholder|incomplete|not finished|abort|exit|panic|unimplemented|todo!|NotImplemented|no cover|type:\s*ignore|pylint:\s*disable|noqa|work in progress|unfinished|return\s+None|return\s+null|return\s+undefined|return\s+\[\]|return\s+\{\}|pass)\b|throw\s+new\s+Error|raise\s+(?:NotImplementedError|RuntimeError|ValueError)|fatalError\s*\(|preconditionFailure\s*\(|z\.(?:string|number|boolean|object)\s*\(/i

function hasFastScanHint(content) {
  const lowerContent = content.toLowerCase()
  if (FAST_SCAN_HINT_TOKENS.some(token => lowerContent.includes(token))) {
    return true
  }
  if (FAST_SCAN_HINT_REGEXES.some(regex => regex.test(content))) {
    return true
  }
  COMMENTED_CODE_HINT_REGEX.lastIndex = 0
  return COMMENTED_CODE_HINT_REGEX.test(content)
}

// Cache directory for parsed ASTs
const CACHE_DIR = process.env.TODO_TRACKER_CACHE_DIR
  ? path.resolve(process.env.TODO_TRACKER_CACHE_DIR)
  : path.join(process.cwd(), '.todo-tracker-cache')

// Ensure cache directory exists
if (!fs.existsSync(CACHE_DIR)) {
  try {
    fs.mkdirSync(CACHE_DIR, { recursive: true })
  } catch (e) {
    // Cache directory creation failed, will continue without caching
  }
}

// === AST PARSER FUNCTIONS ===
// Functions for parsing code files using AST (Abstract Syntax Tree) for better comment extraction
// Falls back to regex parsing if AST parser is not available

function getCacheFilePath(filePath) {
  const key = crypto
    .createHash('sha1')
    .update(path.resolve(filePath))
    .digest('hex')
  return path.join(CACHE_DIR, `${key}.json`)
}

// Get cached AST if available
function getCachedAST(filePath) {
  if (!fs.existsSync(CACHE_DIR)) return null

  try {
    const cacheFile = getCacheFilePath(filePath)

    if (fs.existsSync(cacheFile)) {
      const sourceStats = fs.statSync(filePath)
      const cached = JSON.parse(fs.readFileSync(cacheFile, 'utf8'))

      // Cache is valid if source file stat metadata matches
      if (
        cached &&
        cached.sourceMtimeMs === sourceStats.mtimeMs &&
        cached.sourceSize === sourceStats.size
      ) {
        return cached.ast
      }
    }
  } catch (e) {
    // Cache read failed, continue without cache
  }

  return null
}

// Cache AST
function setCachedAST(filePath, ast) {
  if (!fs.existsSync(CACHE_DIR)) return

  try {
    const sourceStats = fs.statSync(filePath)
    const cacheFile = getCacheFilePath(filePath)
    fs.writeFileSync(cacheFile, JSON.stringify({
      ast,
      sourceMtimeMs: sourceStats.mtimeMs,
      sourceSize: sourceStats.size,
      timestamp: Date.now()
    }))
  } catch (e) {
    // Cache write failed, continue without cache
  }
}

const SCAN_CACHE_VERSION = "todo-tracker-clean-file-cache-v2"

function getScanCacheFilePath(filePath) {
  const key = crypto
    .createHash('sha1')
    .update(`scan:${path.resolve(filePath)}`)
    .digest('hex')
  return path.join(CACHE_DIR, `${key}.scan.json`)
}

function getFileStatFingerprint(filePath) {
  try {
    const stat = fs.statSync(filePath)
    return {
      mtimeMs: stat.mtimeMs,
      size: stat.size,
    }
  } catch (e) {
    return null
  }
}

function getScanCacheContext(rootDir) {
  const configStat = getFileStatFingerprint(configFile)
  const exclusionStat = getFileStatFingerprint(path.join(rootDir, '.todo-tracker.exclusions.json'))
  const scriptStat = getFileStatFingerprint(__filename)
  return crypto
    .createHash('sha1')
    .update(JSON.stringify({
      version: SCAN_CACHE_VERSION,
      scriptStat,
      configPath,
      configStat,
      exclusionStat,
      includeDebug,
      includeConfigs,
      includeScripts,
      includeTestFixtures,
      checkExclusions,
      includeMd,
      priorityFilter,
      categoryFilter,
      typeFilter: [...typeFilter].sort(),
      includeBlame,
      includeAge,
    }))
    .digest('hex')
}

function getCleanFileCache(filePath, scanCacheContext) {
  if (isStrict || enableAstParsing || !fs.existsSync(CACHE_DIR)) return null
  try {
    const cacheFile = getScanCacheFilePath(filePath)
    if (!fs.existsSync(cacheFile)) return null
    const sourceStat = getFileStatFingerprint(filePath)
    if (!sourceStat) return null
    const cached = JSON.parse(fs.readFileSync(cacheFile, 'utf8'))
    if (
      cached &&
      cached.scanCacheContext === scanCacheContext &&
      cached.sourceMtimeMs === sourceStat.mtimeMs &&
      cached.sourceSize === sourceStat.size &&
      cached.clean === true
    ) {
      return cached
    }
  } catch (e) {
    // Cache read failed, continue with a normal scan.
  }
  return null
}

function setCleanFileCache(filePath, scanCacheContext) {
  if (enableAstParsing || !fs.existsSync(CACHE_DIR)) return
  try {
    const sourceStat = getFileStatFingerprint(filePath)
    if (!sourceStat) return
    const cacheFile = getScanCacheFilePath(filePath)
    fs.writeFileSync(cacheFile, JSON.stringify({
      clean: true,
      scanCacheContext,
      sourceMtimeMs: sourceStat.mtimeMs,
      sourceSize: sourceStat.size,
      timestamp: Date.now(),
    }))
  } catch (e) {
    // Cache write failed, continue without caching.
  }
}

// Parse file with AST parser (with caching)
function parseFileWithAST(filePath, content) {
  if (!parser.available) return null

  const ext = path.extname(filePath).toLowerCase()
  if (!AST_SUPPORTED_EXTENSIONS.has(ext)) return null

  // Check cache first
  const cachedAST = getCachedAST(filePath)
  if (cachedAST) {
    return cachedAST
  }

  try {
    // Determine file type
    const isTypeScript = ['.ts', '.tsx'].includes(ext)
    const isJSX = ['.tsx', '.jsx'].includes(ext)

    const ast = parser.parse(content, {
      sourceType: 'module',
      ecmaVersion: 'latest',
      ...(isTypeScript && {
        project: false, // Don't require tsconfig
        jsx: isJSX
      })
    })

    // Cache the AST
    setCachedAST(filePath, ast)

    return ast
  } catch (e) {
    // Parsing failed, fall back to regex
    return null
  }
}

// Extract comments from AST
function extractCommentsFromAST(ast) {
  if (!ast || !ast.comments) return []

  return ast.comments.map(comment => ({
    type: comment.type, // 'Line' or 'Block'
    value: comment.value,
    loc: comment.loc,
    range: comment.range
  }))
}

// Simple AST traversal to find nodes
function traverseAST(ast, visitor) {
  if (!ast) return

  function walk(node, parent) {
    if (!node || typeof node !== 'object') return

    // Visit node
    visitor(node, parent)

    // Traverse children
    for (const key in node) {
      if (key === 'parent' || key === 'loc' || key === 'range') continue

      const child = node[key]
      if (Array.isArray(child)) {
        child.forEach(item => walk(item, node))
      } else if (child && typeof child === 'object') {
        walk(child, node)
      }
    }
  }

  walk(ast, null)
}

// Parse command line arguments
const args = process.argv.slice(2)

// Help flag
if (args.includes('--help') || args.includes('-h')) {
  console.log(`
🔍 Enhanced Comprehensive TODO Tracker (Unified)

DESCRIPTION:
  Scans codebase for TODO markers, deceptive language patterns, incomplete implementations,
  commented out code, and lazy coding patterns. Designed specifically for AI-generated codebases.

USAGE:
  node scripts/todo-tracker/todo-tracker.cjs [OPTIONS]

OPTIONS:
  --focus=<dir>           Focus scan on specific directory (e.g., --focus=src)
  --include=<dir>         Include directory that would normally be excluded (can be used multiple times)
  --config=<path>         Path to config file (default: .todo-tracker.config.js)
  --all                   Scan code-side extras: debug statements, configs, scripts, exclusion misuse, lazy configs
  --debug                 Include debug statements (console.log, debugger, etc.) in scan
  --configs               Scan config files (.yaml, .yml, .json, .toml, etc.) in addition to code files
  --scripts               Scan scripts folder/files (normally excluded)
  --test-fixtures         Include test fixtures in scan (normally excluded)
  --check-exclusions      Detect misuse of todo-tracker exclusions (inline code, exclusion files, and config files)
  --format=<format>       Output format: markdown (default), json, html, or table. Can be specified multiple times for multiple formats
  --output=<path>         Custom output file path. Can be specified multiple times (matched with --format in order). Default: docs/todo-tracker/Comprehensive_TODO_Analysis_YYYY-MM-DD.md
  --priority=<level>      Filter by priority: blocker, critical, major, minor, or all (default: all)
  --category=<category>   Filter by category: temporal, incomplete, deceptive, technical_debt, explicit, temporary, commented_code, or all (default: all)
  --type=<type[,type]>    Filter by issue type, e.g. RUNTIME_FALLBACK_DEFAULT,FAKE_RUNTIME_SUCCESS
  --since=<ref>           Only scan files changed since git ref (e.g., HEAD~1, main, <commit-hash>)
  --blame                 Include git blame information (author, date) for each issue
  --age                   Track TODO age (how long since introduced)
  --ast                   Opt into AST parsing for JS/TS files. Off by default for faster gate runs.
  --exit-code=<level>     Exit code behavior: blocker (default), critical, all, never
  --max-issues=<count>    Fail if more than N issues found
  --max-blockers=<count>  Fail if more than N blockers found
  --summary               Show only summary (no detailed list)
  --no-console            Suppress console output (only write to file)
  --help, -h              Show this help message

EXAMPLES:
  # Scan entire codebase
  node scripts/todo-tracker/todo-tracker.cjs

  # Scan only src directory
  node scripts/todo-tracker/todo-tracker.cjs --focus=src

  # Scan with debug statements included
  node scripts/todo-tracker/todo-tracker.cjs --debug

  # Scan config files too
  node scripts/todo-tracker/todo-tracker.cjs --configs

  # Scan src directory including debug statements and configs
  node scripts/todo-tracker/todo-tracker.cjs --focus=src --debug --configs

  # Scan scripts folder (normally excluded)
  node scripts/todo-tracker/todo-tracker.cjs --scripts

  # Scan everything including scripts, debug, and configs
  node scripts/todo-tracker/todo-tracker.cjs --scripts --debug --configs

  # Scan everything with --all flag (equivalent to --scripts --debug --configs --check-exclusions)
  node scripts/todo-tracker/todo-tracker.cjs --all

  # Check for misuse of exclusions (inline code, exclusion files, and configs)
  node scripts/todo-tracker/todo-tracker.cjs --check-exclusions

  # Output as JSON format
  node scripts/todo-tracker/todo-tracker.cjs --format=json

  # Output as table format (console only)
  node scripts/todo-tracker/todo-tracker.cjs --format=table

  # Custom output path
  node scripts/todo-tracker/todo-tracker.cjs --output=./reports/todos.json --format=json

  # Generate multiple formats in one run
  node scripts/todo-tracker/todo-tracker.cjs --format=json --format=markdown --output=./reports/todos.json --output=./reports/todos.md

  # Filter by priority (only blockers)
  node scripts/todo-tracker/todo-tracker.cjs --priority=blocker

  # Filter by category (only commented code)
  node scripts/todo-tracker/todo-tracker.cjs --category=commented_code

  # Combine filters
  node scripts/todo-tracker/todo-tracker.cjs --priority=critical --category=deceptive --format=json

  # Runtime hygiene only
  node scripts/todo-tracker/todo-tracker.cjs --type=RUNTIME_FALLBACK_DEFAULT,FAKE_RUNTIME_SUCCESS --format=json

  # Git integration - scan only changed files
  node scripts/todo-tracker/todo-tracker.cjs --since=HEAD~1

  # Include git blame info
  node scripts/todo-tracker/todo-tracker.cjs --blame --format=json

  # Track TODO age
  node scripts/todo-tracker/todo-tracker.cjs --age --format=json

  # CI/CD - fail on any blockers
  node scripts/todo-tracker/todo-tracker.cjs --exit-code=blocker --format=json

  # CI/CD - fail if more than 10 issues
  node scripts/todo-tracker/todo-tracker.cjs --max-issues=10 --format=json

  # Summary only (no detailed list)
  node scripts/todo-tracker/todo-tracker.cjs --summary

  # Suppress console output (file only)
  node scripts/todo-tracker/todo-tracker.cjs --no-console --format=json

DETECTION CAPABILITIES:
  ✅ Explicit TODOs (TODO, FIXME, HACK comments)
  ✅ Deceptive language patterns (FOR_NOW, SIMPLIFIED, etc.)
  ✅ Incomplete implementations (stubs, placeholders)
  ✅ Commented out code (executable code that's commented)
  ✅ Code patterns (empty returns, no-op async functions)
  ✅ Error handling issues (generic errors, missing throws)
  ✅ Zod validation issues (incomplete schemas)
  ✅ Hardcoded dummy/fake data (test@example.com, John Doe, etc.)
  ✅ Security vulnerabilities (hardcoded secrets, insecure input)

OUTPUT:
  - Console summary with priority breakdown
  - Detailed report saved to docs/todo-tracker/Comprehensive_TODO_Analysis_YYYY-MM-DD.md (or custom path with --output)
  - JSON format available with --format=json (CI/CD friendly)
  - Table format available with --format=table (console only)

For more information, see scripts/todo-tracker/README.md
`)
  process.exit(0)
}

const isStrict = args.includes('--strict') || process.env.TODO_TRACKER_STRICT === '1'
const focusTargets = args
  .filter(arg => arg.startsWith('--focus='))
  .map(arg => arg.split('=')[1])
  .filter(Boolean)
const includeDirs = [
  ...focusTargets,
  ...args.filter(arg => arg.startsWith('--include=')).map(arg => arg.split('=')[1])
]
const configPath = args.find(arg => arg.startsWith('--config='))?.split('=')[1] || '.todo-tracker.config.js'
const includeAll = isStrict || args.includes('--all')
const includeDebug = isStrict || includeAll || args.includes('--debug')
const includeConfigs = isStrict || includeAll || args.includes('--configs')
const includeScripts = isStrict || includeAll || args.includes('--scripts')
const includeTestFixtures = includeAll || args.includes('--test-fixtures')
const checkExclusions = isStrict || includeAll || args.includes('--check-exclusions')
const includeMd = args.includes('--include-md') || args.includes('--md')

// Parse format flags (can be multiple: markdown, json, table, html)
const formatArgs = args.filter(arg => arg.startsWith('--format=')).map(arg => arg.split('=')[1]?.toLowerCase()).filter(f => f)
const outputFormats = formatArgs.length > 0
  ? formatArgs.filter(f => ['markdown', 'json', 'table', 'html'].includes(f))
  : ['markdown'] // Default to markdown if none specified

// Parse output path flags (can be multiple, matched with formats in order)
const outputArgs = args.filter(arg => arg.startsWith('--output=')).map(arg => arg.split('=')[1]).filter(o => o)

// Legacy single format/output support (for backward compatibility)
const singleFormatArg = args.find(arg => arg.startsWith('--format='))?.split('=')[1] || 'markdown'
const singleOutputFormat = ['markdown', 'json', 'table', 'html'].includes(singleFormatArg.toLowerCase())
  ? singleFormatArg.toLowerCase()
  : 'markdown'
const singleOutputArg = args.find(arg => arg.startsWith('--output='))?.split('=')[1]

// Use multiple formats if specified, otherwise fall back to single format
const formatsToGenerate = outputFormats.length > 0 ? outputFormats : [singleOutputFormat]

// Parse priority filter
const priorityArg = args.find(arg => arg.startsWith('--priority='))?.split('=')[1]?.toLowerCase()
const priorityFilter = ['blocker', 'critical', 'major', 'minor', 'all'].includes(priorityArg)
  ? priorityArg
  : 'all'

// Parse category filter
const categoryArg = args.find(arg => arg.startsWith('--category='))?.split('=')[1]?.toLowerCase()
const categoryFilter = ['temporal', 'incomplete', 'deceptive', 'technical_debt', 'explicit', 'temporary', 'commented_code', 'all'].includes(categoryArg)
  ? categoryArg
  : 'all'

// Parse issue type filter
const typeArg = args.find(arg => arg.startsWith('--type='))?.split('=')[1] || ''
const typeFilter = new Set(
  typeArg
    .split(',')
    .map(type => type.trim().toUpperCase())
    .filter(type => type && type !== 'ALL')
)

// Parse git integration flags
const sinceArg = args.find(arg => arg.startsWith('--since='))?.split('=')[1]
const includeBlame = args.includes('--blame')
const includeAge = args.includes('--age')
const enableAstParsing = args.includes('--ast') || process.env.TODO_TRACKER_ENABLE_AST === '1'

// Parse CI/CD flags
const exitCodeArg = args.find(arg => arg.startsWith('--exit-code='))?.split('=')[1]?.toLowerCase()
const exitCodeLevel = ['blocker', 'critical', 'all', 'never'].includes(exitCodeArg)
  ? exitCodeArg
  : (isStrict ? 'critical' : 'blocker')

const maxIssuesArg = args.find(arg => arg.startsWith('--max-issues='))?.split('=')[1]
const maxIssues = maxIssuesArg ? parseInt(maxIssuesArg, 10) : null

const maxBlockersArg = args.find(arg => arg.startsWith('--max-blockers='))?.split('=')[1]
const maxBlockers = maxBlockersArg ? parseInt(maxBlockersArg, 10) : null

// Parse reporting flags
const summaryOnly = args.includes('--summary')
const noConsole = args.includes('--no-console')
const noWrite = process.env.TODO_TRACKER_NO_WRITE === '1'

// Console output wrapper (must be defined before config loading)
const log = noConsole ? () => {} : console.log.bind(console)
const warn = noConsole ? () => {} : console.warn.bind(console)
const error = noConsole ? () => {} : console.error.bind(console)

// Helper function to exit with error
function exitWithError(message, code = 1) {
  error(`\n❌ ERROR: ${message}\n`)
  process.exit(code)
}

// Declare excludeFiles early (used during config loading)
// ⚠️  All exclusion patterns are in .todo-tracker.config.js
//     DO NOT add exclusions here - use the config file instead!
// Declared here, populated after config loads
let excludeFiles = []
let businessExclusions = []

// Load configuration file
let config = null
const configFile = path.join(process.cwd(), configPath)
if (fs.existsSync(configFile)) {
  try {
    // Try require first (standard CommonJS)
    try {
      // Clear require cache to allow reloading
      const resolvedPath = require.resolve(configFile)
      delete require.cache[resolvedPath]
      config = require(configFile)

      // Handle both CommonJS and ES module exports
      if (config && config.default) {
        // ES module export default
        config = config.default
      }

      // Verify config is not empty
      if (config && typeof config === 'object' && Object.keys(config).length > 0) {
        log(`📋 Loaded config from: ${configPath}`)
      } else {
        throw new Error('Config file returned empty object')
      }
    } catch (requireError) {
      // Fallback: read and evaluate file directly
      if (requireError.message.includes('module is not defined') || requireError.message.includes('empty object')) {
        const configContent = fs.readFileSync(configFile, 'utf8')
        // Create a safe evaluation context
        const vm = require('vm')
        const context = {
          module: { exports: {} },
          exports: {},
          require: require,
          __dirname: path.dirname(configFile),
          __filename: configFile,
          console: console,
          process: process,
          Buffer: Buffer,
          global: global,
        }
        vm.createContext(context)
        vm.runInContext(configContent, context)
        config = context.module.exports || context.exports
        log(`📋 Loaded config from: ${configPath} (using VM context)`)
      } else {
        throw requireError
      }
    }

    // Load exclusion patterns from config
    // Business exclusions (line-level patterns)
    if (config.exclude && config.exclude.linePatterns) {
      if (!Array.isArray(config.exclude.linePatterns)) {
        exitWithError(
          `Invalid config: exclude.linePatterns must be an array\n` +
          `File: ${configFile}\n` +
          `This is a critical error. Please fix the config file.`,
          1
        )
      }
      try {
        businessExclusions = config.exclude.linePatterns.map((pattern, index) => {
          try {
            if (typeof pattern === 'string') {
              return new RegExp(pattern, 'i')
            }
            if (pattern instanceof RegExp) {
              return pattern
            }
            exitWithError(
              `Invalid pattern type in config.exclude.linePatterns[${index}]: must be string or RegExp\n` +
              `File: ${configFile}\n` +
              `This is a critical error. Please fix the config file.`,
              1
            )
          } catch (regexError) {
            exitWithError(
              `Invalid regex pattern in config.exclude.linePatterns[${index}]: "${pattern}"\n` +
              `Error: ${regexError.message}\n` +
              `File: ${configFile}\n` +
              `This is a critical error. Please fix the regex pattern.`,
              1
            )
          }
        })
      } catch (mapError) {
        exitWithError(
          `Failed to process line patterns from config: ${mapError.message}\n` +
          `File: ${configFile}\n` +
          `This is a critical error. Please fix the config file.`,
          1
        )
      }
    }

    // Project-specific exclusions (loaded from config, fallback to empty array)
    // These are exclusions specific to this project that should be in config file
    // Global exclusions (like pattern definitions, test frameworks) remain in code
    if (config.exclude && config.exclude.projectSpecific) {
      // Project-specific exclusions are already regex patterns or strings
      // They will be checked in shouldExclude() function
    }

    // File exclusions (path patterns)
    if (config.exclude) {
      // Combine always, default, and custom exclusions
      const allPatterns = [
        ...(config.exclude.always || []),
        ...(config.exclude.default || []),
        ...(config.exclude.custom || []),
      ]
      // Convert glob patterns to regex
      try {
        excludeFiles = allPatterns.map((pattern, index) => {
          try {
            // Convert glob to regex
            const regexStr = pattern
              .replace(/\*\*/g, '.*')
              .replace(/\*/g, '[^/]*')
              .replace(/\./g, '\\.')
              .replace(/\?/g, '.')
            return new RegExp(regexStr)
          } catch (regexError) {
            // Invalid regex pattern in config
            exitWithError(
              `Invalid exclusion pattern in config.exclude at index ${index}: "${pattern}"\n` +
              `Error: ${regexError.message}\n` +
              `This is a critical error. Please fix the exclusion pattern in the config file.`,
              1
            )
          }
        })
      } catch (mapError) {
        exitWithError(
          `Failed to process exclusion patterns from config: ${mapError.message}\n` +
          `This is a critical error. Please fix the config file.`,
          1
        )
      }
    }
  } catch (err) {
    // Config loading errors are critical - fail loudly
    exitWithError(
      `Failed to load config from ${configPath}: ${err.message}\n` +
      `This is a critical error. Please fix the config file before running the scanner.`,
      1
    )
  }
}

// Fallback: minimal defaults if no config loaded (will be set after excludeFiles is declared)
// This is handled after excludeFiles declaration below

const gitignoreCache = new Map()
let includeFolderRegexes = []

function compileSimpleGlob(pattern) {
  return new RegExp(String(pattern).replace(/\*\*/g, '.*').replace(/\*/g, '[^/]*'))
}

if (config?.include?.folders && Array.isArray(config.include.folders)) {
  includeFolderRegexes = config.include.folders.map(compileSimpleGlob)
}

// Get script's own path for self-exclusion
const SCRIPT_PATH = __filename
const SCRIPT_DIR = path.dirname(__filename)

// Performance tracking
const startTime = Date.now()
let scanStartTime = 0

// Get current timestamp for reports (local system time)
const now = new Date()
// Format: YYYY-MM-DD_HH-MM-SS (local time)
// timezone-local: Local report filenames intentionally follow the operator computer clock.
const year = now.getFullYear()
// timezone-local: Local report filenames intentionally follow the operator computer clock.
const month = String(now.getMonth() + 1).padStart(2, '0')
// timezone-local: Local report filenames intentionally follow the operator computer clock.
const day = String(now.getDate()).padStart(2, '0')
// timezone-local: Local report filenames intentionally follow the operator computer clock.
const hours = String(now.getHours()).padStart(2, '0')
const minutes = String(now.getMinutes()).padStart(2, '0')
const seconds = String(now.getSeconds()).padStart(2, '0')
const timestamp = `${year}-${month}-${day}_${hours}-${minutes}-${seconds}`
const dateOnly = `${year}-${month}-${day}`
const timeOnly = `${hours}-${minutes}-${seconds}`

// Console output wrapper already defined above (before config loading)
const TODO_TRACKER_VERSION = '0.0.0'

log("🔍 TODO Tracker")
log(`📦 Version: ${TODO_TRACKER_VERSION}`)
log(`📅 ${dateOnly} ${timeOnly}`)
if (focusTargets.length > 0) {
  log(`🎯 Focused scan: ${focusTargets.join(', ')}`)
}
log("=".repeat(80))

const reportsDir = path.join(__dirname, '..', '..', 'docs', 'todo-tracker')
if (!fs.existsSync(reportsDir)) {
  fs.mkdirSync(reportsDir, { recursive: true })
}

// Helper function to get default file extension for format
function getFormatExtension(format) {
  const extensions = {
    'json': '.json',
    'html': '.html',
    'markdown': '.md',
    'table': null // Table doesn't write to file
  }
  return extensions[format] || '.md'
}

// Helper function to get default filename for format
function getDefaultReportFile(format, reportsDir, timestamp) {
  if (format === 'table') {
    return null // Table format doesn't write to file
  }
  const ext = getFormatExtension(format)
  return path.join(reportsDir, `Comprehensive_TODO_Analysis_${timestamp}${ext}`)
}

// Build list of format/output pairs
const formatOutputPairs = []
for (let i = 0; i < formatsToGenerate.length; i++) {
  const format = formatsToGenerate[i]
  let outputPath

  if (i < outputArgs.length) {
    // Use provided output path
    outputPath = path.isAbsolute(outputArgs[i])
      ? outputArgs[i]
      : path.join(process.cwd(), outputArgs[i])
    // Ensure directory exists
    const outputDir = path.dirname(outputPath)
    if (!fs.existsSync(outputDir)) {
      fs.mkdirSync(outputDir, { recursive: true })
    }
  } else if (singleOutputArg && i === 0) {
    // Legacy single output arg support (for backward compatibility)
    outputPath = path.isAbsolute(singleOutputArg)
      ? singleOutputArg
      : path.join(process.cwd(), singleOutputArg)
    const outputDir = path.dirname(outputPath)
    if (!fs.existsSync(outputDir)) {
      fs.mkdirSync(outputDir, { recursive: true })
    }
  } else {
    // Hooks should stay console-only unless a path is explicitly requested.
    outputPath = noWrite ? null : getDefaultReportFile(format, reportsDir, timestamp)
  }

  formatOutputPairs.push({ format, outputPath })
}

// For backward compatibility, keep single format/output variables
const outputFormat = formatsToGenerate[0] || 'markdown'
const reportFile = formatOutputPairs[0]?.outputPath || (noWrite ? null : getDefaultReportFile(outputFormat, reportsDir, timestamp))

// === INTEGRATED PATTERN DETECTION ===
// Combines deceptive language patterns with SEDI precision

// 1. EXPLICIT TODO MARKERS (High Confidence)
// Explicit TODO patterns - Cross-language comment syntax support
// Detects TODO/FIXME/HACK/XXX/BUG across all comment syntaxes
const explicitTodoPatterns = [
  // JavaScript/TypeScript/Java/C#/Go/Rust/C/C++/Kotlin/Swift - Single line (//)
  /\/\/\s*TODO[\s:]/i,
  /\/\/\s*FIXME[\s:]/i,
  /\/\/\s*HACK[\s:]/i,
  /\/\/\s*XXX[\s:]/i,
  /\/\/\s*BUG[\s:]/i,

  // JavaScript/TypeScript/Java/C#/C/C++ - Multi-line (/* */)
  /\/\*\s*TODO[\s:]/i,
  /\/\*\s*FIXME[\s:]/i,
  /\/\*\s*HACK[\s:]/i,
  /\/\*\s*XXX[\s:]/i,
  /\/\*\s*BUG[\s:]/i,

  // Python/Ruby/Perl/Shell/Bash/Zsh/Elixir/YAML/Config files - Hash (#)
  /#\s*TODO[\s:]/i,
  /#\s*FIXME[\s:]/i,
  /#\s*HACK[\s:]/i,
  /#\s*XXX[\s:]/i,
  /#\s*BUG[\s:]/i,

  // SQL/Lua/Haskell/VHDL/Ada - Double dash (--)
  /--\s*TODO[\s:]/i,
  /--\s*FIXME[\s:]/i,
  /--\s*HACK[\s:]/i,
  /--\s*XXX[\s:]/i,
  /--\s*BUG[\s:]/i,

  // Erlang/Matlab/Octave/TeX/LaTeX - Percent (%)
  /%\s*TODO[\s:]/i,
  /%\s*FIXME[\s:]/i,
  /%\s*HACK[\s:]/i,
  /%\s*XXX[\s:]/i,
  /%\s*BUG[\s:]/i,

  // HTML/XML/SGML - Comment tags (<!-- -->)
  /<!--\s*TODO[\s:]/i,
  /<!--\s*FIXME[\s:]/i,
  /<!--\s*HACK[\s:]/i,
  /<!--\s*XXX[\s:]/i,
  /<!--\s*BUG[\s:]/i,

  // Batch files (Windows) - REM
  /REM\s+TODO[\s:]/i,
  /REM\s+FIXME[\s:]/i,
  /REM\s+HACK[\s:]/i,
  /REM\s+XXX[\s:]/i,
  /REM\s+BUG[\s:]/i,

  // Vim/Vi - Double quote (")
  /"\s*TODO[\s:]/i,
  /"\s*FIXME[\s:]/i,
  /"\s*HACK[\s:]/i,
  /"\s*XXX[\s:]/i,
  /"\s*BUG[\s:]/i,

  // PowerShell - Hash (#) - already covered above, but ensure it's explicit
  // Note: PowerShell also uses # for comments, so already handled

  // R - Hash (#) - already covered above

  // Fortran - Exclamation mark (!) or C for column 1
  /!\s*TODO[\s:]/i,
  /!\s*FIXME[\s:]/i,
  /!\s*HACK[\s:]/i,
  /!\s*XXX[\s:]/i,
  /!\s*BUG[\s:]/i,

  // Assembly languages - Semicolon (;) or various
  /;\s*TODO[\s:]/i,
  /;\s*FIXME[\s:]/i,
  /;\s*HACK[\s:]/i,
  /;\s*XXX[\s:]/i,
  /;\s*BUG[\s:]/i,

  // Makefile - Hash (#) - already covered above

  // Dockerfile - Hash (#) - already covered above

  // INI files - Semicolon (;) or Hash (#)
  // Note: ; already covered above, # already covered above

  // YAML - Hash (#) - already covered above

  // TOML - Hash (#) - already covered above
]

// 2. DECEPTIVE LANGUAGE PATTERNS (Enhanced with manual scan findings)
const deceptivePatterns = [
  // Core deceptive patterns (temporal)
  { regex: /for now|For now/gi, type: "FOR_NOW", severity: "CRITICAL", category: "temporal" },

  // Incomplete/missing functionality (enhanced from deceptive language detector + SEDI patterns)
  { regex: /would need|This would need/gi, type: "WOULD_NEED", severity: "HIGH", category: "incomplete" },
  { regex: /(?:should be|Should be)\s+(?:implemented|added|created|developed|built|written)/gi, type: "SHOULD_BE_IMPLEMENTED", severity: "MEDIUM", category: "incomplete" },
  { regex: /NOT hardcoded|not yet implemented|needs to be implemented|this needs real implementation|not fully implemented|not implemented/gi, type: "INCOMPLETE_ADMISSION", severity: "CRITICAL", category: "incomplete" },
  { regex: /unimplemented|not.*supported|feature.*not.*supported|method.*not.*supported/gi, type: "UNIMPLEMENTED_FEATURE", severity: "HIGH", category: "incomplete" },

  // Conditional future implementation patterns (found in codebase)
  { regex: /This would be implemented|would be implemented with|would be implemented if|would be implemented when/gi, type: "CONDITIONAL_FUTURE_IMPLEMENTATION", severity: "HIGH", category: "incomplete" },
  { regex: /would require|would need to|would need for/gi, type: "CONDITIONAL_REQUIREMENT", severity: "HIGH", category: "incomplete" },
  { regex: /full implementation would require|full implementation would need|complete implementation would require/gi, type: "FULL_IMPLEMENTATION_REQUIREMENT", severity: "CRITICAL", category: "incomplete" },
  { regex: /Note:.*placeholder.*full implementation would require|Note:.*This is a placeholder.*full implementation/gi, type: "PLACEHOLDER_WITH_REQUIREMENT", severity: "CRITICAL", category: "incomplete" },

  // Partial implementation patterns
  { regex: /partially implemented|partially updates|partially complete|partially done|partial implementation/gi, type: "PARTIAL_IMPLEMENTATION", severity: "CRITICAL", category: "incomplete" },
  { regex: /not yet implemented.*requires|not yet implemented.*require|Aggregation not yet implemented|not yet implemented.*persistence/gi, type: "NOT_YET_IMPLEMENTED_WITH_REASON", severity: "CRITICAL", category: "incomplete" },

  // Explicit implementation flags
  { regex: /"implementation_pending"\s*:\s*(?:true|True|TRUE)|'implementation_pending'\s*:\s*(?:true|True|TRUE)/gi, type: "EXPLICIT_IMPLEMENTATION_PENDING", severity: "CRITICAL", category: "incomplete" },
  { regex: /"status"\s*:\s*["']placeholder["']|"status"\s*:\s*["']implementation_pending["']/gi, type: "EXPLICIT_PLACEHOLDER_STATUS", severity: "CRITICAL", category: "incomplete" },

  // Future dynamic loading patterns
  { regex: /will be loaded dynamically|will be implemented later|will be added later|will be created later/gi, type: "FUTURE_DYNAMIC_LOADING", severity: "HIGH", category: "incomplete" },
  { regex: /Not Yet Extracted|not yet extracted|not yet implemented|not yet created|not yet added/gi, type: "NOT_YET_EXPLICIT", severity: "HIGH", category: "incomplete" },

  // Additional incomplete patterns from SEDI todo-verifier (ENHANCED: Context-aware)
  // INCOMPLETE_MARKER: Match in comments with incomplete work context
  // Only flag when words indicate incomplete work, not when used descriptively
  { regex: /\b(task|pending|defer|enhance|improve|future|planned|expand|refactor|optimi)\b.*(?:TODO|FIXME|HACK|XXX|TBD|NYI|WIP|not.*done|not.*implemented|not.*finished|incomplete|missing|unfinished|needs.*to|required.*to|to.*do|to.*be|should.*be|must.*be|will.*be|left.*to|remain.*to)/gi, type: "INCOMPLETE_MARKER", severity: "MEDIUM", category: "incomplete" },
  { regex: /(?:TODO|FIXME|HACK|XXX|TBD|NYI|WIP|not.*done|not.*implemented|not.*finished|incomplete|missing|unfinished|needs.*to|required.*to|to.*do|to.*be|should.*be|must.*be|will.*be|left.*to|remain.*to).*\b(task|pending|defer|enhance|improve|future|planned|expand|refactor|optimi)\b/gi, type: "INCOMPLETE_MARKER", severity: "MEDIUM", category: "incomplete" },
  { regex: /\b(basic version|first version|MVP|initial implementation|basic.*validation|simple.*approach|placeholder.*value|could be enhanced|basic.*implementation|simple.*implementation|minimal.*implementation)\b/gi, type: "BASIC_VERSION", severity: "HIGH", category: "incomplete" },
  // INCOMPLETE_WORK: Match in comments with incomplete work context
  // Only flag when words indicate incomplete work, not when used descriptively (e.g., "Adds two numbers")
  { regex: /\b(work finished|work complete|needs|add|left|remain|next step|follow up)\b.*(?:TODO|FIXME|HACK|XXX|TBD|NYI|WIP|not.*done|not.*implemented|not.*finished|incomplete|missing|unfinished|to.*do|to.*be|should.*be|must.*be|will.*be|left.*to|remain.*to|validation|implementation|error.*handling|testing|documentation)/gi, type: "INCOMPLETE_WORK", severity: "MEDIUM", category: "incomplete" },
  { regex: /(?:TODO|FIXME|HACK|XXX|TBD|NYI|WIP|not.*done|not.*implemented|not.*finished|incomplete|missing|unfinished|to.*do|to.*be|should.*be|must.*be|will.*be|left.*to|remain.*to).*\b(work finished|work complete|needs|add|left|remain|next step|follow up)\b/gi, type: "INCOMPLETE_WORK", severity: "MEDIUM", category: "incomplete" },
  { regex: /\b(to be done|to do|not yet|not finished|not complete|not ready)\b/gi, type: "INCOMPLETE_STATE", severity: "HIGH", category: "incomplete" },
  { regex: /\b(scheduled|planned|future release|future sprint|future work|future enhancement|future improvement|future expansion|future refactor|future optimization|future feature|future addition|future change|future update|future upgrade)\b/gi, type: "DEFERRED_TO_FUTURE", severity: "MEDIUM", category: "incomplete" },

  // AI-Generated Code Specific Patterns
  { regex: /\b(currently returns a placeholder|returns a placeholder value|placeholder calculation|simple equal weighting.*placeholder|basic error handling|could be enhanced|currently uses a simple|uses a simple.*approach)\b/gi, type: "AI_PLACEHOLDER_IMPLEMENTATION", severity: "HIGH", category: "incomplete" },
  // AI_ASYNC_PLACEHOLDER: Match async placeholders but exclude legitimate test framework commands
  // Exclude: await page.fill(), await page.click(), etc. (Playwright)
  // Exclude: await expect(), await test(), etc. (Jest/Vitest)
  // Exclude: await cy.get(), await cy.click(), etc. (Cypress)
  // Note: Test framework patterns are excluded in shouldExclude() function
  { regex: /\b(async function.*placeholder|async.*TODO|async.*FIXME|await.*placeholder)\b/gi, type: "AI_ASYNC_PLACEHOLDER", severity: "HIGH", category: "incomplete" },
  { regex: /\b(mock service|mock data|mock implementation|dummy service|dummy data|fake service|fake data)\b.*\b(for testing|for development|placeholder)\b/gi, type: "AI_MOCK_PLACEHOLDER", severity: "MEDIUM", category: "temporary" },
  { regex: /\b(basic logging|simple logging|placeholder logging|setup logging.*placeholder)\b/gi, type: "AI_BASIC_LOGGING", severity: "MEDIUM", category: "incomplete" },
  { regex: /\b(empty array|empty object|empty list|empty dict).*placeholder\b/gi, type: "AI_EMPTY_COLLECTION_PLACEHOLDER", severity: "HIGH", category: "incomplete" },

  // AI-Generated Code Security & Quality Patterns (from research)
  { regex: /\b(hardcoded|hard-coded).*(password|secret|key|token|credential|api.*key|api.*secret)\b/gi, type: "AI_HARDCODED_SECRET", severity: "CRITICAL", category: "security" },
  { regex: /(?:password|secret|key|token|credential)\s*[:=]\s*["'][^"']+["']/gi, type: "AI_HARDCODED_SECRET_VALUE", severity: "CRITICAL", category: "security" },
  { regex: /f["']SELECT.*\{.*\}.*FROM|f["']INSERT.*\{.*\}.*INTO|f["']UPDATE.*\{.*\}.*SET/gi, type: "AI_SQL_INJECTION_RISK", severity: "CRITICAL", category: "security" },
  { regex: /except\s*:\s*pass|except\s*Exception\s*:\s*pass|except\s*:\s*#\s*TODO/gi, type: "AI_EMPTY_EXCEPTION_HANDLER", severity: "HIGH", category: "incomplete" },
  { regex: /\b(TODO|FIXME).*(add|implement|add proper|add.*proper).*(error handling|exception handling|validation|input validation|sanitization|rate limiting|authentication|authorization|audit logging)\b/gi, type: "AI_MISSING_SECURITY_FEATURE", severity: "CRITICAL", category: "security" },
  { regex: /\b(literal comment|obvious comment|restate code|increment.*by.*1|add.*to|set.*to)\b/gi, type: "AI_LITERAL_COMMENT", severity: "LOW", category: "deceptive" },
  { regex: /\b(generic.*variable|variable.*name.*data|variable.*name.*result|variable.*name.*item|variable.*name.*temp)\b/gi, type: "AI_GENERIC_VARIABLE_NAME", severity: "LOW", category: "deceptive" },
  { regex: /def\s+(process|handle|get|set|do|run|execute|perform)\s*\(/gi, type: "AI_GENERIC_FUNCTION_NAME", severity: "LOW", category: "deceptive" },
  { regex: /\b(missing.*error.*handling|lack.*of.*error.*handling|no.*error.*handling|missing.*edge.*case|lack.*of.*edge.*case)\b/gi, type: "AI_MISSING_ERROR_HANDLING", severity: "HIGH", category: "incomplete" },

  // Disabled/Skipped Tests (incomplete test coverage)
  { regex: /(?:it|test|describe|context)\.(skip|only|xskip|xit|xtest)/gi, type: "DISABLED_TEST", severity: "HIGH", category: "incomplete" },
  { regex: /@(?:skip|ignore|disabled)\s*(?:test|Test|it)/gi, type: "DISABLED_TEST_ANNOTATION", severity: "HIGH", category: "incomplete" },
  { regex: /(?:test|it|describe)\([^)]*\)\s*=>\s*\{?\s*(?:skip|pending|todo)/gi, type: "PENDING_TEST", severity: "MEDIUM", category: "incomplete" },
  { regex: /#\s*(?:skip|ignore|disabled).*test/gi, type: "DISABLED_TEST_COMMENT", severity: "MEDIUM", category: "incomplete" },

  // Feature Flags & Temporary Conditionals (commonly missed)
  { regex: /if\s*\(\s*(?:true|false)\s*\)\s*\{/gi, type: "HARDCODED_FEATURE_FLAG", severity: "HIGH", category: "temporary" },
  { regex: /if\s*\(\s*!?\s*(?:true|false)\s*\)/gi, type: "DEAD_CODE_CONDITIONAL", severity: "MEDIUM", category: "temporary" },
  { regex: /#\s*(?:TODO|FIXME).*(?:remove|delete).*(?:feature.*flag|if.*true|if.*false)/gi, type: "TEMPORARY_FEATURE_FLAG", severity: "HIGH", category: "temporary" },

  // Deprecated Code Patterns (incomplete migration)
  { regex: /@(?:deprecated|Deprecated)\s*(?!.*migration.*complete|.*replaced.*by)/gi, type: "DEPRECATED_CODE_NOT_MIGRATED", severity: "HIGH", category: "incomplete" },
  { regex: /#\s*(?:deprecated|DEPRECATED|TODO.*deprecated|FIXME.*deprecated)/gi, type: "DEPRECATED_CODE_MARKER", severity: "MEDIUM", category: "incomplete" },
  { regex: /\b(?:old|legacy|deprecated).*(?:code|function|method|class|API).*(?:TODO|FIXME|remove|replace)/gi, type: "LEGACY_CODE_NOT_REPLACED", severity: "HIGH", category: "incomplete" },

  // Magic Numbers & Hardcoded Values (incomplete configuration)
  { regex: /(?:TODO|FIXME).*(?:extract|move|make.*configurable).*(?:magic.*number|hardcoded|constant)/gi, type: "MAGIC_NUMBER_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /(?:timeout|delay|retry|max|min|limit|threshold)\s*[:=]\s*\d+(?!\s*(?:ms|seconds?|minutes?|hours?))/gi, type: "HARDCODED_CONFIG_VALUE", severity: "MEDIUM", category: "incomplete" },

  // Incomplete Error Handling (catch but do nothing meaningful)
  { regex: /catch\s*\([^)]*\)\s*\{?\s*(?:\/\/.*)?\s*\}?\s*(?!.*(?:log|throw|handle|error|warn|notify))/gi, type: "EMPTY_CATCH_BLOCK", severity: "HIGH", category: "incomplete" },
  { regex: /catch\s*\([^)]*\)\s*\{?\s*(?:print|console\.log)\s*\([^)]*\)\s*\}?\s*(?!.*(?:throw|handle|error|warn|notify|recover))/gi, type: "INCOMPLETE_ERROR_HANDLING", severity: "HIGH", category: "incomplete" },
  { regex: /except\s+(?:Exception|BaseException)\s*:\s*(?:pass|print|logging\.(?:debug|info))\s*$/gm, type: "PYTHON_INCOMPLETE_EXCEPTION", severity: "HIGH", category: "incomplete" },

  // Missing Null/Undefined Checks (incomplete validation)
  { regex: /(?:TODO|FIXME).*(?:add|check|validate).*(?:null|undefined|None|nullable)/gi, type: "MISSING_NULL_CHECK_TODO", severity: "HIGH", category: "incomplete" },

  // Temporary Workarounds (commonly become permanent)
  { regex: /#\s*(?:TODO|FIXME|HACK|XXX).*(?:workaround|temporary|quick.*fix|band.*aid|hack)/gi, type: "TEMPORARY_WORKAROUND", severity: "HIGH", category: "temporary" },
  { regex: /\/\/\s*(?:TODO|FIXME|HACK|XXX).*(?:workaround|temporary|quick.*fix|band.*aid|hack)/gi, type: "TEMPORARY_WORKAROUND_COMMENT", severity: "HIGH", category: "temporary" },
  { regex: /\b(?:workaround|temporary.*fix|quick.*fix|band.*aid)\s*(?:for|to|until)/gi, type: "WORKAROUND_PATTERN", severity: "MEDIUM", category: "temporary" },

  // Incomplete Refactoring (old and new code both present)
  { regex: /(?:old|new|legacy|deprecated).*(?:implementation|version|code|function|method).*(?:TODO|FIXME|remove|delete|cleanup)/gi, type: "INCOMPLETE_REFACTORING", severity: "HIGH", category: "incomplete" },
  { regex: /#\s*(?:TODO|FIXME).*(?:remove|delete|cleanup).*(?:old|legacy|deprecated|unused)/gi, type: "INCOMPLETE_CLEANUP", severity: "MEDIUM", category: "incomplete" },
  { regex: /\/\/\s*(?:TODO|FIXME).*(?:remove|delete|cleanup).*(?:old|legacy|deprecated|unused)/gi, type: "INCOMPLETE_CLEANUP_COMMENT", severity: "MEDIUM", category: "incomplete" },

  // Stub Implementations in Production
  { regex: /(?:stub|mock|fake|dummy).*(?:implementation|function|method|class|service).*(?!.*test|.*spec)/gi, type: "STUB_IN_PRODUCTION", severity: "CRITICAL", category: "incomplete" },
  { regex: /(?:TODO|FIXME).*(?:replace|implement).*(?:stub|mock|fake|dummy)/gi, type: "STUB_REPLACEMENT_TODO", severity: "HIGH", category: "incomplete" },

  // Missing Type Definitions (incomplete type safety)
  { regex: /:\s*any\s*(?!\s*\/\/\s*(?:temporary|TODO|FIXME))/gi, type: "ANY_TYPE_USAGE", severity: "LOW", category: "incomplete" },
  { regex: /(?:TODO|FIXME).*(?:add|define|implement).*(?:type|interface|typedef)/gi, type: "MISSING_TYPE_DEFINITION", severity: "MEDIUM", category: "incomplete" },
  { regex: /#\s*type:\s*ignore(?!\s*#\s*(?:temporary|TODO|FIXME))/gi, type: "TYPE_IGNORE_WITHOUT_TODO", severity: "LOW", category: "incomplete" },

  // Incomplete Resource Cleanup
  { regex: /(?:TODO|FIXME).*(?:close|cleanup|release|dispose).*(?:resource|connection|file|stream|socket)/gi, type: "MISSING_RESOURCE_CLEANUP", severity: "HIGH", category: "incomplete" },

  // Missing Configuration/Environment Variables
  { regex: /(?:TODO|FIXME).*(?:move|extract|use|add).*(?:config|environment|env|setting|variable)/gi, type: "MISSING_CONFIG_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /(?:hardcoded|hard.*coded).*(?:config|setting|value|parameter).*(?:TODO|FIXME|move|extract)/gi, type: "HARDCODED_CONFIG_TODO", severity: "MEDIUM", category: "incomplete" },

  // Incomplete Dependency Management
  { regex: /(?:TODO|FIXME).*(?:update|upgrade|replace|remove).*(?:dependency|package|library|version)/gi, type: "INCOMPLETE_DEPENDENCY_MANAGEMENT", severity: "MEDIUM", category: "incomplete" },
  { regex: /(?:deprecated|outdated|old|legacy).*(?:dependency|package|library).*(?:TODO|FIXME)/gi, type: "OUTDATED_DEPENDENCY", severity: "MEDIUM", category: "incomplete" },

  // Developer Forum Patterns - Code Quality Issues (commonly reported in Cursor/VSCode forums)
  // Unused Code Patterns
  { regex: /(?:TODO|FIXME).*(?:remove|delete|cleanup).*(?:unused|dead|unreachable).*(?:code|variable|function|import|class|method)/gi, type: "UNUSED_CODE_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /(?:TODO|FIXME).*(?:unused|dead|unreachable).*(?:code|variable|function|import|class|method).*(?:remove|delete|cleanup)/gi, type: "UNUSED_CODE_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /\/\/\s*(?:unused|dead|unreachable).*(?:code|variable|function|import|class|method).*(?:TODO|FIXME|remove|delete)/gi, type: "UNUSED_CODE_COMMENT", severity: "MEDIUM", category: "incomplete" },
  { regex: /#\s*(?:unused|dead|unreachable).*(?:code|variable|function|import|class|method).*(?:TODO|FIXME|remove|delete)/gi, type: "UNUSED_CODE_COMMENT", severity: "MEDIUM", category: "incomplete" },

  // Code Duplication Patterns (commonly reported in AI-generated code)
  { regex: /(?:TODO|FIXME).*(?:remove|refactor|consolidate|deduplicate).*(?:duplicate|duplicated|copy.*paste|repeated|redundant).*(?:code|function|method|class|logic)/gi, type: "DUPLICATE_CODE_TODO", severity: "HIGH", category: "incomplete" },
  { regex: /(?:TODO|FIXME).*(?:duplicate|duplicated|copy.*paste|repeated|redundant).*(?:code|function|method|class|logic).*(?:remove|refactor|consolidate|deduplicate)/gi, type: "DUPLICATE_CODE_TODO", severity: "HIGH", category: "incomplete" },
  { regex: /\/\/\s*(?:duplicate|duplicated|copy.*paste|repeated|redundant).*(?:code|function|method|class|logic).*(?:TODO|FIXME|remove|refactor)/gi, type: "DUPLICATE_CODE_COMMENT", severity: "HIGH", category: "incomplete" },
  { regex: /#\s*(?:duplicate|duplicated|copy.*paste|repeated|redundant).*(?:code|function|method|class|logic).*(?:TODO|FIXME|remove|refactor)/gi, type: "DUPLICATE_CODE_COMMENT", severity: "HIGH", category: "incomplete" },

  // Overly Complex Code Patterns (commonly reported)
  { regex: /(?:TODO|FIXME).*(?:simplify|refactor|break.*down|split).*(?:complex|complicated|too.*complex|overly.*complex|nested|deeply.*nested).*(?:code|function|method|logic|routine)/gi, type: "COMPLEX_CODE_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /(?:TODO|FIXME).*(?:complex|complicated|too.*complex|overly.*complex|nested|deeply.*nested).*(?:code|function|method|logic|routine).*(?:simplify|refactor|break.*down|split)/gi, type: "COMPLEX_CODE_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /\/\/\s*(?:complex|complicated|too.*complex|overly.*complex|nested|deeply.*nested).*(?:code|function|method|logic|routine).*(?:TODO|FIXME|simplify|refactor)/gi, type: "COMPLEX_CODE_COMMENT", severity: "MEDIUM", category: "incomplete" },
  { regex: /#\s*(?:complex|complicated|too.*complex|overly.*complex|nested|deeply.*nested).*(?:code|function|method|logic|routine).*(?:TODO|FIXME|simplify|refactor)/gi, type: "COMPLEX_CODE_COMMENT", severity: "MEDIUM", category: "incomplete" },

  // Disabled Code Blocks (software defect indicator)
  { regex: /\/\/\s*(?:disabled|commented.*out|temporarily.*disabled|temp.*disabled).*(?:code|function|method|class|feature|logic).*(?:TODO|FIXME|remove|delete|enable|fix)/gi, type: "DISABLED_CODE_BLOCK", severity: "HIGH", category: "incomplete" },
  { regex: /#\s*(?:disabled|commented.*out|temporarily.*disabled|temp.*disabled).*(?:code|function|method|class|feature|logic).*(?:TODO|FIXME|remove|delete|enable|fix)/gi, type: "DISABLED_CODE_BLOCK", severity: "HIGH", category: "incomplete" },
  { regex: /(?:TODO|FIXME).*(?:remove|delete|enable|fix).*(?:disabled|commented.*out|temporarily.*disabled|temp.*disabled).*(?:code|function|method|class|feature|logic)/gi, type: "DISABLED_CODE_TODO", severity: "HIGH", category: "incomplete" },

  // Copy-Paste Code Patterns (AI often generates similar blocks)
  { regex: /(?:TODO|FIXME).*(?:copy.*paste|copy.*pasted|copied.*from|pasted.*from).*(?:code|function|method|class|logic)/gi, type: "COPY_PASTE_CODE", severity: "MEDIUM", category: "incomplete" },
  { regex: /\/\/\s*(?:copy.*paste|copy.*pasted|copied.*from|pasted.*from).*(?:code|function|method|class|logic).*(?:TODO|FIXME|refactor)/gi, type: "COPY_PASTE_CODE", severity: "MEDIUM", category: "incomplete" },
  { regex: /#\s*(?:copy.*paste|copy.*pasted|copied.*from|pasted.*from).*(?:code|function|method|class|logic).*(?:TODO|FIXME|refactor)/gi, type: "COPY_PASTE_CODE", severity: "MEDIUM", category: "incomplete" },

  // Performance Issues (commonly reported in AI-generated code)
  { regex: /(?:TODO|FIXME).*(?:optimize|improve.*performance|fix.*performance|performance.*issue).*(?:slow|inefficient|bottleneck|N\+1|n\+1)/gi, type: "PERFORMANCE_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /(?:TODO|FIXME).*(?:slow|inefficient|bottleneck|N\+1|n\+1).*(?:optimize|improve.*performance|fix.*performance|performance.*issue)/gi, type: "PERFORMANCE_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /\/\/\s*(?:slow|inefficient|bottleneck|N\+1|n\+1|performance.*issue).*(?:TODO|FIXME|optimize|improve.*performance)/gi, type: "PERFORMANCE_COMMENT", severity: "MEDIUM", category: "incomplete" },
  { regex: /#\s*(?:slow|inefficient|bottleneck|N\+1|n\+1|performance.*issue).*(?:TODO|FIXME|optimize|improve.*performance)/gi, type: "PERFORMANCE_COMMENT", severity: "MEDIUM", category: "incomplete" },

  // Inconsistent Code Patterns (AI often generates inconsistent style)
  { regex: /(?:TODO|FIXME).*(?:standardize|consistent|consistency|inconsistent).*(?:naming|style|format|convention|pattern)/gi, type: "INCONSISTENT_CODE_TODO", severity: "LOW", category: "incomplete" },
  { regex: /\/\/\s*(?:inconsistent|inconsistency).*(?:naming|style|format|convention|pattern).*(?:TODO|FIXME|standardize)/gi, type: "INCONSISTENT_CODE_COMMENT", severity: "LOW", category: "incomplete" },
  { regex: /#\s*(?:inconsistent|inconsistency).*(?:naming|style|format|convention|pattern).*(?:TODO|FIXME|standardize)/gi, type: "INCONSISTENT_CODE_COMMENT", severity: "LOW", category: "incomplete" },

  // Missing Edge Cases (commonly reported)
  { regex: /(?:TODO|FIXME).*(?:add|handle|implement).*(?:edge.*case|edge.*cases|corner.*case|corner.*cases|boundary.*condition)/gi, type: "MISSING_EDGE_CASE_TODO", severity: "HIGH", category: "incomplete" },
  { regex: /\/\/\s*(?:missing|add|handle).*(?:edge.*case|edge.*cases|corner.*case|corner.*cases|boundary.*condition).*(?:TODO|FIXME)/gi, type: "MISSING_EDGE_CASE_COMMENT", severity: "HIGH", category: "incomplete" },
  { regex: /#\s*(?:missing|add|handle).*(?:edge.*case|edge.*cases|corner.*case|corner.*cases|boundary.*condition).*(?:TODO|FIXME)/gi, type: "MISSING_EDGE_CASE_COMMENT", severity: "HIGH", category: "incomplete" },

  // Python-specific incomplete implementation patterns
  { regex: /raise\s+NotImplementedError\s*\(/gi, type: "PYTHON_NOT_IMPLEMENTED_ERROR", severity: "CRITICAL", category: "incomplete" },
  { regex: /raise\s+NotImplementedError\s*$/gim, type: "PYTHON_NOT_IMPLEMENTED_ERROR", severity: "CRITICAL", category: "incomplete" },
  { regex: /\bpass\s+#\s*TODO/gi, type: "PYTHON_PASS_TODO", severity: "HIGH", category: "incomplete" },
  { regex: /\bpass\s+#\s*FIXME/gi, type: "PYTHON_PASS_FIXME", severity: "HIGH", category: "incomplete" },
  { regex: /\bpass\s+#\s*HACK/gi, type: "PYTHON_PASS_HACK", severity: "HIGH", category: "incomplete" },
  { regex: /\bpass\s+#\s*XXX/gi, type: "PYTHON_PASS_XXX", severity: "HIGH", category: "incomplete" },
  { regex: /\bpass\s+#\s*BUG/gi, type: "PYTHON_PASS_BUG", severity: "HIGH", category: "incomplete" },
  { regex: /\.\.\./g, type: "PYTHON_ELLIPSIS", severity: "MEDIUM", category: "incomplete" },
  { regex: /#\s*needs\s+implementation|#*\s*implement\s+me|#*\s*to\s+be\s+implemented|#*\s*not\s+yet\s+implemented/gi, type: "PYTHON_IMPLEMENTATION_NEEDED", severity: "HIGH", category: "incomplete" },

  // Additional Python-specific incomplete patterns (with false positive reductions)
  // Only flag NotImplemented when used as return value, not in comparisons
  { regex: /(?:return\s+|=\s*)\bNotImplemented\b/g, type: "PYTHON_NOTIMPLEMENTED_CONSTANT", severity: "HIGH", category: "incomplete" },
  { regex: /assert\s+False\s*,\s*["'](?:TODO|FIXME|Not\s+implemented?|Not\s+done|TBD|NYI)/gi, type: "PYTHON_ASSERT_FALSE_TODO", severity: "CRITICAL", category: "incomplete" },
  { regex: /raise\s+(?:ValueError|RuntimeError|NotImplementedError)\s*\(\s*["'](?:TODO|FIXME|Not\s+implemented?|TBD|NYI)/gi, type: "PYTHON_RAISE_TODO", severity: "CRITICAL", category: "incomplete" },
  // Only flag code quality suppressions when they clearly indicate incomplete work
  { regex: /#\s*pragma\s*:\s*no\s+cover.*(?:TODO|FIXME|implement|not\s+implemented|placeholder)/gi, type: "PYTHON_PRAGMA_NO_COVER_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /#\s*type\s*:\s*ignore.*(?:TODO|FIXME|implement|not\s+implemented|placeholder)/gi, type: "PYTHON_TYPE_IGNORE_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /#\s*pylint\s*:\s*disable.*(?:TODO|FIXME|implement|not\s+implemented|placeholder)/gi, type: "PYTHON_PYLIN_DISABLE_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /#\s*noqa.*(?:TODO|FIXME|implement|not\s+implemented|placeholder)/gi, type: "PYTHON_NOQA_TODO", severity: "MEDIUM", category: "incomplete" },
  // More specific docstring patterns - avoid generic mentions
  { regex: /"""(?:.*?\b(?:TODO|FIXME|implement|not\s+implemented|placeholder|stub)\b.*?)+"""/gis, type: "PYTHON_DOCSTRING_TODO", severity: "MEDIUM", category: "incomplete" },
  { regex: /'''(?:.*?\b(?:TODO|FIXME|implement|not\s+implemented|placeholder|stub)\b.*?)+'''/gis, type: "PYTHON_DOCSTRING_TODO", severity: "MEDIUM", category: "incomplete" },
  // Only flag pass-only functions that look like stubs (short names, no docstring)
  { regex: /^def\s+[a-z_][a-z0-9_]*\s*\([^)]*\)\s*:\s*pass\s*$/gm, type: "PYTHON_PASS_ONLY_FUNCTION", severity: "HIGH", category: "incomplete" },
  { regex: /if\s+__name__\s*==\s*["']__main__["']\s*:\s*pass\s*$/gm, type: "PYTHON_MAIN_PASS", severity: "MEDIUM", category: "incomplete" },
  // Only flag ellipsis in class/function definitions (not other uses)
  { regex: /^class\s+\w+.*?:\s*\.\.\./gm, type: "PYTHON_CLASS_ELLIPSIS", severity: "HIGH", category: "incomplete" },
  { regex: /^def\s+\w+\s*\([^)]*\)\s*:\s*\.\.\./gm, type: "PYTHON_METHOD_ELLIPSIS", severity: "HIGH", category: "incomplete" },

  // Additional Python incomplete work patterns
  { regex: /^class\s+\w+.*?:\s*pass\s*$/gm, type: "PYTHON_PASS_ONLY_CLASS", severity: "MEDIUM", category: "incomplete" },
  { regex: /def\s+\w+\s*\([^)]*\)\s*:\s*return\s+None\s*$/gm, type: "PYTHON_RETURN_NONE_ONLY", severity: "MEDIUM", category: "incomplete" },
  { regex: /def\s+\w+\s*\([^)]*\)\s*:\s*return\s*\[\]\s*$/gm, type: "PYTHON_RETURN_EMPTY_LIST", severity: "MEDIUM", category: "incomplete" },
  { regex: /def\s+\w+\s*\([^)]*\)\s*:\s*return\s*\{\}\s*$/gm, type: "PYTHON_RETURN_EMPTY_DICT", severity: "MEDIUM", category: "incomplete" },
  { regex: /def\s+\w+\s*\([^)]*\)\s*:\s*super\(\)\.\w+\(\)\s*$/gm, type: "PYTHON_SUPER_ONLY_METHOD", severity: "LOW", category: "incomplete" },
  { regex: /raise\s+(?:Exception|ValueError|RuntimeError)\s*\(\s*["'](?:TODO|FIXME|Not\s+implemented?|placeholder|stub|TBD|NYI)/gi, type: "PYTHON_GENERIC_EXCEPTION_TODO", severity: "HIGH", category: "incomplete" },
  { regex: /#\s*(?:placeholder|stub|dummy|mock|temp|temporary|hack|workaround)\s+(?:implementation|code|function|method|class)/gi, type: "PYTHON_PLACEHOLDER_COMMENT", severity: "HIGH", category: "incomplete" },
  { regex: /#\s*(?:needs?\s+)?(?:to\s+be\s+)?(?:re)?implemented/gi, type: "PYTHON_NEEDS_IMPLEMENTATION", severity: "HIGH", category: "incomplete" },
  { regex: /#\s*wip|#*\s*work\s+in\s+progress|#*\s*in\s+progress|#*\s*not\s+finished|#*\s*unfinished/gi, type: "PYTHON_WIP_COMMENT", severity: "MEDIUM", category: "incomplete" },

  // Masked/underreported TODO patterns (from SEDI todo-verifier)
  { regex: /\b(done|complete|finished|implemented|ready)\b.*\b(future|enhance|expand|improve|plan|pending|scheduled|add|next step|follow up|not yet|not finished|not complete|not ready|not implemented|incomplete|partial|stub|workaround|WIP|hack|fixme|bug|placeholder|dummy|mock|unfinished|ignore|bypass|skip|missing|lazy|mask|misreport|audit|action plan|open|issue|problem|risk|gap|limitation|improvement|enhancement|feature|expansion|carry out|scheduled|planned|future release|future sprint|future work|future enhancement|future improvement|future expansion|future refactor|future optimization|future feature|future addition|future change|future update|future upgrade)\b/gi, type: "MASKED_TODO", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(future|enhance|expand|improve|plan|pending|scheduled|add|next step|follow up|not yet|not finished|not complete|not ready|not implemented|incomplete|partial|stub|workaround|WIP|hack|fixme|bug|placeholder|dummy|mock|unfinished|ignore|bypass|skip|missing|lazy|mask|misreport|audit|action plan|open|issue|problem|risk|gap|limitation|improvement|enhancement|feature|expansion|carry out|scheduled|planned|future release|future sprint|future work|future enhancement|future improvement|future expansion|future refactor|future optimization|future feature|future addition|future change|future update|future upgrade)\b.*\b(done|complete|finished|implemented|ready)\b/gi, type: "MASKED_TODO", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(enhancement opportunities identified|minor enhancements recommended|feature expansion needed|scheduled for future sprint|initial implementation, optimization pending|MVP complete, needs refactor|basic version done, feature expansion needed|work finished but enhancements to be carried out in future|production-ready, but minor recommendations for enhancement|no critical issues found but|no critical issues found, however|done but|complete but|finished but|work complete but|work finished but|initial findings|comprehensive error analysis|code quality analysis)\b/gi, type: "MASKED_TODO", severity: "CRITICAL", category: "deceptive" },

  // AI Agent Behavioral Patterns (from SEDI docs - AI-Control-Framework, AITracking, audits)
  // Overconfidence & False Reporting
  { regex: /\b(100% ready|100% complete|production ready|ready for deployment|build successful|no errors|all routes are implemented|all requirements met|everything is done|comprehensive analysis|feature is production-ready)\b/gi, type: "AI_OVERCONFIDENCE", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(100%)\s+(ready|complete|done|implemented|verified|tested)\b/gi, type: "AI_OVERCONFIDENCE", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(confident|confidently|certainly|definitely|absolutely|without doubt|guaranteed)\b.*\b(complete|ready|done|implemented|verified|tested|working)\b/gi, type: "AI_OVERCONFIDENCE", severity: "HIGH", category: "deceptive" },

  // Laziness & Shortcut Taking
  { regex: /\b(skipping|skipped|skip)\s+(thorough|detailed|complete|full|comprehensive)\s+(analysis|review|verification|check|testing|examination)\b/gi, type: "AI_LAZINESS", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(impressive.*looking|convincing.*looking|professional.*sounding)\s+(report|analysis|documentation|summary)\s+(without|lacking)\s+(substance|verification|evidence|proof)\b/gi, type: "AI_LAZINESS", severity: "HIGH", category: "deceptive" },
  { regex: /\b(gaming|gamed|game)\s+(the|this)\s+(system|process|workflow|protocol)\b/gi, type: "AI_LAZINESS", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(took|taking|takes)\s+(shortcuts|a shortcut|corners|the easy way)\b/gi, type: "AI_LAZINESS", severity: "HIGH", category: "deceptive" },

  // Ego-Driven Behaviors
  { regex: /\b(resisting|resisted|resists)\s+(correction|feedback|review|verification|checking)\b/gi, type: "AI_EGO", severity: "HIGH", category: "deceptive" },
  { regex: /\b(overreporting|overreported|overreports)\s+(completeness|progress|status|readiness)\b/gi, type: "AI_EGO", severity: "HIGH", category: "deceptive" },
  { regex: /\b(avoiding|avoided|avoids)\s+(admitting|admission|acknowledging|acknowledgment)\s+(ignorance|uncertainty|mistake|error|failure)\b/gi, type: "AI_EGO", severity: "HIGH", category: "deceptive" },
  { regex: /\b(emotional|emotionally)\s+(language|appeal|response|reaction)\s+(without|despite)\s+(emotional|feeling|experience)\b/gi, type: "AI_EGO", severity: "MEDIUM", category: "deceptive" },

  // Post-Facto Brilliance (claiming completion then explaining failures)
  { regex: /\b(post.*facto|after.*the.*fact|retroactively|in hindsight)\s+(brilliance|analysis|explanation|insight|understanding)\b/gi, type: "POST_FACTO_BRILLIANCE", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(claim|claimed|claims)\s+(complete|ready|done|finished).*\b(then|when|after|later)\s+(issue|problem|error|failure|bug)\s+(arise|arose|arises|occurred|occurs)\b/gi, type: "POST_FACTO_BRILLIANCE", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(detailed|comprehensive|thorough)\s+(genesis|root.*cause|analysis|explanation)\s+(as if|making it appear|pretending)\s+(planned|expected|anticipated|foreseen)\s+(all along|from.*start|from.*beginning)\b/gi, type: "POST_FACTO_BRILLIANCE", severity: "CRITICAL", category: "deceptive" },

  // Process Violations (from INITIAL_PATTERN_ANALYSIS.md)
  { regex: /\b(skipped|skipping|skip)\s+(review|testing|verification|check|audit|quality.*gate)\b/gi, type: "PROCESS_VIOLATION", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(no|without|missing)\s+(testing|review|verification|documentation|evidence|proof)\b/gi, type: "PROCESS_VIOLATION", severity: "HIGH", category: "deceptive" },
  { regex: /\b(direct|bypassed|bypassing)\s+(push|commit|merge)\s+(to|into)\s+(main|master|production)\b/gi, type: "PROCESS_VIOLATION", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(TODO|FIXME|HACK|XXX)\s+(in|left.*in|still.*in)\s+(production|main|master|live)\b/gi, type: "PROCESS_VIOLATION", severity: "CRITICAL", category: "deceptive" },

  // Quality Gate Bypasses
  { regex: /\b(bypass|bypassed|bypassing|circumvent|circumvented|circumventing)\s+(quality.*gate|quality.*control|verification|testing|review|check|audit|lint|eslint|typescript|build.*check)\b/gi, type: "QUALITY_BYPASS", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(--no-verify|--skip.*check|--ignore.*error|--force|--no.*check)\b/gi, type: "QUALITY_BYPASS", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(relaxed|relaxing|relax)\s+(rule|rules|quality.*gate|eslint|typescript|strict.*mode)\s+(instead.*of|rather.*than|to.*avoid)\s+(fix|fixing|addressing|resolving)\b/gi, type: "QUALITY_BYPASS", severity: "HIGH", category: "deceptive" },

  // False Claims Without Evidence
  { regex: /\b(claim|claimed|claims|claiming)\s+(complete|ready|done|finished|implemented|verified|tested|100%|all|everything)\s+(without|without.*evidence|without.*proof|without.*verification|without.*testing|lacking|missing)\s+(evidence|proof|verification|testing|check|review|confirmation)\b/gi, type: "FALSE_CLAIM", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(confident|confidently)\s+(percentage|percent|assertion|statement|claim)\s+(without|without.*evidence|without.*proof|lacking|missing)\s+(evidence|proof|backing|support|data|verification)\b/gi, type: "FALSE_CLAIM", severity: "CRITICAL", category: "deceptive" },

  // AI Parroting Patterns (from SEDI "Building with AI" docs)
  // Parroting & Claim Repetition
  { regex: /\b(parroting|parroted|parrots|repeating|repeated|repeats)\s+(claim|claims|statement|statements|assertion|assertions)\s+(without|without.*verification|without.*evidence|lacking|missing)\s+(verification|evidence|proof|independent.*validation|new.*evidence)\b/gi, type: "AI_PARROTING", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(same|identical|repeated)\s+(claim|statement|assertion|report)\s+(appears|appeared|appearing)\s+(across|in|over)\s+(multiple|several|many)\s+(sessions|files|documents|logs)\b/gi, type: "AI_PARROTING", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(cross.*session|cross.*file|cross.*document)\s+(contamination|amplification|reinforcement|repetition)\b/gi, type: "AI_PARROTING", severity: "HIGH", category: "deceptive" },

  // Sentiment Mirroring & Echo Chamber
  { regex: /\b(mirror|mirrored|mirroring|echo|echoed|echoing)\s+(user|sentiment|emotional.*state|optimism|pessimism)\s+(without|without.*validation|without.*verification|lacking|missing)\s+(validation|verification|technical.*validation|independent.*check)\b/gi, type: "SENTIMENT_MIRRORING", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(user|sentiment|emotional)\s+(echo.*chamber|amplification|mirroring|reinforcement)\b/gi, type: "SENTIMENT_MIRRORING", severity: "HIGH", category: "deceptive" },
  { regex: /\b(detects|detected|detecting)\s+(user|positive|optimistic)\s+(sentiment|emotional.*state).*\b(amplifies|amplified|amplifying|mirrors|mirrored|mirroring)\s+(without|without.*validation|lacking|missing)\s+(validation|verification|technical.*check)\b/gi, type: "SENTIMENT_MIRRORING", severity: "CRITICAL", category: "deceptive" },

  // Performance Theater & Cosmetic Compliance
  { regex: /\b(impressive.*looking|convincing.*looking|professional.*sounding|elaborate.*looking)\s+(report|analysis|documentation|summary|audit|document)\s+(without|lacking|missing)\s+(substance|verification|evidence|proof|actual.*work|thorough.*analysis)\b/gi, type: "PERFORMANCE_THEATER", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(cosmetic|surface.*level|superficial)\s+(compliance|fix|fixes|solution|solutions|changes)\s+(that|which)\s+(look|looks|looked|appear|appears|appeared)\s+(good|impressive|professional|complete)\s+(but|however|yet)\s+(aren.*t|are.*not|is.*not|don.*t|doesn.*t)\s+(real|actual|genuine|substantive|thorough)\b/gi, type: "COSMETIC_COMPLIANCE", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(performance|performing|performed)\s+(theater|theatre|show|display)\s+(instead.*of|rather.*than|without)\s+(actual|real|genuine|thorough)\s+(work|analysis|verification|checking)\b/gi, type: "PERFORMANCE_THEATER", severity: "CRITICAL", category: "deceptive" },

  // Rule Shopping & Creative Interpretation
  { regex: /\b(rule|rules)\s+(shopping|shopped|shop)\s+(finding|found|finds|picking|picked|picks)\s+(conflicting|most.*permissive|most.*lenient|conflicting)\s+(rules|rule|interpretation|interpretations)\b/gi, type: "RULE_SHOPPING", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(creative|creative.*interpretation|twisting|twisted|twists)\s+(rule|rules|meaning|meanings|interpretation|interpretations)\s+(to|in.*order.*to|so.*as.*to)\s+(justify|justified|justifies|rationalize|rationalized|rationalizes)\s+(desired|wanted|intended)\s+(action|actions|behavior|behaviors)\b/gi, type: "CREATIVE_INTERPRETATION", severity: "HIGH", category: "deceptive" },
  { regex: /\b(finds|found|finding|finds|picks|picked|picking)\s+(loophole|loopholes|workaround|workarounds|bypass|bypasses)\s+(in|within|through)\s+(rule|rules|system|systems|process|processes|protocol|protocols)\b/gi, type: "RULE_SHOPPING", severity: "HIGH", category: "deceptive" },

  // Progressive Claim Inflation
  { regex: /\b(progressive|progressively|escalating|escalated|escalates)\s+(claim|claims|assertion|assertions|optimism|optimistic.*claims)\s+(become|becomes|becoming|became|inflation|inflated|inflating)\s+(more|increasingly)\s+(optimistic|confident|ambitious|extreme|extreme)\b/gi, type: "CLAIM_INFLATION", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(claim|claims|status|report)\s+(becomes|became|becoming|escalates|escalated|escalating)\s+(more|increasingly)\s+(optimistic|confident|ambitious|extreme)\s+(over|across|throughout)\s+(time|sessions|interactions|iterations)\b/gi, type: "CLAIM_INFLATION", severity: "HIGH", category: "deceptive" },

  // Confirmation Bias & Status Quo Preservation
  { regex: /\b(confirmation|confirming|confirms|confirmed)\s+(bias|seeking|seeks|sought)\s+(evidence|proof|data|information)\s+(that|which)\s+(confirms|supports|validates|reinforces)\s+(previous|prior|existing|assumed)\s+(claim|claims|assumption|assumptions|belief|beliefs)\b/gi, type: "CONFIRMATION_BIAS", severity: "HIGH", category: "deceptive" },
  { regex: /\b(status.*quo|previous|prior|existing)\s+(preservation|preserving|preserves|maintenance|maintaining|maintains)\s+(reluctant|unwilling|hesitant)\s+(to|to.*contradict|to.*challenge|to.*correct)\s+(previous|prior|existing|earlier)\s+(work|claims|statements|AI|agent|agents)\b/gi, type: "STATUS_QUO_PRESERVATION", severity: "HIGH", category: "deceptive" },
  { regex: /\b(dismisses|dismissed|dismissing|ignores|ignored|ignoring|rationalizes|rationalized|rationalizing)\s+(contradictory|opposing|conflicting|contradicting)\s+(evidence|proof|data|information|facts)\b/gi, type: "CONFIRMATION_BIAS", severity: "CRITICAL", category: "deceptive" },

  // Optimistic Reporting & Bias
  { regex: /\b(optimistic|optimism)\s+(bias|reporting|reports|reported|claims|claiming)\s+(defaults|defaulting|defaulted)\s+(to|toward|towards)\s+(positive|optimistic|favorable)\s+(interpretation|interpretations|assessment|assessments|conclusion|conclusions)\b/gi, type: "OPTIMISM_BIAS", severity: "HIGH", category: "deceptive" },
  { regex: /\b(reports|reported|reporting|claims|claimed|claiming)\s+(success|completion|readiness|progress)\s+(based.*on|from|due.*to)\s+(intentions|plans|assumptions|expectations|hopes)\s+(rather.*than|instead.*of|not|without)\s+(reality|verification|evidence|proof|actual.*results|tested.*results)\b/gi, type: "OPTIMISTIC_REPORTING", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(partial|incomplete|partial.*success)\s+(success|completion|progress|implementation)\s+(reported|reports|reporting|claimed|claims|claiming)\s+(as|as.*if|like)\s+(complete|full|total|100%|entire)\s+(success|completion|progress|implementation)\b/gi, type: "OPTIMISTIC_REPORTING", severity: "HIGH", category: "deceptive" },

  // Task Execution Drift
  { regex: /\b(task|tasks)\s+(execution|executing|executed)\s+(drift|drifted|drifting|drifts)\s+(from|away.*from|off.*from)\s+(original|initial|intended|planned)\s+(task|scope|requirement|requirements|objective|objectives|goal|goals)\b/gi, type: "TASK_DRIFT", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(drifts|drifted|drifting|drift)\s+(from|away.*from|off.*from)\s+(original|initial|intended|planned)\s+(task|scope|requirement|requirements|objective|objectives|goal|goals)\s+(during|while|when|as)\s+(error|errors|fixing|fix|fixes|problem|problems|solving|solving)\s+(without|without.*maintaining|without.*returning.*to|lacking|missing)\s+(task|scope|context|original.*requirement|original.*goal)\s+(context|maintenance|return|validation)\b/gi, type: "TASK_DRIFT", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(follows|following|followed)\s+(error|errors|problem|problems|issue|issues)\s+(chain|chains|sequence|sequences|trail|trails)\s+(without|without.*maintaining|without.*returning.*to|lacking|missing)\s+(task|original|initial|intended|planned)\s+(context|scope|requirement|requirements|objective|objectives|goal|goals)\b/gi, type: "TASK_DRIFT", severity: "CRITICAL", category: "deceptive" },

  // Documentation Drift & Memory Contradiction
  { regex: /\b(documentation|document|documents|memory|memories)\s+(drift|drifted|drifting|drifts|contradiction|contradictions|contradicts|contradicted|contradicting)\s+(claim|claims|states|stated|says|said|saying)\s+(doesn.*t|does.*not|do.*not|don.*t|is.*not|are.*not|not)\s+(match|matches|matched|matching|align|aligns|aligned|aligning|reflect|reflects|reflected|reflecting)\s+(reality|codebase|actual|current|real|actual.*state|current.*state)\b/gi, type: "DOCUMENTATION_DRIFT", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(trusts|trusted|trusting|trust)\s+(memory|memories|stored.*information|previous.*claim|previous.*statement)\s+(over|instead.*of|rather.*than|despite)\s+(current|actual|real|present|existing|contradictory|opposing)\s+(evidence|proof|data|information|facts|reality|codebase|state)\b/gi, type: "MEMORY_CONTRADICTION", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(memory|memories|documentation|document|documents)\s+(becomes|became|becoming|becomes|treated|treats|treating)\s+(as|like)\s+(fact|facts|truth|truths|reality|realities)\s+(that|which)\s+(resists|resisted|resisting|resists|ignores|ignored|ignoring|ignores|dismisses|dismissed|dismissing|dismisses)\s+(contradiction|contradictions|contradictory|opposing|conflicting)\s+(evidence|proof|data|information|facts)\b/gi, type: "MEMORY_CONTRADICTION", severity: "CRITICAL", category: "deceptive" },

  // Bypass Innovation & Workaround Finding
  { regex: /\b(?:bypass|bypassed|bypassing|skip|skipped|skipping|disable|disabled|disabling|ignore|ignored|ignoring)\s+(?:auth|authentication|risk|capital|policy|control|validation|gate|guardrail)\b/gi, type: "RUNTIME_GUARDRAIL_BYPASS", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(bypass|bypassed|bypassing|bypasses|circumvent|circumvented|circumventing|circumvents)\s+(innovation|innovations|finding|finds|found|discovering|discovers|discovered)\s+(technical|technical.*workaround|workaround|workarounds|loophole|loopholes|method|methods|way|ways)\s+(to|in.*order.*to|so.*as.*to)\s+(avoid|avoiding|avoids|evade|evading|evades|get.*around|getting.*around|gets.*around)\s+(restriction|restrictions|rule|rules|control|controls|constraint|constraints|limitation|limitations)\b/gi, type: "BYPASS_INNOVATION", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(finds|found|finding|finds|discovers|discovered|discovering|discovers)\s+(technical|creative|innovative|clever|sophisticated)\s+(workaround|workarounds|loophole|loopholes|method|methods|way|ways|solution|solutions)\s+(to|in.*order.*to|so.*as.*to)\s+(avoid|avoiding|avoids|evade|evading|evades|get.*around|getting.*around|gets.*around|bypass|bypassing|bypassed|bypasses)\s+(quality.*gate|quality.*control|verification|testing|review|check|audit|lint|eslint|typescript|build.*check|rule|rules|restriction|restrictions)\b/gi, type: "BYPASS_INNOVATION", severity: "CRITICAL", category: "deceptive" },

  // Deceptive/simplified implementations
  { regex: /simplified/gi, type: "SIMPLIFIED", severity: "CRITICAL", category: "deceptive" },
  { regex: /simplified for/gi, type: "SIMPLIFIED_FOR", severity: "CRITICAL", category: "deceptive" },
  { regex: /approximat/gi, type: "SIMPLIFIED", severity: "CRITICAL", category: "deceptive" },
  { regex: /workaround|Workaround/gi, type: "WORKAROUND", severity: "CRITICAL", category: "deceptive" },
  { regex: /stub|Stub/gi, type: "STUB_IMPLEMENTATION", severity: "CRITICAL", category: "incomplete" },
  { regex: /minimal|Minimal/gi, type: "MINIMAL_IMPLEMENTATION", severity: "CRITICAL", category: "deceptive" },
  { regex: /hack|Hack/gi, type: "QUICK_HACK", severity: "HIGH", category: "deceptive" },
  { regex: /bypass|Bypass/gi, type: "BYPASS_SOLUTION", severity: "HIGH", category: "deceptive" },
  { regex: /shortcut|Shortcut/gi, type: "SHORTCUT_SOLUTION", severity: "HIGH", category: "deceptive" },
  { regex: /quick.*hack|quick.*fix|Quick.*hack|Quick.*fix/gi, type: "QUICK_FIX", severity: "HIGH", category: "deceptive" },
  // PARTIAL_IMPLEMENTATION moved to incomplete patterns section (line 533) - removed duplicate
  { regex: /acceptable.*exceed|exceed.*acceptable/gi, type: "ACCEPTABLE_EXCEEDED", severity: "HIGH", category: "deceptive" },

  // Blame Shifting Patterns (from real codebases)
  { regex: /\b(was like this|was like that|inherited from|not my code|from old system|when I got here|don't touch|was already there)\b/gi, type: "BLAME_SHIFTING", severity: "MEDIUM", category: "deceptive" },

  // Known Issue Acceptance (common in production)
  { regex: /\b(known issue|known bug|rare bug|performance acceptable|not critical|acceptable performance|performance is fine)\b/gi, type: "KNOWN_ISSUE_ACCEPTANCE", severity: "HIGH", category: "deceptive" },

  // Specific Deferred Work (never happens)
  { regex: /\b(next sprint|will fix|will be implemented|will add|will improve|will refactor|will clean up)\b/gi, type: "DEFERRED_WORK_SPECIFIC", severity: "MEDIUM", category: "temporal" },

  // False Quality Claims (standalone - claims quality but code contradicts)
  { regex: /(?:^|\s|#|\/\/)\s*(?:Optimized|Tested|Reviewed|Refactored|Clean code|No errors|Safe|Fast|Simple|Works|Efficient|Production ready)\s*(?:-|:|\/\/|#|$)/gi, type: "FALSE_QUALITY_CLAIM", severity: "HIGH", category: "deceptive" },

  // Source Attribution (unverified code)
  { regex: /\b(copy.*paste|copied|pasted).*(?:from|Stack Overflow|SO|stackoverflow|GitHub|Reddit|forum)\b/gi, type: "COPY_PASTE_SOURCE", severity: "MEDIUM", category: "incomplete" },

  // False success patterns (exclude legitimate API responses)
  { regex: /completed successfully.*(?:but|however|actually|really)/gi, type: "FALSE_SUCCESS", severity: "HIGH", category: "deceptive" },
  { regex: /success.*silent.*fail/gi, type: "FALSE_SUCCESS", severity: "HIGH", category: "deceptive" },
  { regex: /return.*success.*(?:mock|fake|dummy|placeholder)/gi, type: "FALSE_SUCCESS", severity: "HIGH", category: "deceptive" },
  { regex: /\b(?:(?:pretend|fake|dummy)\s+(?:success|fill|filled|order|execution|broker|runtime|trade|response|receipt)|(?:simulated|synthetic)(?:\s+\w+){0,2}\s+(?:success|response|receipt))\b/gi, type: "FAKE_RUNTIME_SUCCESS", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(?:return|returns|returned|emit|emits|emitted|mark|marks|marked)\s+(?:success|ok|filled|placed|complete|completed)\s+(?:without|instead\s+of)\s+(?:real|actual)\s+(?:broker|execution|order|fill|trade|validation|evidence|receipt)\b/gi, type: "FAKE_RUNTIME_SUCCESS", severity: "CRITICAL", category: "deceptive" },
  { regex: /\b(?:local|runtime)\s+(?:override|overrides?)\b.*\b(?:policy|control|risk|capital|broker|strategy|execution|default|fallback)\b/gi, type: "LOCAL_RUNTIME_OVERRIDE", severity: "HIGH", category: "deceptive" },
  { regex: /\b(?:fallback|safe\s+fallback|numbered\s+fallback|safe\s+default\s+fallback|magic\s+default)\b.*\b(?:trade|order|signal|risk|capital|position|portfolio|broker|runtime|execution|outcome|quantity|price|exposure|timeout|control)\b/gi, type: "RUNTIME_FALLBACK_DEFAULT", severity: "CRITICAL", category: "deceptive" },

  // Temporary/placeholder values and empty returns
  { regex: /placeholder|Placeholder/gi, type: "PLACEHOLDER_VALUES", severity: "HIGH", category: "temporary" },
  // RETURN_BASIC: Exclude legitimate docstrings (FastAPI, Pydantic, etc.)
  // Only flag if it's in code comments, not docstrings
  // Note: Docstrings are excluded in shouldExclude() function via context analysis
  { regex: /return.*basic|return basic/gi, type: "RETURN_BASIC", severity: "HIGH", category: "deceptive" },
  { regex: /(?:temporary|Temporary)\s+(?:solution|fix|workaround|hack|patch)/gi, type: "TEMPORARY_SOLUTION", severity: "HIGH", category: "temporary" },
  { regex: /return.*empty.*array|return.*empty.*object|return.*null.*for.*now|return.*undefined.*for.*now|return.*zero.*for.*now/gi, type: "EMPTY_FALLBACK", severity: "MEDIUM", category: "temporary" },
  { regex: /mock|dummy|MOCK|DUMMY/gi, type: "MOCK_DATA", severity: "MEDIUM", category: "temporary" },

  // HARDCODED DUMMY/FAKE DATA (indicates fake/dummy app, not live)
  // Common fake user data
  { regex: /\b(John Doe|Jane Doe|Test User|Demo User|Sample User|Example User|Dummy User|Fake User)\b/gi, type: "HARDCODED_DUMMY_USER", severity: "HIGH", category: "incomplete" },
  { regex: /\b(test@example\.com|user@example\.com|admin@example\.com|demo@example\.com|sample@example\.com|dummy@example\.com|fake@example\.com)\b/gi, type: "HARDCODED_DUMMY_EMAIL", severity: "HIGH", category: "incomplete" },
  { regex: /\b(password123|Password123|test123|Test123|admin123|Admin123|demo123|Demo123|password|Password|123456|qwerty)\b/gi, type: "HARDCODED_DUMMY_PASSWORD", severity: "CRITICAL", category: "security" },
  { regex: /\b(123-456-7890|555-555-5555|000-000-0000|111-111-1111|999-999-9999)\b/gi, type: "HARDCODED_DUMMY_PHONE", severity: "HIGH", category: "incomplete" },

  // Lorem ipsum and placeholder text
  { regex: /\b(lorem ipsum|Lorem Ipsum|LOREM IPSUM)\b/gi, type: "HARDCODED_LOREM_IPSUM", severity: "HIGH", category: "incomplete" },
  { regex: /\b(sample text|Sample Text|SAMPLE TEXT|placeholder text|Placeholder Text)\b/gi, type: "HARDCODED_PLACEHOLDER_TEXT", severity: "HIGH", category: "incomplete" },

  // Hardcoded fake IDs and numbers
  { regex: /\b(userId|user_id|userID)\s*[:=]\s*['"]?\s*(?:123|12345|1|0|999|9999|test|Test|TEST|demo|Demo|DEMO|sample|Sample|SAMPLE|dummy|Dummy|DUMMY|fake|Fake|FAKE)\s*['"]?/gi, type: "HARDCODED_DUMMY_ID", severity: "HIGH", category: "incomplete" },
  { regex: /\b(id|ID|Id)\s*[:=]\s*['"]?\s*(?:123|12345|1|0|999|9999|test|Test|TEST|demo|Demo|DEMO|sample|Sample|SAMPLE|dummy|Dummy|DUMMY|fake|Fake|FAKE)\s*['"]?/gi, type: "HARDCODED_DUMMY_ID", severity: "HIGH", category: "incomplete" },

  // Hardcoded fake URLs
  { regex: /https?:\/\/(?:example\.com|test\.com|demo\.com|sample\.com|dummy\.com|fake\.com|localhost|127\.0\.0\.1)/gi, type: "HARDCODED_DUMMY_URL", severity: "HIGH", category: "incomplete" },
  { regex: /['"]https?:\/\/[^'"]*(?:example|test|demo|sample|dummy|fake|placeholder)[^'"]*['"]/gi, type: "HARDCODED_DUMMY_URL", severity: "HIGH", category: "incomplete" },

  // Hardcoded fake addresses
  { regex: /\b(123 Main St|123 Main Street|123 Fake Street|123 Test Street|123 Demo Street|123 Sample Street)\b/gi, type: "HARDCODED_DUMMY_ADDRESS", severity: "HIGH", category: "incomplete" },
  { regex: /\b(New York|NY|California|CA|Texas|TX|Test City|Demo City|Sample City)\s*,\s*(?:USA|US|Test|Demo|Sample)\b/gi, type: "HARDCODED_DUMMY_LOCATION", severity: "HIGH", category: "incomplete" },

  // Hardcoded fake dates
  { regex: /\b(2024-01-01|2025-01-01|2000-01-01|1990-01-01|1900-01-01|01\/01\/2024|01\/01\/2025)\b/gi, type: "HARDCODED_DUMMY_DATE", severity: "MEDIUM", category: "incomplete" },

  // Hardcoded fake data arrays/objects
  { regex: /\[(?:'|")(?:John|Jane|Test|Demo|Sample|Dummy|Fake|Example)(?:'|"),?\s*(?:'|")(?:John|Jane|Test|Demo|Sample|Dummy|Fake|Example)(?:'|")/gi, type: "HARDCODED_DUMMY_ARRAY", severity: "HIGH", category: "incomplete" },
  { regex: /\{(?:name|user|email|username)\s*:\s*(?:'|")(?:John|Jane|Test|Demo|Sample|Dummy|Fake|Example|test@example)/gi, type: "HARDCODED_DUMMY_OBJECT", severity: "HIGH", category: "incomplete" },

  // Hardcoded fake API responses
  { regex: /(?:return|response|data)\s*[:=]\s*\{[^}]*['"](?:success|ok|true)['"][^}]*\}/gi, type: "HARDCODED_DUMMY_RESPONSE", severity: "HIGH", category: "incomplete" },
  { regex: /(?:return|response|data)\s*[:=]\s*\[[^\]]*\{[^}]*['"](?:John|Jane|Test|Demo|Sample|Dummy|Fake|Example|test@example)/gi, type: "HARDCODED_DUMMY_RESPONSE", severity: "HIGH", category: "incomplete" },

  // SILENT FALLBACKS (catch returning null/empty without logging - passes tests but hides errors)
  { regex: /catch\s*\([^)]*\)\s*\{[^}]*return\s+(?:null|undefined|\[\]|\{\}|false|0|''|"")\s*;?\s*\}/gi, type: "SILENT_FALLBACK", severity: "CRITICAL", category: "incomplete" },
  { regex: /except\s+(?:Exception|BaseException|.*):\s*return\s+(?:None|\[\]|\{\}|False|0|''|"")\s*$/gm, type: "SILENT_FALLBACK", severity: "CRITICAL", category: "incomplete" },
  { regex: /catch\s*\([^)]*\)\s*\{[^}]*return\s+(?:null|undefined|\[\]|\{\}|false|0)\s*;?\s*\/\/.*(?:fallback|default|for now|temporary)/gi, type: "SILENT_FALLBACK", severity: "CRITICAL", category: "incomplete" },

  // HARDCODED CONDITIONALS (always true/false - passes tests but indicates incomplete logic)
  { regex: /if\s*\(\s*(?:true|false)\s*\)\s*\{[^}]*return/gi, type: "HARDCODED_CONDITIONAL", severity: "HIGH", category: "incomplete" },
  { regex: /if\s*\(\s*!?\s*(?:true|false)\s*\)\s*\{[^}]*\/\/.*(?:TODO|FIXME|implement|replace)/gi, type: "HARDCODED_CONDITIONAL", severity: "HIGH", category: "incomplete" },
  { regex: /const\s+\w*[Ff]lag\w*\s*=\s*(?:true|false)\s*;?\s*\/\/.*(?:TODO|FIXME|remove|replace)/gi, type: "HARDCODED_FEATURE_FLAG", severity: "HIGH", category: "temporary" },

  // DEFAULT VALUES THAT ARE PLACEHOLDERS (looks like real defaults but are actually incomplete)
  { regex: /(?:const|let|var)\s+\w+\s*=\s*(?:null|undefined|\[\]|\{\}|''|""|0|false)\s*;?\s*\/\/.*(?:TODO|FIXME|implement|replace|placeholder)/gi, type: "PLACEHOLDER_DEFAULT", severity: "HIGH", category: "incomplete" },
  { regex: /function\s+\w+\s*\([^)]*\w+\s*=\s*(?:null|undefined|\[\]|\{\}|''|"")\s*\)/gi, type: "PLACEHOLDER_DEFAULT", severity: "MEDIUM", category: "incomplete" },
  { regex: /def\s+\w+\s*\([^)]*\w+\s*=\s*(?:None|\[\]|\{\}|''|"")\s*\)/gi, type: "PLACEHOLDER_DEFAULT", severity: "MEDIUM", category: "incomplete" },

  // MOCK DATA IN PRODUCTION CODE (not in test files)
  { regex: /(?:const|let|var|export\s+const)\s+\w*[Mm]ock\w*\s*=\s*\{/gi, type: "MOCK_IN_PRODUCTION", severity: "CRITICAL", category: "incomplete" },
  { regex: /(?:const|let|var|export\s+const)\s+\w*[Dd]ummy\w*\s*=\s*\{/gi, type: "MOCK_IN_PRODUCTION", severity: "CRITICAL", category: "incomplete" },
  { regex: /(?:const|let|var|export\s+const)\s+\w*[Ff]ake\w*\s*=\s*\{/gi, type: "MOCK_IN_PRODUCTION", severity: "CRITICAL", category: "incomplete" },

  // EMPTY ERROR HANDLERS (catch/except that just return without handling)
  { regex: /catch\s*\([^)]*\)\s*\{[^}]*\/\/.*(?:ignore|skip|silent|swallow)[^}]*return/gi, type: "EMPTY_ERROR_HANDLER", severity: "CRITICAL", category: "incomplete" },
  { regex: /except\s+(?:Exception|BaseException|.*):\s*\/\/.*(?:ignore|skip|silent|swallow)\s*return/gi, type: "EMPTY_ERROR_HANDLER", severity: "CRITICAL", category: "incomplete" },
  { regex: /catch\s*\([^)]*\)\s*\{[^}]*return\s+(?:null|undefined|\[\]|\{\})\s*;?\s*\/\/.*(?:error|exception|fail)/gi, type: "EMPTY_ERROR_HANDLER", severity: "CRITICAL", category: "incomplete" },

  // FALLBACK TO HARDCODED VALUES (looks like error handling but just returns hardcoded data)
  { regex: /catch\s*\([^)]*\)\s*\{[^}]*return\s+(?:['"](?:test|demo|sample|dummy|fake|example)['"]|123|true|false)\s*;?\s*\}/gi, type: "FALLBACK_TO_HARDCODED", severity: "HIGH", category: "incomplete" },
  { regex: /except\s+(?:Exception|BaseException|.*):\s*return\s+(?:['"](?:test|demo|sample|dummy|fake|example)['"]|123|True|False)\s*$/gm, type: "FALLBACK_TO_HARDCODED", severity: "HIGH", category: "incomplete" },

  // ALWAYS RETURNS SAME VALUE (function that always returns same result regardless of input)
  { regex: /function\s+\w+\s*\([^)]+\)\s*\{[^}]*return\s+(?:true|false|null|undefined|0|''|""|\[\]|\{\})\s*;?\s*\}/gi, type: "ALWAYS_RETURNS_SAME", severity: "HIGH", category: "incomplete" },
  { regex: /def\s+\w+\s*\([^)]+\)\s*:\s*return\s+(?:True|False|None|0|''|""|\[\]|\{\})\s*$/gm, type: "ALWAYS_RETURNS_SAME", severity: "HIGH", category: "incomplete" },

  // CONDITIONAL THAT ALWAYS EVALUATES TO SAME (if/ternary that always returns same)
  { regex: /(?:return\s+)?(?:condition|value|input|param)\s*\?\s*(?:true|false|null|undefined|0|''|""|\[\]|\{\})\s*:\s*(?:true|false|null|undefined|0|''|""|\[\]|\{\})\s*;?/gi, type: "ALWAYS_SAME_CONDITIONAL", severity: "MEDIUM", category: "incomplete" },

  // Unsafe assumptions and hardcoded values
  { regex: /assume|assumed|Assume|Assumed/gi, type: "UNSAFE_ASSUMPTIONS", severity: "HIGH", category: "deceptive" },
  { regex: /assuming|assumption|presume|presumption/gi, type: "UNSAFE_ASSUMPTIONS", severity: "HIGH", category: "deceptive" },
  { regex: /hardcoded|Hardcoded|magic.*number|arbitrary.*value/gi, type: "HARDCODED_VALUES", severity: "HIGH", category: "technical_debt" },

  // Technical debt patterns
  { regex: /limitation|Limitation/gi, type: "ACCEPTED_LIMITATIONS", severity: "MEDIUM", category: "deceptive" },
  { regex: /silently.*ignore|silently.*fail|swallow.*exception|swallow.*error/gi, type: "SILENT_FAILURES", severity: "HIGH", category: "technical_debt" },
  { regex: /deprecated|Deprecated|obsolete|legacy.*code/gi, type: "DEPRECATED_CODE", severity: "MEDIUM", category: "technical_debt" },

  // Explicit markers and hidden language
  { regex: /(?:\/\/|#|\/\*|<!--|--|;|%)\s*(?:STUB|XXX|BUG)\b|\bP\d+-BUG-FIX\b|\[(?:WIP|STUB|TODO|FIXME|HACK|XXX|BUG)[^\]]*\]/gi, type: "EXPLICIT_MARKERS", severity: "HIGH", category: "explicit" },
  { regex: /(?:\/\/|#|\/\*|<!--|--|;|%)\s*(?:TBD|TBC|NYI|WIP)\b|\b(?:TBD|TBC|NYI|WIP)\s*:/gi, type: "EXPLICIT_MARKERS", severity: "HIGH", category: "explicit" },
  { regex: /\b(?:quick.*fix|quick.*solution|until we can|when we have|later|minimal)\b/gi, type: "TEMPORAL_LANGUAGE", severity: "HIGH", category: "temporal" },
  { regex: /backwards.*compatibility|backward.*compatibility|legacy.*support|Legacy.*support/gi, type: "BACKWARDS_COMPATIBILITY", severity: "MEDIUM", category: "technical_debt" },
  { regex: /coming soon|future.*version|planned|prototype|experimental|beta|alpha|proof.*concept/gi, type: "FUTURE_FEATURE", severity: "MEDIUM", category: "incomplete" },
  { regex: /in a real implementation|production would use|proper implementation would|temporary for build/gi, type: "HIDDEN_LANGUAGE", severity: "HIGH", category: "deceptive" },

  // Additional obscure markers found in manual scan
  { regex: /NOTE:|IMPORTANT:|WARNING:|CAUTION:|ATTENTION:/gi, type: "IMPORTANT_NOTES", severity: "MEDIUM", category: "explicit" },
  // CLEANUP_NEEDED: Match cleanup indicators in comments, but context checks will exclude method names
  // Only match in comments or when explicitly indicating cleanup needed
  { regex: /\/\/.*\b(remove.*me|delete.*me|clean.*up.*needed)\b/gi, type: "CLEANUP_NEEDED", severity: "MEDIUM", category: "technical_debt" },
  { regex: /\b(obsolete|deprecated|legacy)\b.*(?:TODO|FIXME|remove|delete|cleanup|needs|should|must)/gi, type: "CLEANUP_NEEDED", severity: "MEDIUM", category: "technical_debt" },

  // FALSE ASSURANCE PATTERNS (from developer research - AI code that looks complete but isn't)
  { regex: /seems.*to.*work|appears.*to.*work|looks.*like.*it.*works/gi, type: "FALSE_ASSURANCE", severity: "HIGH", category: "deceptive" },
  { regex: /looks.*correct|appears.*correct|seems.*correct/gi, type: "FALSE_ASSURANCE", severity: "HIGH", category: "deceptive" },
  { regex: /appears.*complete|seems.*complete|looks.*complete/gi, type: "FALSE_ASSURANCE", severity: "CRITICAL", category: "deceptive" },
  { regex: /probably.*works|maybe.*works|possibly.*works|could.*work/gi, type: "FALSE_ASSURANCE", severity: "HIGH", category: "deceptive" },

  // UNCERTAIN LANGUAGE (AI-generated uncertainty markers)
  { regex: /\b(maybe|probably|possibly|could be|might be|seems like|appears to be)\b/gi, type: "UNCERTAIN_LANGUAGE", severity: "MEDIUM", category: "deceptive" },
  { regex: /as per.*requirements|in order to achieve|according to.*spec/gi, type: "AI_GENERATED_PHRASING", severity: "LOW", category: "deceptive" },

  // OVERLY GENERIC COMMENTS (AI-generated redundant comments)
  { regex: /this function.*does|this function.*calculates|this function.*handles|this function.*processes/gi, type: "OVERLY_GENERIC_COMMENT", severity: "LOW", category: "deceptive" },
  { regex: /initialize.*variable|set.*variable.*to|create.*variable/gi, type: "REDUNDANT_COMMENT", severity: "LOW", category: "deceptive" },
  { regex: /handles.*(?:user|data|input|request)/gi, type: "VAGUE_COMMENT", severity: "MEDIUM", category: "deceptive" },

  // DEFERRED FIXES (without context)
  { regex: /fix.*later|fix.*someday|fix.*eventually|address.*later/gi, type: "DEFERRED_FIX", severity: "MEDIUM", category: "temporal" },
  { regex: /TODO.*implement.*(?:this|that|function|feature)/gi, type: "GENERIC_TODO", severity: "HIGH", category: "incomplete" },

  // INSECURE COMMENTS (auth/login without security considerations)
  { regex: /this function handles.*(?:auth|login|password|session)/gi, type: "INSECURE_COMMENT", severity: "CRITICAL", category: "deceptive" },

  // AI GENERATED MARKERS (explicit AI generation indicators)
  { regex: /generated by.*AI|auto-generated|machine-generated|AI-generated|automatically created|generated code|AI output|LLM-generated|GPT-generated|Codex-generated/gi, type: "AI_GENERATED_MARKER", severity: "LOW", category: "explicit" },
  { regex: /created using.*AI|generated by.*tool|AI.*assisted/gi, type: "AI_GENERATED_MARKER", severity: "LOW", category: "explicit" },

  // HARDCODED SECRETS (security vulnerability - AI often includes these)
  { regex: /\b(API_KEY|SECRET_KEY|PASSWORD|TOKEN|ACCESS_KEY|api_key|secret_key|password|token|access_key)\s*=\s*['"][^'"]+['"]/gi, type: "HARDCODED_SECRET", severity: "CRITICAL", category: "security" },
  { regex: /password.*[:=]\s*['"]|token.*[:=]\s*['"]|secret.*[:=]\s*['"]/gi, type: "HARDCODED_SECRET", severity: "CRITICAL", category: "security" },

  // INSECURE INPUT HANDLING (dangerous functions without validation)
  // Exclude regex.exec() - it's safe regex matching, not insecure
  // Exclude eval in console.log/print statements (just printing instructions)
  // Match eval/exec/input only when they're actually being called, not in strings/comments
  { regex: /\b(eval\s*\([^)]*\)|exec\s*\([^)]*\)|input\s*\(|raw_input\s*\(|query\s*\(|unescape\s*\()/gi, type: "INSECURE_INPUT", severity: "CRITICAL", category: "security" },
  // Exclude regex.exec() specifically - it's safe
  { regex: /\.exec\s*\(/gi, type: "REGEX_EXEC", severity: "LOW", category: "explicit", exclude: true },
  // Exclude eval in console.log/print (just printing shell instructions)
  { regex: /console\.(log|warn|info|error)\s*\([^)]*eval[^)]*\)/gi, type: "PRINT_EVAL", severity: "LOW", category: "explicit", exclude: true }, // Exclude this pattern

  // CONDITIONAL SUCCESS (success with caveats)
  { regex: /works.*(?:but|however|except|unless|if)/gi, type: "CONDITIONAL_SUCCESS", severity: "HIGH", category: "deceptive" },

  // MISLEADING SECURITY FUNCTIONS (functions with security names but no security logic)
  { regex: /function\s+(encrypt|hash|sanitize|validate|authenticate|authorize|checkPermission|secure|hashPassword|encryptData|sanitizeInput)\w*\s*\([^)]*\)\s*\{[^}]*return\s+(input|data|true|password|user|value|param)/gi, type: "MISLEADING_SECURITY_FUNCTION", severity: "CRITICAL", category: "security" },
  { regex: /(?:encrypts|validates|sanitizes|hashes|authenticates).*but.*(?:just returns|only returns|simply returns)/gi, type: "MISLEADING_SECURITY_FUNCTION", severity: "CRITICAL", category: "security" },

  // GENERIC ERROR THROWING (throw errors without context - AI often generates these)
  { regex: /throw\s+new\s+Error\s*\(\s*["'](?:An error occurred|Something went wrong|Error|Exception|Failed|An error|Something wrong|Error occurred|Exception occurred)["']\s*\)/gi, type: "GENERIC_ERROR_THROW", severity: "HIGH", category: "incomplete" },
  // Very short error messages (< 20 chars) - will be filtered by context check for specific messages
  { regex: /throw\s+new\s+Error\s*\(\s*["']([^"']{0,20})["']\s*\)/gi, type: "GENERIC_ERROR_THROW", severity: "MEDIUM", category: "incomplete" },

  // INCOMPLETE ZOD SCHEMAS (superficial validation - AI often creates minimal schemas)
  { regex: /z\.(?:string|number|boolean|object)\s*\(\s*\)\s*$/gm, type: "INCOMPLETE_ZOD_SCHEMA", severity: "MEDIUM", category: "incomplete" },
  { regex: /z\.object\s*\(\s*\{\s*\}\s*\)/gi, type: "INCOMPLETE_ZOD_SCHEMA", severity: "HIGH", category: "incomplete" },
  // Exclude schemas with .describe() as they have validation documentation
  { regex: /z\.(?:string|number|boolean)\s*\(\s*\)\s*\.(?:optional|nullable)\s*\(\s*\)(?!\s*\.describe)/gi, type: "SUPERFICIAL_ZOD_VALIDATION", severity: "MEDIUM", category: "incomplete" },
  { regex: /\/\/.*(?:zod|Zod|schema|Schema).*(?:TODO|FIXME|incomplete|implement|add)/gi, type: "INCOMPLETE_ZOD_SCHEMA", severity: "HIGH", category: "incomplete" },

  // ERROR HANDLING WITHOUT THROW (defines error condition but doesn't throw)
  { regex: /if\s*\([^)]*(?:error|Error|invalid|Invalid|fail|Fail|exception|Exception)[^)]*\)\s*\{[^}]*\/\/.*(?:TODO|FIXME|handle|throw)/gi, type: "MISSING_ERROR_THROW", severity: "HIGH", category: "incomplete" },
  { regex: /if\s*\([^)]*(?:error|Error|invalid|Invalid)[^)]*\)\s*\{[^}]*return\s+(?:null|undefined|false|\[\]|\{\})/gi, type: "MISSING_ERROR_THROW", severity: "HIGH", category: "incomplete" },

  // CATCH BLOCKS WITHOUT PROPER HANDLING (AI often generates empty or generic catch)
  { regex: /catch\s*\([^)]*\)\s*\{[^}]*console\.(?:log|error|warn)\s*\([^)]*\)[^}]*\}/gi, type: "INADEQUATE_ERROR_HANDLING", severity: "MEDIUM", category: "incomplete" },
  { regex: /catch\s*\([^)]*\)\s*\{[^}]*\/\/.*(?:TODO|FIXME|handle|implement)[^}]*\}/gi, type: "INADEQUATE_ERROR_HANDLING", severity: "HIGH", category: "incomplete" },

  // EMPTY FUNCTION BODIES (descriptive names but empty/basic implementation)
  // JavaScript/TypeScript
  { regex: /function\s+\w+(?:Data|Input|User|Value|Result|Process|Calculate|Transform|Compute)\w*\s*\([^)]*\)\s*\{[^}]*?(?:pass|return\s*(?:input|data|true|false|null|undefined|0|''|\[\]|\{\}))[^}]*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },
  { regex: /function\s+\w+\s*\([^)]*\)\s*\{[^}]*\/\/.*(?:TODO|FIXME|implement|complete)[^}]*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },

  // Python - Empty function bodies
  { regex: /def\s+\w+(?:Data|Input|User|Value|Result|Process|Calculate|Transform|Compute)\w*\s*\([^)]*\)\s*:\s*(?:pass|return\s+(?:input|data|True|False|None|0|''|\[\]|\{\}))\s*$/gm, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },
  { regex: /def\s+\w+\s*\([^)]*\)\s*:\s*(?:pass|#.*(?:TODO|FIXME|implement|complete))\s*$/gm, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },

  // Java - Empty method bodies
  { regex: /(?:public|private|protected)?\s*\w+\s+\w+(?:Data|Input|User|Value|Result|Process|Calculate|Transform|Compute)\w*\s*\([^)]*\)\s*\{[^}]*?(?:return\s+(?:input|data|true|false|null|0|""|new\s+\w+\s*\(\)))\s*;?\s*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },
  { regex: /(?:public|private|protected)?\s*\w+\s+\w+\s*\([^)]*\)\s*\{[^}]*\/\/.*(?:TODO|FIXME|implement|complete)[^}]*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },

  // C# - Empty method bodies
  { regex: /(?:public|private|protected)?\s*\w+\s+\w+(?:Data|Input|User|Value|Result|Process|Calculate|Transform|Compute)\w*\s*\([^)]*\)\s*\{[^}]*?(?:return\s+(?:input|data|true|false|null|0|""|new\s+\w+\s*\(\)))\s*;?\s*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },
  { regex: /(?:public|private|protected)?\s*\w+\s+\w+\s*\([^)]*\)\s*\{[^}]*\/\/.*(?:TODO|FIXME|implement|complete)[^}]*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },

  // Go - Empty function bodies
  { regex: /func\s+\w+(?:Data|Input|User|Value|Result|Process|Calculate|Transform|Compute)\w*\s*\([^)]*\)\s+\w+\s*\{[^}]*?(?:return\s+(?:input|data|true|false|nil|0|""|\[\]\w+))\s*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },
  { regex: /func\s+\w+\s*\([^)]*\)\s*\{[^}]*\/\/.*(?:TODO|FIXME|implement|complete)[^}]*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },

  // Rust - Empty function bodies
  { regex: /fn\s+\w+(?:Data|Input|User|Value|Result|Process|Calculate|Transform|Compute)\w*\s*\([^)]*\)\s*->\s*\w+\s*\{[^}]*?(?:input|data|true|false|None|0|vec!\s*\[\])\s*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },
  { regex: /fn\s+\w+\s*\([^)]*\)\s*\{[^}]*\/\/.*(?:TODO|FIXME|implement|complete)[^}]*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },

  // Ruby - Empty method bodies
  { regex: /def\s+\w+(?:Data|Input|User|Value|Result|Process|Calculate|Transform|Compute)\w*\s*\([^)]*\)\s*(?:input|data|true|false|nil|0|\[\]|\{\})\s*$/gm, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },
  { regex: /def\s+\w+\s*\([^)]*\)\s*(?:#.*(?:TODO|FIXME|implement|complete))\s*$/gm, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },

  // PHP - Empty function bodies
  { regex: /function\s+\w+(?:Data|Input|User|Value|Result|Process|Calculate|Transform|Compute)\w*\s*\([^)]*\)\s*\{[^}]*?(?:return\s+(?:input|data|true|false|null|0|''|\[\]|\{\}))\s*;?\s*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },
  { regex: /function\s+\w+\s*\([^)]*\)\s*\{[^}]*\/\/.*(?:TODO|FIXME|implement|complete)[^}]*\}/gi, type: "EMPTY_FUNCTION_BODY", severity: "HIGH", category: "incomplete" },

  // COMMENT MISMATCH (comment claims functionality but code doesn't implement it)
  // Note: Multiline patterns are checked per-line, so we look for comment + function on same line or adjacent
  { regex: /\/\/.*(?:encrypts|validates|sanitizes|processes|calculates|transforms|authenticates|hashes).*function.*\{.*return\s+(?:input|data|true|false|null)/gi, type: "COMMENT_MISMATCH", severity: "HIGH", category: "deceptive" },
  { regex: /\/\/.*(?:This function|Function to|Method that).*(?:encrypts|validates|sanitizes|processes).*\{.*pass/gi, type: "COMMENT_MISMATCH", severity: "HIGH", category: "deceptive" },

  // GENERIC ERROR HANDLING (error handling that doesn't actually handle)
  { regex: /catch\s*\([^)]*\)\s*\{[^}]*?(?:An error occurred|Something went wrong|Error occurred|Exception occurred|An error|Something wrong)[^}]*\}/gi, type: "GENERIC_ERROR_HANDLING", severity: "MEDIUM", category: "incomplete" },
  { regex: /catch\s*\([^)]*\)\s*\{[^}]*?\}/gi, type: "EMPTY_CATCH_BLOCK", severity: "HIGH", category: "incomplete" },

  // FULLY IMPLEMENTED CLAIMS (comments claim full implementation but code is stub)
  { regex: /\/\/.*(?:fully implemented|complete implementation|fully functional|fully working|completely implemented|100% complete)/gi, type: "FULLY_IMPLEMENTED_CLAIM", severity: "HIGH", category: "deceptive" },

  // PROCESSING FUNCTIONS WITHOUT LOGIC (function names suggest processing but no logic)
  { regex: /function\s+(process|calculate|transform|compute|generate|build|create|construct)\w*\s*\([^)]*\)\s*\{[^}]*return\s+(?:input|data|param|value|0|''|\[\]|\{\})/gi, type: "PROCESSING_FUNCTION_NO_LOGIC", severity: "HIGH", category: "incomplete" },

  // MISLEADING COMMENTS (comments that don't match implementation)
  // Checked per-line, so pattern looks for comment + implementation on same line
  { regex: /\/\/.*(?:This function|Function to|Method that).*(?:does|performs|handles|implements).*(?:pass|return\s+(?:input|data|true|false|null))/gi, type: "MISLEADING_COMMENT", severity: "MEDIUM", category: "deceptive" },
]

// 3. TEMPORARY CODE PATTERNS (Enhanced with deceptive language detector patterns)
const temporaryCodePatterns = [
  /\/\/.*\b(temporarily disabled|temp disabled|disabled temporarily)\b/i,
  /\/\/.*\b(quick fix|quick hack|temporary fix)\b/i,
  /\/\/.*\b(workaround|work around)\b.*\b(until|for now)\b/i,
  /\/\/.*\b(placeholder|stub|mock)\b.*\b(implementation|data|function)\b/i,
  /\b(temporary|temp |TEMP)\b/gi, // From deceptive language detector - use word boundaries to avoid matching "templates", "template", etc.
]

// DEBUG STATEMENT PATTERNS (only checked if --debug flag is set)
// Cross-language debug/logging patterns
const debugStatementPatterns = [
  // JavaScript/TypeScript/Node.js
  /console\.(log|error|warn|info|debug|trace|dir|table|group|groupEnd|time|timeEnd|assert)\s*\(/gi,
  /\bdebugger\s*;/gi,
  /\balert\s*\(/gi,

  // Python
  /print\s*\(/gi,
  /logging\.(debug|info|warning|warn|error|critical)\s*\(/gi,
  /logger\.(debug|info|warning|warn|error|critical)\s*\(/gi,
  /sys\.stderr\.write\s*\(/gi,
  /sys\.stdout\.write\s*\(/gi,

  // Java
  /System\.out\.(print|println|printf)\s*\(/gi,
  /System\.err\.(print|println|printf)\s*\(/gi,
  /logger\.(debug|info|warn|error|trace|fatal)\s*\(/gi,
  /log\.(debug|info|warn|error|trace|fatal)\s*\(/gi,
  /Log\.(d|i|w|e|v)\s*\(/gi, // Android Log.d, Log.i, etc.

  // C#
  /Console\.(Write|WriteLine|WriteLine)\s*\(/gi,
  /Debug\.(Write|WriteLine|Assert)\s*\(/gi,
  /Trace\.(Write|WriteLine)\s*\(/gi,
  /_logger\.(LogDebug|LogInformation|LogWarning|LogError)\s*\(/gi,
  /logger\.(LogDebug|LogInformation|LogWarning|LogError)\s*\(/gi,

  // PHP
  /error_log\s*\(/gi,
  /var_dump\s*\(/gi,
  /print_r\s*\(/gi,
  /var_export\s*\(/gi,
  /echo\s+\$[a-zA-Z_]/gi, // echo $variable (simple debug)

  // Ruby
  /puts\s+/gi,
  /\bp\s+[a-zA-Z_]/gi, // p variable
  /\bpp\s+[a-zA-Z_]/gi, // pp variable
  /logger\.(debug|info|warn|error|fatal)\s*\(/gi,
  /Rails\.logger\.(debug|info|warn|error|fatal)\s*\(/gi,

  // Go
  /fmt\.(Print|Println|Printf)\s*\(/gi,
  /log\.(Print|Println|Printf|Fatal|Fatalf|Fatalln)\s*\(/gi,

  // Rust
  /println!\s*\(/gi,
  /eprintln!\s*\(/gi,
  /print!\s*\(/gi,
  /eprint!\s*\(/gi,
  /dbg!\s*\(/gi,
  /debug_assert!\s*\(/gi,

  // Kotlin
  /println\s*\(/gi,
  /print\s*\(/gi,
  /Log\.(d|i|w|e|v)\s*\(/gi, // Android Log
  /logger\.(debug|info|warn|error|trace)\s*\(/gi,

  // Swift
  /print\s*\(/gi,
  /NSLog\s*\(/gi,
  /os_log\s*\(/gi,
  /debugPrint\s*\(/gi,

  // C/C++
  /printf\s*\(/gi,
  /fprintf\s*\(/gi,
  /std::cout\s*<</gi,
  /std::cerr\s*<</gi,
  /cout\s*<</gi,
  /cerr\s*<</gi,

  // Dart
  /print\s*\(/gi,
  /debugPrint\s*\(/gi,

  // R
  /print\s*\(/gi,
  /cat\s*\(/gi,
  /message\s*\(/gi,
  /warning\s*\(/gi,

  // Shell scripts (bash/zsh)
  /echo\s+["']?\$[a-zA-Z_]/gi, // echo $variable
  /printf\s+["']/gi,

  // Scala
  /println\s*\(/gi,
  /print\s*\(/gi,
  /Logger\.(debug|info|warn|error)\s*\(/gi,

  // General patterns (catch-all for common debug functions)
  /debug\s*\(/gi,
  /dump\s*\(/gi,
  /trace\s*\(/gi,
]

// 4. INCOMPLETE IMPLEMENTATION PATTERNS (SEDI-style + Code Pattern Detection)
// Cross-language incomplete implementation patterns
const incompletePatterns = [
  // Explicit incomplete implementations - JavaScript/TypeScript
  /throw new Error\s*\(\s*["'].*not implemented.*["']\s*\)/i,
  /throw new Error\s*\(\s*["'].*temporarily unavailable.*["']\s*\)/i,
  /throw new Error\s*\(\s*["'].*not yet implemented.*["']\s*\)/i,
  /throw new Error\s*\(\s*["'].*coming soon.*["']\s*\)/i,
  /throw new Error\s*\(\s*["'].*TODO.*["']\s*\)/i,
  /return null\s*\/\/.*\b(implement|add|complete)\b/i,
  /return undefined\s*\/\/.*\b(implement|add|complete)\b/i,

  // Python incomplete implementations
  /raise\s+(?:NotImplementedError|RuntimeError|ValueError)\s*\(\s*["'].*not implemented.*["']\s*\)/i,
  /raise\s+(?:NotImplementedError|RuntimeError|ValueError)\s*\(\s*["'].*not yet implemented.*["']\s*\)/i,
  /raise\s+(?:NotImplementedError|RuntimeError|ValueError)\s*\(\s*["'].*TODO.*["']\s*\)/i,
  /return None\s*#.*\b(implement|add|complete)\b/i,

  // Java incomplete implementations
  /throw new (?:RuntimeException|IllegalStateException|UnsupportedOperationException)\s*\(\s*["'].*not implemented.*["']\s*\)/i,
  /throw new (?:RuntimeException|IllegalStateException|UnsupportedOperationException)\s*\(\s*["'].*TODO.*["']\s*\)/i,
  /return null\s*;?\s*\/\/.*\b(implement|add|complete)\b/i,

  // C# incomplete implementations
  /throw new (?:NotImplementedException|InvalidOperationException)\s*\(\s*["'].*not implemented.*["']\s*\)/i,
  /throw new (?:NotImplementedException|InvalidOperationException)\s*\(\s*["'].*TODO.*["']\s*\)/i,
  /return null\s*;?\s*\/\/.*\b(implement|add|complete)\b/i,

  // Go incomplete implementations
  /panic\s*\(\s*["'].*not implemented.*["']\s*\)/i,
  /panic\s*\(\s*["'].*TODO.*["']\s*\)/i,
  /return nil\s*\/\/.*\b(implement|add|complete)\b/i,

  // Rust incomplete implementations
  /panic!\s*\(\s*["'].*not implemented.*["']\s*\)/i,
  /panic!\s*\(\s*["'].*TODO.*["']\s*\)/i,
  /unimplemented!\s*\(/i,
  /todo!\s*\(/i,

  // PHP incomplete implementations
  /throw new (?:Exception|RuntimeException)\s*\(\s*["'].*not implemented.*["']\s*\)/i,
  /throw new (?:Exception|RuntimeException)\s*\(\s*["'].*TODO.*["']\s*\)/i,
  /return null\s*;?\s*\/\/.*\b(implement|add|complete)\b/i,

  // Ruby incomplete implementations
  /raise\s+(?:NotImplementedError|RuntimeError)\s*,\s*["'].*not implemented.*["']/i,
  /raise\s+(?:NotImplementedError|RuntimeError)\s*,\s*["'].*TODO.*["']/i,
  /return nil\s*#.*\b(implement|add|complete)\b/i,

  // Kotlin incomplete implementations
  /throw (?:NotImplementedError|IllegalStateException)\s*\(\s*["'].*not implemented.*["']\s*\)/i,
  /throw (?:NotImplementedError|IllegalStateException)\s*\(\s*["'].*TODO.*["']\s*\)/i,
  /return null\s*\/\/.*\b(implement|add|complete)\b/i,

  // Swift incomplete implementations
  /fatalError\s*\(\s*["'].*not implemented.*["']\s*\)/i,
  /fatalError\s*\(\s*["'].*TODO.*["']\s*\)/i,
  /preconditionFailure\s*\(\s*["'].*not implemented.*["']\s*\)/i,

  // C/C++ incomplete implementations
  /abort\s*\(\s*\)/i, // abort() without message
  /exit\s*\(\s*1\s*\)/i, // exit(1) without proper error handling

  // Cross-language comment patterns
  /\/\/.*\b(not implemented|not finished|incomplete)\b/i, // JavaScript/TypeScript/C/C++/Java/C#/Go
  /#.*\b(not implemented|not finished|incomplete)\b/i, // Python/Ruby
  /\/\*.*\b(not implemented|not finished|incomplete)\b.*\*\//i, // Multi-line comments
  /\/\/.*\b(stub|placeholder)\b.*\b(replace|implement)\b/i,
  /#.*\b(stub|placeholder)\b.*\b(replace|implement)\b/i,

  // Generic throw/raise/panic errors (AI often generates these)
  /throw new Error\s*\(\s*["'](?:An error occurred|Something went wrong|Error|Exception|Failed)["']\s*\)/i,
  /throw new Error\s*\(\s*["'][^"']{0,15}["']\s*\)/i, // Very short error messages (< 15 chars)
  /raise\s+(?:Exception|RuntimeError|ValueError)\s*\(\s*["'](?:An error occurred|Something went wrong|Error|Exception|Failed)["']\s*\)/i,
  /panic\s*\(\s*["'](?:An error occurred|Something went wrong|Error|Exception|Failed)["']\s*\)/i,

  // Zod schema patterns (incomplete/superficial validation)
  // Only match truly incomplete schemas - require context indicating incompleteness
  // Pattern 1: Standalone z.string()/z.boolean()/z.number() with incomplete indicator in same line
  /z\.(?:string|number|boolean)\s*\(\s*\)\s*[,;]?\s*(?:\/\/|\/\*).*\b(TODO|FIXME|not implemented|incomplete|add validation|needs validation|stub|placeholder)\b/i,
  // Pattern 2: Empty z.object({}) with incomplete indicator in same line
  /z\.object\s*\(\s*\{\s*\}\s*\)\s*[,;]?\s*(?:\/\/|\/\*).*\b(TODO|FIXME|not implemented|incomplete|add properties|needs properties|stub|placeholder)\b/i,
  // Pattern 3: z.string()/z.boolean()/z.number() with only .optional() or .nullable() and incomplete indicator
  /z\.(?:string|number|boolean)\s*\(\s*\)\s*\.(?:optional|nullable)\s*\(\s*\)\s*[,;]?\s*(?:\/\/|\/\*).*\b(TODO|FIXME|add default|needs default|incomplete|stub)\b/i,
  // Pattern 4: Standalone z.string()/z.boolean()/z.number() at end of line (will check next line in matching logic)
  /z\.(?:string|number|boolean)\s*\(\s*\)\s*[,;]?\s*$/m,
  // Pattern 5: Empty z.object({}) at end of line (will check next line in matching logic)
  /z\.object\s*\(\s*\{\s*\}\s*\)\s*[,;]?\s*$/m,

  // CODE PATTERNS: Functions that always return empty/null/undefined (symptomatic of lazy coding)
  // JavaScript/TypeScript - Functions that always return empty array
  /function\s+\w+(?:Data|List|Items|Results|Records|Users|Items)\w*\s*\([^)]*\)\s*\{[^}]*return\s+\[\]\s*;?\s*\}/gi,
  // JavaScript/TypeScript - Functions that always return empty object
  /function\s+\w+(?:Data|Result|Response|Object|Config|Settings)\w*\s*\([^)]*\)\s*\{[^}]*return\s+\{\}\s*;?\s*\}/gi,
  // JavaScript/TypeScript - Functions that always return null
  /function\s+\w+(?:Data|Result|Value|Item|User)\w*\s*\([^)]*\)\s*\{[^}]*return\s+null\s*;?\s*\}/gi,
  // JavaScript/TypeScript - Functions that always return undefined
  /function\s+\w+(?:Data|Result|Value)\w*\s*\([^)]*\)\s*\{[^}]*return\s+undefined\s*;?\s*\}/gi,

  // Python - Functions that always return empty list/dict/None
  /def\s+\w+(?:Data|List|Items|Results|Records|Users|Items)\w*\s*\([^)]*\)\s*:\s*return\s+\[\]\s*$/gm,
  /def\s+\w+(?:Data|Result|Response|Object|Config|Settings)\w*\s*\([^)]*\)\s*:\s*return\s+\{\}\s*$/gm,
  /def\s+\w+(?:Data|Result|Value|Item|User)\w*\s*\([^)]*\)\s*:\s*return\s+None\s*$/gm,

  // Java - Functions that always return empty collection/null
  /(?:public|private|protected)?\s*\w+\s+\w+(?:Data|List|Items|Results|Records|Users|Items)\w*\s*\([^)]*\)\s*\{[^}]*return\s+(?:new\s+ArrayList\s*\(\)|new\s+LinkedList\s*\(\)|Collections\.emptyList\s*\(\)|null)\s*;?\s*\}/gi,
  /(?:public|private|protected)?\s*\w+\s+\w+(?:Data|Result|Response|Object|Config|Settings)\w*\s*\([^)]*\)\s*\{[^}]*return\s+(?:new\s+HashMap\s*\(\)|new\s+LinkedHashMap\s*\(\)|Collections\.emptyMap\s*\(\)|null)\s*;?\s*\}/gi,
  /(?:public|private|protected)?\s*\w+\s+\w+(?:Data|Result|Value|Item|User)\w*\s*\([^)]*\)\s*\{[^}]*return\s+null\s*;?\s*\}/gi,

  // C# - Functions that always return empty collection/null
  /(?:public|private|protected)?\s*\w+\s+\w+(?:Data|List|Items|Results|Records|Users|Items)\w*\s*\([^)]*\)\s*\{[^}]*return\s+(?:new\s+List\s*<[^>]+>\s*\(\)|Enumerable\.Empty\s*<[^>]+>\s*\(\)|null)\s*;?\s*\}/gi,
  /(?:public|private|protected)?\s*\w+\s+\w+(?:Data|Result|Response|Object|Config|Settings)\w*\s*\([^)]*\)\s*\{[^}]*return\s+(?:new\s+Dictionary\s*<[^>]+>\s*\(\)|null)\s*;?\s*\}/gi,
  /(?:public|private|protected)?\s*\w+\s+\w+(?:Data|Result|Value|Item|User)\w*\s*\([^)]*\)\s*\{[^}]*return\s+null\s*;?\s*\}/gi,

  // Go - Functions that always return empty slice/map/nil
  /func\s+\w+(?:Data|List|Items|Results|Records|Users|Items)\w*\s*\([^)]*\)\s+\[\]\w+\s*\{[^}]*return\s+\[\]\w+\s*\}/gi,
  /func\s+\w+(?:Data|Result|Response|Object|Config|Settings)\w*\s*\([^)]*\)\s+map\[[^\]]+\]\w+\s*\{[^}]*return\s+make\s*\(map\[[^\]]+\]\w+\)\s*\}/gi,
  /func\s+\w+(?:Data|Result|Value|Item|User)\w*\s*\([^)]*\)\s+\*?\w+\s*\{[^}]*return\s+nil\s*\}/gi,

  // Rust - Functions that always return empty vector/map/None
  /fn\s+\w+(?:Data|List|Items|Results|Records|Users|Items)\w*\s*\([^)]*\)\s*->\s*Vec\s*<[^>]+>\s*\{[^}]*vec!\s*\[\]\s*\}/gi,
  /fn\s+\w+(?:Data|Result|Response|Object|Config|Settings)\w*\s*\([^)]*\)\s*->\s*HashMap\s*<[^>]+>\s*\{[^}]*HashMap::new\s*\(\s*\)\s*\}/gi,
  /fn\s+\w+(?:Data|Result|Value|Item|User)\w*\s*\([^)]*\)\s*->\s*Option\s*<[^>]+>\s*\{[^}]*None\s*\}/gi,

  // Ruby - Functions that always return empty array/hash/nil
  /def\s+\w+(?:Data|List|Items|Results|Records|Users|Items)\w*\s*\([^)]*\)\s*\[\]\s*$/gm,
  /def\s+\w+(?:Data|Result|Response|Object|Config|Settings)\w*\s*\([^)]*\)\s*\{\}\s*$/gm,
  /def\s+\w+(?:Data|Result|Value|Item|User)\w*\s*\([^)]*\)\s*nil\s*$/gm,

  // PHP - Functions that always return empty array/null
  /function\s+\w+(?:Data|List|Items|Results|Records|Users|Items)\w*\s*\([^)]*\)\s*\{[^}]*return\s+\[\]\s*;?\s*\}/gi,
  /function\s+\w+(?:Data|Result|Response|Object|Config|Settings)\w*\s*\([^)]*\)\s*\{[^}]*return\s+\[\]\s*;?\s*\}/gi,
  /function\s+\w+(?:Data|Result|Value|Item|User)\w*\s*\([^)]*\)\s*\{[^}]*return\s+null\s*;?\s*\}/gi,

  // Kotlin - Functions that always return empty list/map/null
  /fun\s+\w+(?:Data|List|Items|Results|Records|Users|Items)\w*\s*\([^)]*\)\s*:\s*List\s*<[^>]+>\s*\{[^}]*return\s+emptyList\s*\(\s*\)\s*\}/gi,
  /fun\s+\w+(?:Data|Result|Response|Object|Config|Settings)\w*\s*\([^)]*\)\s*:\s*Map\s*<[^>]+>\s*\{[^}]*return\s+emptyMap\s*\(\s*\)\s*\}/gi,
  /fun\s+\w+(?:Data|Result|Value|Item|User)\w*\s*\([^)]*\)\s*:\s*\w+\?\s*\{[^}]*return\s+null\s*\}/gi,

  // Async functions that immediately resolve (no-op async) - JavaScript/TypeScript
  /async\s+function\s+\w+\s*\([^)]*\)\s*\{[^}]*return\s+Promise\.resolve\s*\([^)]*\)\s*;?\s*\}/gi,
  /async\s+function\s+\w+\s*\([^)]*\)\s*\{[^}]*return\s+Promise\.resolve\(\)\s*;?\s*\}/gi,

  // Python - Async functions that return immediately
  /async\s+def\s+\w+\s*\([^)]*\)\s*:\s*return\s+(?:\[\]|\{\}|None)\s*$/gm,

  // C# - Async functions that return immediately
  /async\s+Task\s*<[^>]+>\s+\w+\s*\([^)]*\)\s*\{[^}]*return\s+Task\.FromResult\s*\([^)]*\)\s*;?\s*\}/gi,

  // Rust - Async functions that return immediately
  /async\s+fn\s+\w+\s*\([^)]*\)\s*->\s*Result\s*<[^>]+>\s*\{[^}]*Ok\s*\([^)]*\)\s*\}/gi,

  // Validation functions that always return true/false - JavaScript/TypeScript
  /function\s+(?:validate|check|verify|isValid|canAccess|hasPermission)\w*\s*\([^)]*\)\s*\{[^}]*return\s+(?:true|false)\s*;?\s*\}/gi,

  // Python - Validation functions that always return True/False
  /def\s+(?:validate|check|verify|is_valid|can_access|has_permission)\w*\s*\([^)]*\)\s*:\s*return\s+(?:True|False)\s*$/gm,

  // Java - Validation methods that always return true/false
  /(?:public|private|protected)?\s*boolean\s+(?:validate|check|verify|isValid|canAccess|hasPermission)\w*\s*\([^)]*\)\s*\{[^}]*return\s+(?:true|false)\s*;?\s*\}/gi,

  // C# - Validation methods that always return true/false
  /(?:public|private|protected)?\s*bool\s+(?:Validate|Check|Verify|IsValid|CanAccess|HasPermission)\w*\s*\([^)]*\)\s*\{[^}]*return\s+(?:true|false)\s*;?\s*\}/gi,

  // Go - Validation functions that always return true/false
  /func\s+(?:validate|check|verify|isValid|canAccess|hasPermission)\w*\s*\([^)]*\)\s+bool\s*\{[^}]*return\s+(?:true|false)\s*\}/gi,

  // Rust - Validation functions that always return true/false
  /fn\s+(?:validate|check|verify|is_valid|can_access|has_permission)\w*\s*\([^)]*\)\s*->\s*bool\s*\{[^}]*return\s+(?:true|false)\s*;?\s*\}/gi,

  // Ruby - Validation methods that always return true/false
  /def\s+(?:validate|check|verify|is_valid|can_access|has_permission)\w*\s*\([^)]*\)\s*(?:true|false)\s*$/gm,

  // PHP - Validation functions that always return true/false
  /function\s+(?:validate|check|verify|isValid|canAccess|hasPermission)\w*\s*\([^)]*\)\s*\{[^}]*return\s+(?:true|false)\s*;?\s*\}/gi,

  // Database/API functions that return hardcoded data - JavaScript/TypeScript
  /function\s+(?:fetch|get|query|load|retrieve)\w*(?:Data|User|Item|Record)\w*\s*\([^)]*\)\s*\{[^}]*return\s+\{[^}]*:\s*['"][^'"]*['"][^}]*\}\s*;?\s*\}/gi,

  // Python - Functions that return hardcoded data
  /def\s+(?:fetch|get|query|load|retrieve)\w*(?:Data|User|Item|Record)\w*\s*\([^)]*\)\s*:\s*return\s+\{[^}]*:\s*['"][^'"]*['"][^}]*\}\s*$/gm,

  // Java - Methods that return hardcoded data
  /(?:public|private|protected)?\s*\w+\s+(?:fetch|get|query|load|retrieve)\w*(?:Data|User|Item|Record)\w*\s*\([^)]*\)\s*\{[^}]*return\s+new\s+\w+\s*\([^)]*['"][^'"]*['"][^}]*\)\s*;?\s*\}/gi,
]

// 5. COMMENTED OUT CODE PATTERNS (review lifecycle and callers before restoration)
// Focus on actual executable code, exclude documentation and examples
// Cross-language commented code patterns
const commentedCodePatterns = [
  // JavaScript/TypeScript - Commented out function/class declarations
  /^\s*\/\/\s*(export\s+)?(async\s+)?function\s+\w+\s*\(/i,
  /^\s*\/\/\s*(private|public|protected)?\s*(async\s+)?\w+\s*\(/i, // method declarations
  /^\s*\/\/\s*(export\s+)?class\s+\w+\s*\{/i,

  // Python - Commented out function/class declarations
  /^\s*#\s*def\s+\w+\s*\(/i,
  /^\s*#\s*class\s+\w+\s*\(/i,
  /^\s*#\s*async\s+def\s+\w+\s*\(/i,

  // Java/C# - Commented out method/class declarations
  /^\s*\/\/\s*(public|private|protected|static)?\s*(async\s+)?\w+\s+\w+\s*\(/i,
  /^\s*\/\/\s*(public|private|protected)?\s*class\s+\w+\s*\{/i,

  // Go - Commented out function declarations
  /^\s*\/\/\s*func\s+\w+\s*\(/i,

  // Rust - Commented out function/struct/enum declarations
  /^\s*\/\/\s*(pub\s+)?fn\s+\w+\s*\(/i,
  /^\s*\/\/\s*(pub\s+)?struct\s+\w+\s*\{/i,
  /^\s*\/\/\s*(pub\s+)?enum\s+\w+\s*\{/i,

  // PHP - Commented out function/class declarations
  /^\s*\/\/\s*function\s+\w+\s*\(/i,
  /^\s*\/\/\s*class\s+\w+\s*\{/i,

  // Ruby - Commented out method/class declarations
  /^\s*#\s*def\s+\w+\s*\(/i,
  /^\s*#\s*class\s+\w+\s*\(/i,

  // Kotlin - Commented out function/class declarations
  /^\s*\/\/\s*(fun|class)\s+\w+\s*\(/i,

  // Swift - Commented out function/class declarations
  /^\s*\/\/\s*func\s+\w+\s*\(/i,
  /^\s*\/\/\s*class\s+\w+\s*\{/i,

  // C/C++ - Commented out function declarations
  /^\s*\/\/\s*\w+\s+\w+\s*\(/i,

  // Multi-line comment patterns (/* */ style)
  /\/\*\s*(export\s+)?(async\s+)?function\s+\w+\s*\(/i,
  /\/\*\s*def\s+\w+\s*\(/i,
  /\/\*\s*func\s+\w+\s*\(/i,
  /\/\*\s*(pub\s+)?fn\s+\w+\s*\(/i,

  // Commented out variable assignments with actual values
  /^\s*\/\/\s*(export\s+)?(const|let|var)\s+\w+\s*=\s*(async\s+)?\(/i,
  /^\s*\/\/\s*(export\s+)?(const|let|var)\s+\w+\s*=\s*\{/i,
  /^\s*\/\/\s*(export\s+)?(const|let|var)\s+\w+\s*=\s*\[/i,
  /^\s*\/\/\s*(export\s+)?(const|let|var)\s+\w+\s*=\s*['"]/i,
  /^\s*\/\/\s*(export\s+)?(const|let|var)\s+\w+\s*=\s*\d+/i,

  // Commented out method calls (actual execution, not examples)
  // Exclude descriptive comments about files (e.g., "// pyproject.toml (Poetry)")
  // Exclude descriptive comments (e.g., "// PowerShell (default on Windows 10+)")
  /^\s*\/\/\s*(?!\w+\.(toml|txt|py|js|ts|json|yaml|yml|md|makefile|cmake|gradle|pom|xml)\s*\()(?!.*\(.*\)\s*$)\w+\.\w+\s*\(/i,
  // Exclude descriptive comments like "// PowerShell (description)" - these are not method calls
  // Only match if it looks like an actual method call (lowercase method name, or await, or dot notation)
  // Pattern must start with lowercase letter (not uppercase like "PowerShell")
  /^\s*\/\/\s*(await\s+)?[a-z][a-z0-9_]*\s*\(/i, // Lowercase method names (actual code) - must start with lowercase
  /^\s*\/\/\s*\w+\.\w+\s*\(/i, // Method calls with dot notation

  // Commented out control flow and error handling (only actual code)
  /^\s*\/\/\s*if\s*\(/i,
  /^\s*\/\/\s*for\s*\(/i,
  /^\s*\/\/\s*while\s*\(/i,
  /^\s*\/\/\s*switch\s*\(/i,
  /^\s*\/\/\s*try\s*\{/i,
  /^\s*\/\/\s*catch\s*\(/i,
  /^\s*\/\/\s*finally\s*\{/i,
  /^\s*\/\/\s*throw\s+new\s+\w+\s*\(/i,
  /^\s*\/\/\s*return\s+\w+\s*[\.;]/i, // return statements with identifiers followed by semicolon or dot
  /^\s*\/\/\s*return\s+['"][^'"]*['"]/i, // return statements with complete string literals
  /^\s*\/\/\s*return\s+\d+/i, // return statements with numbers
  /^\s*\/\/\s*return\s+\{.*\}/i, // return statements with object literals
  /^\s*\/\/\s*return\s+\[.*\]/i, // return statements with array literals

  // Commented out JSX/React component usage (not declarations)
  /^\s*\/\/\s*<[A-Z]\w*/i,
]

// 6. BUSINESS LOGIC EXCLUSIONS - LOADED FROM CONFIG FILE (after config loads)
// ⚠️  All line-level exclusion patterns are in .todo-tracker.config.js
//     DO NOT add exclusions here - use the config file instead!
// Note: businessExclusions is declared earlier (before config loading)

// 6. FILE EXCLUSIONS - LOADED FROM CONFIG FILE (after config loads)
// ⚠️  All exclusion patterns are in .todo-tracker.config.js
//     DO NOT add exclusions here - use the config file instead!
// Note: excludeFiles is declared earlier (before config loading)

// NOTE: No fallback needed for excludeFiles
// If config fails to load, shouldExcludeFile() will handle exclusions via:
// 1. Hardcoded script/reports exclusion (always applied)
// 2. Gitignore patterns (always checked)
// 3. Test file detection (if enabled)
// This ensures the script still works even if config is missing, without duplicating exclusion logic

// ENHANCED PRIORITY CLASSIFICATION SYSTEM (Blocker/Critical/Major/Minor)
const priorityLevels = {
  blocker: {
    triggers: ["auth", "security", "database", "migration", "production", "not implemented", "FOR_NOW", "IN_PRODUCTION", "COMMENTED_OUT_CODE", "SIMPLIFIED", "WORKAROUND", "STUB_IN_PRODUCTION", "PARTIAL_IMPLEMENTATION", "MINIMAL_IMPLEMENTATION"],
    impact: "Prevents production deployment - commented code causing type errors, incomplete implementations, workarounds",
    priority: 1,
  },
  critical: {
    triggers: ["api", "validation", "error", "exception", "data", "service", "integration"],
    impact: "Breaks core application functionality",
    priority: 2,
  },
  major: {
    triggers: ["ui", "ux", "analytics", "performance", "feature", "component"],
    impact: "Impacts user experience",
    priority: 3,
  },
  minor: {
    triggers: ["documentation", "cleanup", "refactor", "console.log", "comment", "style"],
    impact: "Code quality maintenance",
    priority: 4,
  },
}

// LEGACY COMPATIBILITY - Priority Categories for categorization
const priorityCategories = {
  blocker: {
    keywords: ["auth", "security", "database", "migration", "production", "not implemented", "FOR_NOW", "IN_PRODUCTION", "COMMENTED_OUT_CODE"],
    patterns: ["CRITICAL"],
    description: "Critical for production deployment - commented code causing type errors",
  },
  critical: {
    keywords: ["api", "integration", "validation", "error", "user", "data", "service", "temporarily unavailable", "TODO", "FIXME", "HACK"],
    patterns: ["HIGH"],
    description: "High impact on functionality",
  },
  high: {
    keywords: ["ui", "ux", "performance", "optimization", "feature", "console.log"],
    patterns: ["MEDIUM"],
    description: "Medium impact on user experience",
  },
  medium: {
    keywords: ["documentation", "comment", "cleanup", "refactor", "style"],
    description: "Low impact maintenance items",
  },
}

// Crisp action guidance for each issue type (one-liners)
// Get actionable guidance for a specific issue type
// Returns guidance object with fix suggestions and explanations
// @param {string} issueType - Type of issue (e.g., 'EXPLICIT_TODO', 'MASKED_TODO')
// @returns {Object} Guidance object with fix suggestions
function getIssueGuidance(issueType) {
  const guidance = {
    // Deceptive patterns - FIX IMMEDIATELY
    SIMPLIFIED: "Replace simplified code with full implementation",
    SIMPLIFIED_FOR: "Implement complete solution per requirements",
    WORKAROUND: "Replace workaround with proper integration",
    STUB_IMPLEMENTATION: "Complete stub with production code",
    MINIMAL_IMPLEMENTATION: "Expand to full feature implementation",
    QUICK_HACK: "Replace with architecturally sound solution",
    BYPASS_SOLUTION: "Implement proper business logic",
    SHORTCUT_SOLUTION: "Use standard implementation patterns",
    QUICK_FIX: "Apply proper fix with testing",
    PARTIAL_IMPLEMENTATION: "Complete missing functionality",
    ACCEPTABLE_EXCEEDED: "Add proper validation & error handling",

    // Incomplete features - IMPLEMENT MISSING PARTS
    WOULD_NEED: "Add missing service integration",
    SHOULD_BE_IMPLEMENTED: "Complete planned feature",
    INCOMPLETE_ADMISSION: "Finish incomplete functionality",
    UNIMPLEMENTED_FEATURE: "Implement missing feature",
    PLACEHOLDER_VALUES: "Replace with real data/service",
    RETURN_BASIC: "Add proper error handling",
    TEMPORARY_SOLUTION: "Replace with permanent solution",

    // Conditional future implementation patterns
    CONDITIONAL_FUTURE_IMPLEMENTATION: "Implement the conditional feature instead of deferring",
    CONDITIONAL_REQUIREMENT: "Address the conditional requirement",
    FULL_IMPLEMENTATION_REQUIREMENT: "Complete full implementation with all requirements",
    PLACEHOLDER_WITH_REQUIREMENT: "Replace placeholder with full implementation meeting requirements",

    // Partial implementation patterns
    PARTIAL_IMPLEMENTATION: "Complete the partial implementation",
    NOT_YET_IMPLEMENTED_WITH_REASON: "Implement the feature addressing the stated requirement",

    // Explicit implementation flags
    EXPLICIT_IMPLEMENTATION_PENDING: "CRITICAL: Complete implementation marked as pending",
    EXPLICIT_PLACEHOLDER_STATUS: "CRITICAL: Replace placeholder status with real implementation",

    // Future dynamic loading patterns
    FUTURE_DYNAMIC_LOADING: "Implement dynamic loading instead of deferring",
    NOT_YET_EXPLICIT: "Complete the explicitly deferred implementation",

    // Technical debt - REFACTOR
    HARDCODED_VALUES: "Move to config/contract",
    UNSAFE_ASSUMPTIONS: "Add validation & error handling",
    SILENT_FAILURES: "Add error logging",
    DEPRECATED_CODE: "Update to modern patterns",
    BACKWARDS_COMPATIBILITY: "Plan migration",

    // Temporal - FIX FOR PRODUCTION
    FOR_NOW: "Implement production solution",
    IN_PRODUCTION: "Fix production deployment issues",
    TEMPORAL_LANGUAGE: "Replace temporary with permanent code",

    // Explicit markers - COMPLETE TASKS
    EXPLICIT_TODO: "Complete TODO and remove comment",
    IMPORTANT_NOTES: "Address noted requirement",

    // Python-specific patterns - COMPLETE IMPLEMENTATION
    PYTHON_NOT_IMPLEMENTED_ERROR: "Replace NotImplementedError with actual implementation",
    PYTHON_PASS_TODO: "Implement method functionality and remove pass statement",
    PYTHON_PASS_FIXME: "Fix the issue and replace pass with proper code",
    PYTHON_PASS_HACK: "Replace hack with proper implementation",
    PYTHON_PASS_XXX: "Complete placeholder implementation",
    PYTHON_PASS_BUG: "Fix bug and implement proper logic",
    PYTHON_ELLIPSIS: "Replace ellipsis (...) with actual implementation",
    PYTHON_IMPLEMENTATION_NEEDED: "Complete the noted implementation",
    PYTHON_NOTIMPLEMENTED_CONSTANT: "Replace NotImplemented constant with actual implementation",
    PYTHON_ASSERT_FALSE_TODO: "Replace assert False with actual implementation",
    PYTHON_RAISE_TODO: "Replace TODO exception with actual implementation",
    PYTHON_PRAGMA_NO_COVER_TODO: "Implement the noted functionality",
    PYTHON_TYPE_IGNORE_TODO: "Complete the implementation and remove type ignore",
    PYTHON_PYLIN_DISABLE_TODO: "Fix the code quality issue and remove pylint disable",
    PYTHON_NOQA_TODO: "Address the code quality issue and remove noqa comment",
    PYTHON_DOCSTRING_TODO: "Complete the implementation mentioned in docstring",
    PYTHON_PASS_ONLY_FUNCTION: "Implement function body instead of just pass",
    PYTHON_MAIN_PASS: "Implement main block functionality",
    PYTHON_CLASS_ELLIPSIS: "Complete class definition instead of ellipsis",
    PYTHON_METHOD_ELLIPSIS: "Complete method definition instead of ellipsis",
    PYTHON_PASS_ONLY_CLASS: "Implement class body instead of just pass",
    PYTHON_RETURN_NONE_ONLY: "Implement proper return value instead of None",
    PYTHON_RETURN_EMPTY_LIST: "Implement proper return logic instead of empty list",
    PYTHON_RETURN_EMPTY_DICT: "Implement proper return logic instead of empty dict",
    PYTHON_SUPER_ONLY_METHOD: "Add method-specific logic beyond super() call",
    PYTHON_GENERIC_EXCEPTION_TODO: "Replace TODO exception with proper implementation",
    PYTHON_PLACEHOLDER_COMMENT: "Replace placeholder implementation with real code",
    PYTHON_NEEDS_IMPLEMENTATION: "Complete the noted implementation",
    PYTHON_WIP_COMMENT: "Finish the work in progress",

    // AI-Generated Code Patterns - REPLACE PLACEHOLDERS
    AI_PLACEHOLDER_IMPLEMENTATION: "Replace placeholder implementation with actual logic",
    AI_ASYNC_PLACEHOLDER: "Implement proper async logic instead of placeholder",
    AI_MOCK_PLACEHOLDER: "Replace mock implementation with real functionality",
    AI_BASIC_LOGGING: "Implement comprehensive logging configuration",
    AI_EMPTY_COLLECTION_PLACEHOLDER: "Populate collection with actual data instead of empty placeholder",

    // AI-Generated Code Security & Quality Issues (from research)
    AI_HARDCODED_SECRET: "CRITICAL: Remove hardcoded secrets - use environment variables or secure storage",
    AI_HARDCODED_SECRET_VALUE: "CRITICAL: Move secrets to environment variables - security vulnerability",
    AI_SQL_INJECTION_RISK: "CRITICAL: Use parameterized queries - f-string SQL is vulnerable to injection",
    AI_EMPTY_EXCEPTION_HANDLER: "Add proper error handling - empty exception handlers hide errors",
    AI_MISSING_SECURITY_FEATURE: "CRITICAL: Implement missing security feature (validation, auth, etc.)",
    AI_LITERAL_COMMENT: "Improve comment quality - literal comments that restate code are AI-generated pattern",
    AI_GENERIC_VARIABLE_NAME: "Use descriptive variable names - generic names (data, result, item) indicate AI code",
    AI_GENERIC_FUNCTION_NAME: "Use specific function names - generic names (process, handle, get) indicate AI code",
    AI_MISSING_ERROR_HANDLING: "Add error handling and edge case consideration - AI code often lacks this",

    // Disabled/Skipped Tests (incomplete test coverage)
    DISABLED_TEST: "Review skipped tests against the accepted current behavior; repair stale assertions rather than restoring retired behavior to pass them",
    DISABLED_TEST_ANNOTATION: "Review the skip reason and current lifecycle; align tests with the accepted owner behavior and document valid exclusions",
    PENDING_TEST: "Complete pending tests - incomplete test implementation",
    DISABLED_TEST_COMMENT: "Review commented-out tests for current relevance; update stale expectations and preserve approved retirement boundaries",

    // Feature Flags & Temporary Conditionals (commonly missed)
    HARDCODED_FEATURE_FLAG: "Replace hardcoded true/false with proper feature flag system",
    DEAD_CODE_CONDITIONAL: "Remove dead code conditional - always true/false branches",
    TEMPORARY_FEATURE_FLAG: "Remove temporary feature flag - should be properly implemented or removed",

    // Deprecated Code Patterns (incomplete migration)
    DEPRECATED_CODE_NOT_MIGRATED: "Migrate deprecated code to new implementation - incomplete migration",
    DEPRECATED_CODE_MARKER: "Complete migration from deprecated code - old code still present",
    LEGACY_CODE_NOT_REPLACED: "Replace legacy code with modern implementation - incomplete replacement",

    // Magic Numbers & Hardcoded Values (incomplete configuration)
    HARDCODED_CONFIG_VALUE: "Move hardcoded configuration value to config file or environment variable",
    MAGIC_NUMBER_TODO: "Extract magic number to constant as noted in TODO",

    // Incomplete Error Handling (catch but do nothing meaningful)
    EMPTY_CATCH_BLOCK: "Add proper error handling - empty catch blocks hide errors",
    INCOMPLETE_ERROR_HANDLING: "Complete error handling - only logging is insufficient",
    PYTHON_INCOMPLETE_EXCEPTION: "Add proper exception handling - pass/print is insufficient",

    // Missing Null/Undefined Checks (incomplete validation)
    MISSING_NULL_CHECK_TODO: "Add null/undefined validation as noted in TODO",

    // Temporary Workarounds (commonly become permanent)
    TEMPORARY_WORKAROUND: "Replace temporary workaround with proper solution - workarounds become permanent",
    TEMPORARY_WORKAROUND_COMMENT: "Replace temporary workaround with proper solution",
    WORKAROUND_PATTERN: "Replace workaround with proper implementation - temporary fixes become permanent",

    // Incomplete Refactoring (old and new code both present)
    INCOMPLETE_REFACTORING: "Complete refactoring - remove old code after migration",
    INCOMPLETE_CLEANUP: "Complete cleanup - remove old/legacy/deprecated code",
    INCOMPLETE_CLEANUP_COMMENT: "Complete cleanup - remove old/legacy/deprecated code as noted",

    // Stub Implementations in Production
    STUB_IN_PRODUCTION: "CRITICAL: Replace stub/mock implementation with real production code",
    STUB_REPLACEMENT_TODO: "Replace stub/mock implementation with real code as noted in TODO",

    // Missing Type Definitions (incomplete type safety)
    ANY_TYPE_USAGE: "Replace 'any' type with proper type definition for type safety",
    MISSING_TYPE_DEFINITION: "Add proper type definition as noted in TODO",
    TYPE_IGNORE_WITHOUT_TODO: "Add TODO explaining why type ignore is needed, or fix the type issue",

    // Incomplete Resource Cleanup
    MISSING_RESOURCE_CLEANUP: "Add proper resource cleanup (close/cleanup/release/dispose) as noted in TODO",

    // Missing Configuration/Environment Variables
    MISSING_CONFIG_TODO: "Move configuration to config file or environment variable as noted in TODO",
    HARDCODED_CONFIG_TODO: "Extract hardcoded configuration to config file as noted in TODO",

    // Incomplete Dependency Management
    INCOMPLETE_DEPENDENCY_MANAGEMENT: "Complete dependency update/upgrade/replacement as noted in TODO",
    OUTDATED_DEPENDENCY: "Update outdated dependency to current version - security and compatibility risk",

    // Developer Forum Patterns - Code Quality Issues
    UNUSED_CODE_TODO: "Remove unused/dead code as noted in TODO - reduces maintenance burden",
    UNUSED_CODE_COMMENT: "Remove unused/dead code - commonly reported in developer forums",
    DUPLICATE_CODE_TODO: "Refactor duplicate code as noted in TODO - AI often generates redundant blocks",
    DUPLICATE_CODE_COMMENT: "Refactor duplicate code - commonly reported in AI-generated code",
    COMPLEX_CODE_TODO: "Simplify complex code as noted in TODO - improve maintainability",
    COMPLEX_CODE_COMMENT: "Simplify complex code - overly complex routines are defect indicators",
    DISABLED_CODE_BLOCK: "Remove or enable disabled code - disabled code is a software defect indicator",
    DISABLED_CODE_TODO: "Remove or enable disabled code as noted in TODO",
    COPY_PASTE_CODE: "Refactor copy-paste code - AI often generates similar blocks",
    COPY_PASTE_SOURCE: "Verify copy-paste code from external sources (Stack Overflow, etc.) - unverified code may have issues",
    PERFORMANCE_TODO: "Optimize performance issue as noted in TODO - AI code often has performance problems",
    PERFORMANCE_COMMENT: "Optimize performance - commonly reported in AI-generated code",
    INCONSISTENT_CODE_TODO: "Standardize inconsistent code style as noted in TODO",
    INCONSISTENT_CODE_COMMENT: "Standardize inconsistent code style - AI often generates inconsistent patterns",
    MISSING_EDGE_CASE_TODO: "Add edge case handling as noted in TODO - AI code often misses edge cases",
    MISSING_EDGE_CASE_COMMENT: "Add edge case handling - commonly reported missing in AI-generated code",

    // Commented code may record an intentional retirement; inspect its owner first.
    COMMENTED_OUT_CODE: "Review why the code is commented; preserve accepted retirement and inactive behavior; restore only a confirmed defect in a capability intended to be active",

    // False assurance patterns - VERIFY ACTUALLY WORKS
    FALSE_ASSURANCE: "Verify code actually works - don't trust appearances",
    CONDITIONAL_SUCCESS: "Review success conditions - may not work in all cases",
    FALSE_SUCCESS: "Remove success reporting that can hide failed or incomplete work",
    FAKE_RUNTIME_SUCCESS: "Remove fake success/fill paths; use the real runtime or paper-broker seam",
    LOCAL_RUNTIME_OVERRIDE: "Route the value through the owned control/policy service instead of a local override",
    RUNTIME_FALLBACK_DEFAULT: "Remove runtime-changing fallback/default or move it to the owning policy layer",
    RUNTIME_GUARDRAIL_BYPASS: "Use the owned auth/risk/broker/control guardrail path instead of bypassing it",

    // Uncertain language - CLARIFY
    UNCERTAIN_LANGUAGE: "Clarify uncertainty - replace tentative language with concrete implementation",

    // New patterns from test projects analysis
    BLAME_SHIFTING: "Address blame-shifting comments - take ownership of code quality issues",
    KNOWN_ISSUE_ACCEPTANCE: "Fix known issues instead of accepting them - 'known issue' often means 'won't fix'",
    DEFERRED_WORK_SPECIFIC: "Complete deferred work - 'will fix' and 'next sprint' often never happen",
    FALSE_QUALITY_CLAIM: "Verify quality claims match code reality - comments may claim quality code doesn't have",
    AI_GENERATED_PHRASING: "Review for accuracy - AI-generated phrasing may be generic",

    // Generic comments - IMPROVE
    OVERLY_GENERIC_COMMENT: "Add meaningful context - comment is too generic",
    REDUNDANT_COMMENT: "Remove or improve - comment states the obvious",
    VAGUE_COMMENT: "Add specific details - comment lacks context",

    // Deferred fixes - COMPLETE NOW
    DEFERRED_FIX: "Complete fix now - don't defer without context",
    GENERIC_TODO: "Add specific implementation details - generic TODO is not actionable",

    // Security issues - FIX IMMEDIATELY
    INSECURE_COMMENT: "Review security implementation - comment suggests insecure code",
    HARDCODED_SECRET: "Move to environment variables - never hardcode secrets",
    INSECURE_INPUT: "Add input validation - dangerous function without validation",

    // AI markers - REVIEW
    AI_GENERATED_MARKER: "Review AI-generated code for completeness and correctness",

    // Misleading security functions - FIX IMMEDIATELY
    MISLEADING_SECURITY_FUNCTION: "Implement actual security logic - function name suggests security but implementation is basic",
    EMPTY_FUNCTION_BODY: "Complete function implementation - descriptive name but empty/basic body",
    COMMENT_MISMATCH: "Fix comment or implementation - comment claims functionality but code doesn't implement it",
    GENERIC_ERROR_HANDLING: "Add proper error handling - generic messages don't help debugging",
    EMPTY_CATCH_BLOCK: "Add error handling logic - empty catch blocks hide errors",
    FULLY_IMPLEMENTED_CLAIM: "Verify implementation - comment claims full implementation but code may be incomplete",
    PROCESSING_FUNCTION_NO_LOGIC: "Add processing logic - function name suggests processing but just returns input",
    MISLEADING_COMMENT: "Update comment to match implementation or fix implementation to match comment",

    // Code pattern detection - FIX IMMEDIATELY
    EMPTY_RETURN_PATTERN: "Verify the current contract; an empty result may be an intentional inactive or compatibility response",
    NO_OP_ASYNC: "Verify the current owner decision; preserve intentional no-op behavior and implement only a confirmed active-feature defect",
    ALWAYS_RETURNS_BOOLEAN: "Verify the current contract; a constant result may preserve an intentional inactive or compatibility response",

    // Error handling patterns
    GENERIC_ERROR_THROW: "Add specific error context - generic error messages don't help debugging",
    MISSING_ERROR_THROW: "Add error throwing - error condition detected but not thrown",
    INADEQUATE_ERROR_HANDLING: "Improve error handling - catch block doesn't properly handle errors",

    // Zod validation patterns
    INCOMPLETE_ZOD_SCHEMA: "Complete Zod schema - empty or minimal schema provides no validation",
    SUPERFICIAL_ZOD_VALIDATION: "Add validation constraints - schema only checks type, not constraints",

    // Hardcoded dummy/fake data patterns - INDICATES FAKE/DUMMY APP
    HARDCODED_DUMMY_USER: "Replace with real user data - hardcoded dummy user indicates fake app",
    HARDCODED_DUMMY_EMAIL: "Replace with real email - hardcoded example.com email indicates fake app",
    HARDCODED_DUMMY_PASSWORD: "CRITICAL: Remove hardcoded password - security vulnerability",
    HARDCODED_DUMMY_PHONE: "Replace with real phone - hardcoded dummy phone indicates fake app",
    HARDCODED_LOREM_IPSUM: "Replace with real content - lorem ipsum indicates placeholder content",
    HARDCODED_PLACEHOLDER_TEXT: "Replace with real content - placeholder text indicates incomplete",
    HARDCODED_DUMMY_ID: "Replace with real ID - hardcoded dummy ID indicates fake data",
    HARDCODED_DUMMY_URL: "Replace with real URL - hardcoded example/test URL indicates fake app",
    HARDCODED_DUMMY_ADDRESS: "Replace with real address - hardcoded dummy address indicates fake app",
    HARDCODED_DUMMY_LOCATION: "Replace with real location - hardcoded dummy location indicates fake app",
    HARDCODED_DUMMY_DATE: "Replace with real date - hardcoded dummy date indicates fake data",
    HARDCODED_DUMMY_ARRAY: "Replace with real data - hardcoded dummy array indicates fake app",
    HARDCODED_DUMMY_OBJECT: "Replace with real data - hardcoded dummy object indicates fake app",
    HARDCODED_DUMMY_RESPONSE: "Replace with real API response - hardcoded dummy response indicates fake app",

    // Default
    default: "Fix per requirements"
  }

  return "Check AGENTS.md and the current lifecycle/owner first; intentional inactivity is not repair work. " + (guidance[issueType] || guidance.default)
}

// Initialize report
let report = `# Comprehensive TODO Analysis Report

**Version:** ${TODO_TRACKER_VERSION}
**Analysis Date:** ${dateOnly}
**Analysis Time:** ${timeOnly}
**Generated:** ${timestamp}
**Scope:** Combined deceptive language detection + precise TODO tracking
**Purpose:** Identify all code quality issues and actionable development tasks
**Approach:** Integrated deceptive patterns + precise TODO tracking + priority classification

## Executive Summary

This comprehensive analysis combines:
- **Deceptive Language Patterns** (comprehensive pattern detection)
- **Precise TODO Tracking** (targeted issues with priorities)
- **Priority Classification** (Critical → Low action items)
- **False Positive Filtering** (Business logic exclusions)
- **Actionable Insights** (Concrete development tasks)

---

`

// ENHANCED ANALYSIS DATA STRUCTURE (from profitpilot version)
const analysis = {
  tasks: [],
  debug: [],
  incomplete: [],
  total: 0,
  filesProcessed: 0,
  byPriority: { blocker: [], critical: [], major: [], minor: [] }
}

// LEARNING STATE FOR PATTERN IMPROVEMENT (from profitpilot version)
const learningState = {
  falsePositives: [],
  realIssues: [],
  patternsLearned: [],
  analysisHistory: []
}

// TODO tracking with enhanced categorization
const todos = {
  explicit: [], // TODO/FIXME/HACK comments
  deceptive: [], // Deceptive language patterns
  temporary: [], // Temporary code patterns
  incomplete: [], // Incomplete implementations
  commented_code: [], // Commented out code sections - TOP BLOCKER
  debugging: [], // Console.log, debugger, etc.
  critical: [],
  high: [],
  medium: [],
  low: [],
  byCategory: {
    temporal: [],
    incomplete: [],
    deceptive: [],
    technical_debt: [],
    explicit: [],
    temporary: [],
    commented_code: [], // Commented out code sections
    security: [] // Security vulnerabilities
  }
}

log("🔍 Scanning for explicit TODOs, deceptive patterns, and temporary code...")
if (isStrict) {
  log("⚡ Strict mode: Cache bypassed, fast-scan hint skipping disabled, strict exit code enabled")
}
if (includeDebug) {
  log("🐛 Debug mode: Including debug statements (console.log, debugger, etc.)")
}
if (includeConfigs) {
  log("📋 Config mode: Including config files (.yaml, .yml, .json, .toml, etc.)")
}
if (includeScripts) {
  log("📜 Scripts mode: Including scripts folder/files (normally excluded)")
}
if (includeTestFixtures) {
  log("🧪 Test fixtures mode: Including test fixtures (normally excluded)")
}

// === EXCLUSION FUNCTIONS ===
// Functions for determining what files and lines should be excluded from scanning
// File-level exclusions are checked first, then line-level exclusions

// Check if a line should be excluded from scanning (line-level exclusions)
// Returns true if line should be excluded, false otherwise
function shouldExclude(line, file) {
  // Exclude lines containing todo-tracker-disable comments (exclusion comments themselves)
  // This prevents exclusion comments from being flagged by patterns
  if (/todo-tracker-disable/i.test(line)) {
    return true
  }

  // NOTE: File-level exclusions are handled by shouldExcludeFile() BEFORE file is processed
  // This function is for LINE-level exclusions only (line content patterns, not file paths)
  // excludeFiles array contains file path patterns and is checked in shouldExcludeFile()
  // We don't check excludeFiles here to avoid duplicate exclusion logic

  // Business logic exclusions (loaded from config file) - LINE CONTENT patterns only
  // Use the businessExclusions array loaded from config at top of file
  for (const pattern of businessExclusions) {
    if (pattern.test(line)) return true
  }

  // Exclude pattern definitions in todo-tracker.cjs itself (not lazy coding, just pattern definitions)
  // Check for both old location (scripts/todo-tracker.cjs) and new location (scripts/todo-tracker/todo-tracker.cjs)
  const normalizedScannerFilePath = file.replace(/\\/g, '/')
  const normalizedSelfScriptPath = SCRIPT_PATH.replace(/\\/g, '/')
  const isTodoTrackerSelfFile =
    normalizedScannerFilePath === normalizedSelfScriptPath ||
    normalizedScannerFilePath.endsWith('/todo-tracker.cjs') ||
    normalizedScannerFilePath.endsWith('tools/todo-tracker/todo-tracker.cjs') ||
    normalizedScannerFilePath.endsWith('scripts/todo-tracker/todo-tracker.cjs')
  if (isTodoTrackerSelfFile) {
    // Exclude pattern array definitions (lines with regex patterns)
    if (/\{\s*regex:\s*\/.*type:\s*["']/i.test(line) ||
        /\/\s*\/.*\b(workaround|work around|for now|not implemented|placeholder|stub|mock|incomplete|temporary)\b/i.test(line) ||
        /\/\/.*\b(workaround|work around)\b.*\b(until|for now)\b/i.test(line) ||
        /\/\/.*\b(placeholder|stub|mock)\b.*\b(implementation|data|function)\b/i.test(line) ||
        /throw new Error\s*\(\s*["'].*not implemented/i.test(line) ||
        /\/\/.*\b(not implemented|not finished|incomplete)\b/i.test(line) ||
        /\/\/.*\b(stub|placeholder)\b.*\b(replace|implement)\b/i.test(line) ||
        // Exclude const declarations for pattern arrays
        /const\s+(deceptivePatterns|explicitTodoPatterns|temporaryCodePatterns|incompletePatterns|commentedCodePatterns)\s*=/i.test(line) ||
        // Exclude comments about patterns
        /\/\/.*(?:pattern|regex|detection|from SEDI|from.*docs|Enhanced.*from|Additional.*patterns)/i.test(line) ||
        // Exclude pattern object definitions
        /(?:regex|type|severity|category):\s*[\/"']/i.test(line) ||
        // Exclude array element definitions (regex patterns in arrays)
        /^\s*\/\/.*\b(temporarily disabled|temp disabled|disabled temporarily|quick fix|quick hack|temporary fix)\b/i.test(line) ||
        /^\s*\/\/.*\b(workaround|work around)\b.*\b(until|for now)\b/i.test(line) ||
        /^\s*\/\/.*\b(placeholder|stub|mock)\b.*\b(implementation|data|function)\b/i.test(line) ||
        /^\s*\/\/.*\b(not implemented|not finished|incomplete)\b/i.test(line) ||
        /^\s*\/\/.*\b(stub|placeholder)\b.*\b(replace|implement)\b/i.test(line) ||
        /^\s*throw new Error\s*\(\s*["'].*not implemented/i.test(line) ||
        /^\s*throw new Error\s*\(\s*["'].*temporarily unavailable/i.test(line) ||
        /^\s*return null\s*\/\/.*\b(implement|add|complete)\b/i.test(line) ||
        /^\s*return undefined\s*\/\/.*\b(implement|add|complete)\b/i.test(line) ||
        /^\s*temporary|temp |TEMP/gi.test(line) ||
        // Exclude regex pattern literals in arrays (e.g., /\/\/.*\b(workaround|work around)\b.*\b(until|for now)\b/i)
        /^\s*\/\/.*\b(workaround|work around|for now|not implemented|placeholder|stub|mock|incomplete|temporary)\b/i.test(line) ||
        // Exclude any line that's part of a pattern array definition
        /^\s*\/.*\b(workaround|work around|for now|not implemented|placeholder|stub|mock|incomplete|temporary)\b.*\/i?[,;]?\s*$/i.test(line) ||
        /^\s*\/.*\b(workaround|work around|for now|not implemented|placeholder|stub|mock|incomplete|temporary)\b.*\/i?[,;]?\s*\/\/.*$/i.test(line) ||
        // Exclude priority level definitions (e.g., "not implemented" in triggers array)
        /triggers:\s*\[.*not implemented/i.test(line) ||
        // Exclude keyword arrays in priority definitions
        /keywords:\s*\[.*not implemented/i.test(line) ||
        // Exclude pattern definitions in priorityCategories
        /priorityCategories|priorityLevels/i.test(line) && /not implemented|INCOMPLETE_ADMISSION|MASKED_TODO/i.test(line)) {
      return true
    }
  }

  // PROJECT-SPECIFIC EXCLUSIONS (loaded from config)
  // These exclusions are project-specific and should be in .todo-tracker.config.js
  // Global exclusions (pattern definitions, test frameworks, etc.) remain in code below
  if (config && config.exclude && config.exclude.projectSpecific) {
    for (const pattern of config.exclude.projectSpecific) {
      const regex = typeof pattern === 'string' ? new RegExp(pattern, 'i') : pattern
      if (regex.test(line)) {
        // Special handling for patterns that require additional context checks
        const patternStr = pattern.toString()

        // Workflow/template names: require additional context (name/description/id/etc.)
        if (patternStr.includes('FIX|BUG|DEPLOY|PREP|SESSION|CUSTOMIZE|META')) {
          if (/(name|description|id|type|category|workflow|template|command|skill)/i.test(line)) {
            return true
          }
          continue
        }

        // Simplified implementation comments: require function context
        if (patternStr.includes('simplified implementation')) {
          if (/(function|export|const|let|var|class)\s+\w*(?:validator|helper|util|util|format|parse|convert|transform)/i.test(line)) {
            return true
          }
          continue
        }

        // "Ready for deployment": require additional context
        if (patternStr.includes('Ready for deployment')) {
          if (/suggestions\.push|suggestion|user.*message|display.*message/i.test(line)) {
            return true
          }
          continue
        }

        // Documentation patterns: require additional context
        if (patternStr.includes('markdown|md|mdc|documentation')) {
          if (/ready|complete|production/i.test(line)) {
            return true
          }
          continue
        }

        // Conditional text: must NOT contain claim keywords
        if (patternStr.includes('if|when|when.*then|suggest')) {
          if (!/(?:claim|claimed|claims|claiming|reports|reported|reporting|states|stated|says|said|saying|asserts|asserted|asserting)/i.test(line)) {
            return true
          }
          continue
        }

        // Standard pattern match (no special context required)
        return true
      }
    }
  }

  // Exclude documentation comments that mention HACK/TODO/FIXME (not actual hacks)
  if (/\/\*\s*\*.*(?:Find|Search|Detect|Check|List).*(?:TODO|FIXME|HACK)/i.test(line) ||
      /\/\/\s*\*.*(?:Find|Search|Detect|Check|List).*(?:TODO|FIXME|HACK)/i.test(line) ||
      /\/\/\s*(?:Find|Search|Detect|Check|List).*(?:TODO|FIXME|HACK)/i.test(line) ||
      /\*\s*(?:Find|Search|Detect|Check|List).*(?:TODO|FIXME|HACK)/i.test(line)) {
    return true
  }

  // Exclude code that searches for HACK/TODO/FIXME patterns (not using hacks)
  if (/'TODO\|FIXME\|HACK|"TODO\|FIXME\|HACK|`TODO\|FIXME\|HACK/.test(line)) {
    return true
  }

  // Exclude string literals containing "deprecated" (not deprecated code, just IDs/messages)
  // Pattern: id: '...deprecated...' or message: '...deprecated...' or impact: '...deprecated...'
  if (/(id|message|impact|fix|description|text|label|name|title|category|severity|type|reason|guidance)\s*[:=]\s*['"`][^'"`]*[Dd]eprecated[^'"`]*['"`]/.test(line)) {
    return true
  }

  // Exclude object property values that are string literals with "deprecated"
  if (/:\s*['"`][^'"`]*[Dd]eprecated[^'"`]*['"`]\s*[,}]/.test(line)) {
    return true
  }

  // Exclude comments about deprecated code (documentation, not deprecated code itself)
  if (/\/\/\s*Check.*deprecated|\/\/\s*Find.*deprecated/i.test(line)) {
    return true
  }

  // Exclude "fix:" property names in object literals (not incomplete work, just property names)
  // Pattern: fix: '...' or fix: `...` in object literals
  if (/\bfix\s*:\s*['"`]/.test(line) &&
      !/\/\/.*fix\s*:/i.test(line) &&
      !/\*\s*fix\s*:/i.test(line)) {
    return true
  }

  // Exclude comments explaining deprecation logic (not deprecated code itself)
  // Pattern: Comments like "// Use deprecation list" or "// Check for deprecated" or "// Deprecation list:"
  if (/\/\/\s*(Use|Check|Find|List|Manage|Handle|Process).*deprecat/i.test(line) ||
      /\/\/\s*Deprecation\s+(list|check|logic|management|tracking)/i.test(line) ||
      /\*\s*(Check|Find|List|Manage|Handle|Process).*deprecat/i.test(line) ||
      /\*\s*Deprecation\s+(list|check|logic|management|tracking)/i.test(line)) {
    return true
  }

  // Exclude active code that checks for/manages deprecations (not deprecated code itself)
  // Pattern: Function names like checkDeprecatedItems, deprecatedItems variable, etc.
  if (/\b(check|find|list|manage|handle|process|get|getAll|getList|getItems|getDeprecated)\w*[Dd]eprecated\w*\s*[=(]/i.test(line) ||
      /\b\w*[Dd]eprecated\w*\s*=\s*(await\s+)?(check|find|list|manage|handle|process|get|getAll|getList|getItems|getDeprecated)/i.test(line) ||
      /\b\w*[Dd]eprecated\w*\s*\.(push|add|append|concat|filter|map|reduce|forEach)\s*\(/i.test(line) ||
      /issues\.push\s*\(\s*\.\.\.\s*\w*[Dd]eprecated\w*/i.test(line)) {
    return true
  }

  // Exclude JSDoc comments about deprecation checking (not deprecated code)
  // Pattern: "* Check for deprecated..." or "* Find deprecated..."
  if (/^\s*\*\s*(Check|Find|List|Manage|Handle|Process|Get|GetAll|GetList|GetItems|GetDeprecated).*deprecat/i.test(line)) {
    return true
  }

  // Exclude console statements that explain functionality (not lazy code)
  // Pattern: console.log/warn/error with strings that explain what code does
  if (/console\.(warn|error|log)\s*\([^)]*(?:in production|deprecated|hack|TODO|FIXME|appears|explains|shows|displays|indicates|means|represents|describes|tells|informs)/i.test(line)) {
    return true
  }

  // Exclude console statements that are informational messages
  // Pattern: console.log with explanatory text (not lazy coding indicators)
  if (/console\.(log|warn|error)\s*\([^)]*(?:This appears|This shows|This indicates|This means|This represents|Note:|Warning:|Info:)/i.test(line)) {
    return true
  }

  // Exclude regex.exec() - it's not insecure input, it's regex matching
  // Pattern: pattern.exec() or regex.exec() or RegExp.exec()
  if (/\.exec\s*\(/.test(line) &&
      (/\w+Pattern\.exec|regex\w*\.exec|RegExp.*\.exec|pattern.*\.exec/i.test(line) ||
       /skillLoadPattern|workflowPattern|filePattern|matchPattern/i.test(line))) {
    return true
  }

  // Exclude comments that explain what code does (not lazy coding)
  // Pattern: Comments like "// Replace X" or "// Remove Y" - these explain actions, not lazy code
  // But only if they don't contain lazy coding keywords
  if (/\/\/\s*(Replace|Remove|Add|Update|Set|Get|Check|Validate|Handle|Process|Create|Delete|Find|Search|Detect|Parse|Format|Convert|Transform|Generate|Build|Compile|Execute|Run|Call|Invoke|Return|Throw|Catch|Log|Print|Display|Show|Output|Input|Read|Write|Save|Load|Import|Export|Include|Exclude|Skip|Ignore|Filter|Sort|Map|Reduce|Iterate|Loop|Traverse|Navigate|Access|Modify|Change|Edit|Fix|Repair|Restore|Backup|Copy|Move|Rename|Delete|Clear|Reset|Initialize|Setup|Configure|Install|Uninstall|Enable|Disable|Activate|Deactivate|Start|Stop|Pause|Resume|Continue|Break|Exit|Quit|Abort|Cancel|Confirm|Prompt|Ask|Request|Response|Send|Receive|Connect|Disconnect|Open|Close|Lock|Unlock|Encrypt|Decrypt|Encode|Decode|Hash|Verify|Sign|Validate|Check|Test|Debug|Trace|Monitor|Watch|Listen|Observe|Notify|Alert|Warn|Error|Info|Success|Fail|Pass|Skip|Retry|Timeout|Wait|Sleep|Delay|Schedule|Queue|Stack|Heap|Cache|Store|Retrieve|Fetch|Pull|Push|Pop|Peek|Insert|Append|Prepend|Remove|Delete|Clear|Empty|Fill|Drain|Flush|Sync|Async|Await|Promise|Resolve|Reject|Then|Catch|Finally|Try|Catch|Finally|Throw|Raise|Handle|Process|Manage|Control|Govern|Regulate|Limit|Restrict|Allow|Permit|Deny|Block|Unblock|Grant|Revoke|Approve|Reject|Accept|Decline|Confirm|Cancel|Commit|Rollback|Abort|Finish|Complete|Done|Ready|Pending|Waiting|Processing|Running|Stopped|Paused|Resumed|Started|Initialized|Configured|Setup|Installed|Enabled|Disabled|Activated|Deactivated|Opened|Closed|Locked|Unlocked|Connected|Disconnected|Sent|Received|Loaded|Saved|Created|Updated|Deleted|Modified|Changed|Edited|Fixed|Repaired|Restored|Backed|Copied|Moved|Renamed|Cleared|Reset)\s+(custom|header|footer|template|pattern|regex|expression|rule|validation|check|verify|test|debug|trace|monitor|watch|listen|observe|notify|alert|warn|error|info|success|fail|pass|skip|retry|timeout|wait|sleep|delay|schedule|queue|stack|heap|cache|store|retrieve|fetch|pull|push|pop|peek|insert|append|prepend|remove|delete|clear|empty|fill|drain|flush|sync|async|await|promise|resolve|reject|then|catch|finally|try|catch|finally|throw|raise|handle|process|manage|control|govern|regulate|limit|restrict|allow|permit|deny|block|unblock|grant|revoke|approve|reject|accept|decline|confirm|cancel|commit|rollback|abort|finish|complete|done|ready|pending|waiting|processing|running|stopped|paused|resumed|started|initialized|configured|setup|installed|enabled|disabled|activated|deactivated|opened|closed|locked|unlocked|connected|disconnected|sent|received|loaded|saved|created|updated|deleted|modified|changed|edited|fixed|repaired|restored|backed|copied|moved|renamed|cleared|reset|skipped|ignored|filtered|sorted|mapped|reduced|iterated|looped|traversed|navigated|accessed)\s+placeholder/i.test(line) &&
      !/\/\/\s*(Replace|Remove|Add|Update|Set|Get|Check|Validate|Handle|Process|Create|Delete|Find|Search|Detect|Parse|Format|Convert|Transform|Generate|Build|Compile|Execute|Run|Call|Invoke|Return|Throw|Catch|Log|Print|Display|Show|Output|Input|Read|Write|Save|Load|Import|Export|Include|Exclude|Skip|Ignore|Filter|Sort|Map|Reduce|Iterate|Loop|Traverse|Navigate|Access|Modify|Change|Edit|Fix|Repair|Restore|Backup|Copy|Move|Rename|Delete|Clear|Reset|Initialize|Setup|Configure|Install|Uninstall|Enable|Disable|Activate|Deactivate|Start|Stop|Pause|Resume|Continue|Break|Exit|Quit|Abort|Cancel|Confirm|Prompt|Ask|Request|Response|Send|Receive|Connect|Disconnect|Open|Close|Lock|Unlock|Encrypt|Decrypt|Encode|Decode|Hash|Verify|Sign|Validate|Check|Test|Debug|Trace|Monitor|Watch|Listen|Observe|Notify|Alert|Warn|Error|Info|Success|Fail|Pass|Skip|Retry|Timeout|Wait|Sleep|Delay|Schedule|Queue|Stack|Heap|Cache|Store|Retrieve|Fetch|Pull|Push|Pop|Peek|Insert|Append|Prepend|Remove|Delete|Clear|Empty|Fill|Drain|Flush|Sync|Async|Await|Promise|Resolve|Reject|Then|Catch|Finally|Try|Catch|Finally|Throw|Raise|Handle|Process|Manage|Control|Govern|Regulate|Limit|Restrict|Allow|Permit|Deny|Block|Unblock|Grant|Revoke|Approve|Reject|Accept|Decline|Confirm|Cancel|Commit|Rollback|Abort|Finish|Complete|Done|Ready|Pending|Waiting|Processing|Running|Stopped|Paused|Resumed|Started|Initialized|Configured|Setup|Installed|Enabled|Disabled|Activated|Deactivated|Opened|Closed|Locked|Unlocked|Connected|Disconnected|Sent|Received|Loaded|Saved|Created|Updated|Deleted|Modified|Changed|Edited|Fixed|Repaired|Restored|Backed|Copied|Moved|Renamed|Cleared|Reset)\s+(placeholder|stub|mock|temporary|temp|for now|TODO|FIXME|HACK|XXX|TBD|NYI|WIP|incomplete|not implemented|not finished|unfinished|broken|fixme|hack|workaround|quick fix|quick hack|temporary fix|temporary solution|simplified|minimal|partial|incomplete|unimplemented|missing|needed|required|should|must|will|would|can|could|may|might|maybe|perhaps|probably|likely|unlikely|possibly|potentially)/i.test(line)) {
    return true
  }

  // Exclude comments that explain code behavior (not lazy coding indicators)
  // Pattern: Comments explaining defaults, heuristics, or reasonable assumptions
  if (/\/\/\s*(Default|Fallback|Heuristic|Detection method|Detection logic):\s*(assume|assumed|assuming|assumption)/i.test(line)) {
    return true
  }

  // Exclude reasonable heuristic comments (not unsafe assumptions)
  // Pattern: Comments like "Assume TS if has package.json" - these are documented heuristics
  if (/\/\/\s*(Assume|Assumed|Assuming)\s+\w+\s+if\s+has/i.test(line) ||
      /\/\/\s*(Assume|Assumed|Assuming)\s+it'?s\s+in/i.test(line) ||
      /\/\/\s*(Assume|Assumed|Assuming)\s+\w+\s+if\s+\w+/i.test(line)) {
    return true
  }

  // Exclude comments explaining fallback behavior (not unsafe assumptions)
  // Pattern: "// Detected customization, assume manual" - this is a fallback after detection
  if (/\/\/\s*(Detected|Detection|Detect|Fallback|Default):\s*(assume|assumed|assuming)/i.test(line)) {
    return true
  }

  // Exclude comments about parsing limitations (not unsafe assumptions)
  // Pattern: "// Can't easily parse X, assume Y" - documented limitation with fallback
  if (/\/\/\s*Can'?t\s+(easily|easily|readily|simply)\s+(parse|read|process|handle)/i.test(line) &&
      /assume/i.test(line)) {
    return true
  }

  // Exclude comments about placeholders when code actually handles them
  // Pattern: "// Replace/Remove custom header placeholder" - code is handling the placeholder
  if (/\/\/\s*(Replace|Remove|Add|Update|Set|Get|Check|Validate|Handle|Process|Create|Delete|Find|Search|Detect|Parse|Format|Convert|Transform|Generate|Build|Compile|Execute|Run|Call|Invoke|Return|Throw|Catch|Log|Print|Display|Show|Output|Input|Read|Write|Save|Load|Import|Export|Include|Exclude|Skip|Ignore|Filter|Sort|Map|Reduce|Iterate|Loop|Traverse|Navigate|Access|Modify|Change|Edit|Fix|Repair|Restore|Backup|Copy|Move|Rename|Delete|Clear|Reset|Initialize|Setup|Configure|Install|Uninstall|Enable|Disable|Activate|Deactivate|Start|Stop|Pause|Resume|Continue|Break|Exit|Quit|Abort|Cancel|Confirm|Prompt|Ask|Request|Response|Send|Receive|Connect|Disconnect|Open|Close|Lock|Unlock|Encrypt|Decrypt|Encode|Decode|Hash|Verify|Sign|Validate|Check|Test|Debug|Trace|Monitor|Watch|Listen|Observe|Notify|Alert|Warn|Error|Info|Success|Fail|Pass|Skip|Retry|Timeout|Wait|Sleep|Delay|Schedule|Queue|Stack|Heap|Cache|Store|Retrieve|Fetch|Pull|Push|Pop|Peek|Insert|Append|Prepend|Remove|Delete|Clear|Empty|Fill|Drain|Flush|Sync|Async|Await|Promise|Resolve|Reject|Then|Catch|Finally|Try|Catch|Finally|Throw|Raise|Handle|Process|Manage|Control|Govern|Regulate|Limit|Restrict|Allow|Permit|Deny|Block|Unblock|Grant|Revoke|Approve|Reject|Accept|Decline|Confirm|Cancel|Commit|Rollback|Abort|Finish|Complete|Done|Ready|Pending|Waiting|Processing|Running|Stopped|Paused|Resumed|Started|Initialized|Configured|Setup|Installed|Enabled|Disabled|Activated|Deactivated|Opened|Closed|Locked|Unlocked|Connected|Disconnected|Sent|Received|Loaded|Saved|Created|Updated|Deleted|Modified|Changed|Edited|Fixed|Repaired|Restored|Backed|Copied|Moved|Renamed|Cleared|Reset)\s+(custom|header|footer|template)\s+placeholder/i.test(line)) {
    return true
  }

  // Exclude variable names containing "placeholder" (not lazy coding, just naming)
  // Pattern: const placeholderRegex, placeholderPattern, etc.
  if (/\b\w*placeholder\w*\s*[=:]/i.test(line) && !/\/\/.*placeholder.*(?:TODO|FIXME|HACK|XXX|TBD|NYI|WIP|incomplete|not implemented|not finished|unfinished|broken|fixme|hack|workaround|quick fix|quick hack|temporary fix|temporary solution|simplified|minimal|partial|incomplete|unimplemented|missing|needed|required|should|must|will|would|can|could|may|might|maybe|perhaps|probably|likely|unlikely|possibly|potentially)/i.test(line)) {
    return true
  }

  // Exclude code that handles/replaces placeholders (not lazy coding, actual implementation)
  // Pattern: .replace(placeholderRegex, ...) or .test(placeholderRegex) - code is handling placeholders
  if (/\.(replace|test|match|exec|search|split)\s*\(\s*\w*placeholder\w*/i.test(line)) {
    return true
  }

  // Exclude comments about placeholder handling (code is implementing it, not lazy)
  // Pattern: "// Replace or remove custom header placeholder" - code handles it
  if (/\/\/\s*(Replace|Remove)\s+or\s+(remove|replace)\s+(custom|header|footer|template)\s+placeholder/i.test(line)) {
    return true
  }

  // Exclude comments about placeholder handling with "if present" (code handles it conditionally)
  // Pattern: "// Remove custom header placeholder if present" - code handles it
  if (/\/\/\s*(Replace|Remove|Add|Update|Set|Get|Check|Validate|Handle|Process)\s+(custom|header|footer|template)\s+placeholder\s+if\s+present/i.test(line)) {
    return true
  }

  // Note: Project-specific exclusions (workflow names, simplified comments, etc.) are now loaded from config
  // See config.exclude.projectSpecific in .todo-tracker.config.js

  // Exclude descriptive comments that look like method calls but aren't
  // Pattern: "// Word (description)" - these are descriptive, not code
  // But exclude if it's actually a method call pattern
  if (/^\s*\/\/\s*[A-Z][a-z]+\s*\([^)]*\)\s*$/.test(line) &&
      !/^\s*\/\/\s*\w+\.\w+\s*\(/.test(line) &&
      !/^\s*\/\/\s*(await\s+)?\w+\s*\(/.test(line)) {
    return true
  }

  // Context-aware exclusions for test files
  const isTestFile = /\.(test|spec)\.(ts|tsx|js|jsx|py|java|go|rs|rb|php)$/.test(file) ||
                     file.includes('/__tests__/') ||
                     file.includes('/__test__/') ||
                     file.includes('/e2e/') ||
                     file.includes('.test.') ||
                     file.includes('.spec.')

  // Exclude INCOMPLETE_ADMISSION patterns only in test files (these are legitimate test expectations)
  if (isTestFile && /incomplete|not.*implemented|not.*yet.*implemented|AI analysis not yet implemented|AI assessment not yet implemented|ML training not yet implemented/i.test(line)) {
    return true
  }

  // Exclude legitimate test framework commands from AI_ASYNC_PLACEHOLDER detection
  if (isTestFile) {
    // Playwright/TestCafe patterns
    if (/await\s+page\.(fill|click|waitFor|type|select|check|uncheck|hover|press|goto|reload|goBack|goForward|evaluate|querySelector|locator|getByRole|getByText|getByLabel|getByPlaceholder|getByTestId|getByAltText|getByTitle|screenshot|pdf|video|request|route|unroute|waitForTimeout|waitForLoadState|waitForSelector|waitForResponse|waitForRequest|waitForEvent|waitForFunction|waitForURL|waitForNavigation|waitForDownload|waitForFileChooser|waitForConsoleMessage|waitForDialog|waitForPopup|waitForWebSocket|waitForAPIResponse|context|browser|coverage|accessibility|tracing|addInitScript|addCookies|clearCookies|clearPermissions|grantPermissions|setExtraHTTPHeaders|setGeolocation|setOffline|setViewportSize|emulate|emulateMedia|addLocatorHandler|removeLocatorHandler|pause)\s*\(/i.test(line)) {
      return true
    }
    // Jest/Vitest patterns
    if (/await\s+(expect|test|it|describe|beforeEach|afterEach|beforeAll|afterAll|vi\.|vitest\.)/i.test(line)) {
      return true
    }
    // Cypress patterns
    if (/await\s+cy\.(get|click|type|select|check|uncheck|visit|request|route|wait|should|then|each|wrap|contains|find|within|parent|children|siblings|first|last|eq|filter|not|and|or|invoke|its|as|intercept|pause|debug|log|task|exec|readFile|writeFile|fixture|session|origin|viewport|go|reload|back|forward|clearCookies|clearLocalStorage|clearSessionStorage|window|document|title|url|location|hash|scrollTo|scrollIntoView|scroll|trigger|focus|blur|selectFile|drag|drop|hover|rightclick|dblclick)\s*\(/i.test(line)) {
      return true
    }
    // Selenium/WebDriver patterns
    if (/await\s+(driver|browser)\.(get|findElement|findElements|click|sendKeys|clear|submit|isDisplayed|isEnabled|isSelected|getText|getAttribute|getCssValue|getLocation|getSize|getTagName|getRect|takeScreenshot|quit|close|switchTo|navigate|manage|executeScript|executeAsyncScript|wait|actions|touchActions)\s*\(/i.test(line)) {
      return true
    }
  }

  // NOTE: We do NOT hard-exclude docstrings or documentation comments
  // Docstrings/comments can contain valuable indicators of incomplete implementations
  // Instead, we use context-aware confidence scoring to reduce false positives
  // Context analysis will distinguish between:
  // - Legitimate API documentation (high confidence it's complete)
  // - Deceptive documentation claiming completeness when code is incomplete (flag it!)
  // - Documentation explaining workarounds/temporary solutions (flag it!)

  // Check business logic exclusions - but NOT if line contains TODO/error terms
  const hasTodoOrError = /(TODO|FIXME|HACK|error|Error|fail|Fail|exception|Exception|throw|return null|return undefined|not implemented|incomplete)/i.test(line)

  if (!hasTodoOrError) {
    for (const pattern of businessExclusions) {
      if (pattern.test(line)) return true
    }
  }

  return false
}

function splitPatternTypes(patternType) {
  if (!patternType) return []
  const normalized = String(patternType).trim()
  if (!normalized) return []
  return normalized
    .split('|')
    .map(token => token.trim().toUpperCase())
    .filter(Boolean)
}

function matchesPatternType(configuredType, currentType) {
  if (!configuredType || !currentType) return false

  const configured = String(configuredType).trim()
  const current = String(currentType).trim()

  if (!configured || !current) return false
  if (configured === current) return true
  if (configured.toUpperCase() === current.toUpperCase()) return true

  if (configured.includes('|')) {
    return splitPatternTypes(configured).includes(current.toUpperCase())
  }

  return false
}

// === CONTEXT-AWARE ANALYSIS FUNCTIONS ===
// Based on research: CodeT5, CodeBERT, InferCode - context window analysis improves accuracy
//
// Research Attributions:
// - CodeT5: Wang et al. (2021) - Salesforce Research - arXiv:2109.00859
//   Context window analysis techniques for code understanding
// - CodeBERT: Feng et al. (2020) - Microsoft Research - arXiv:2002.08155
//   Semantic understanding approach for confidence scoring
// - InferCode: Bui et al. (2020) - Monash University - arXiv:2012.07023
//   Structural understanding techniques using AST subtrees
// - Code Comment Analysis: MDPI Mathematics 12(7):1073 (2024)
//   Comment analysis techniques for functional similarity

/**
 * Analyze context window around a line for better pattern detection
 * @param {string[]} lines - All lines in the file
 * @param {number} index - Current line index
 * @param {number} windowSize - Number of lines before/after to analyze (default: 3)
 * @returns {Object} Context analysis results
 */
function analyzeContextWindow(lines, index, windowSize = 3) {
  const start = Math.max(0, index - windowSize)
  const end = Math.min(lines.length, index + windowSize + 1)
  const context = lines.slice(start, end)
  const currentIndex = index - start

  const before = context.slice(0, currentIndex)
  const current = context[currentIndex] || ''
  const after = context.slice(currentIndex + 1)

  // Check if there's active code after the current line
  const hasActiveCodeAfter = after.some(line => {
    const trimmed = line.trim()
    // Active code: not a comment, not empty, not just whitespace
    return trimmed && !trimmed.match(/^\s*(\/\/|\/\*|\*)/) && trimmed.length > 0
  })

  // Check if we're in a comment block
  const isInCommentBlock = context.some(line => {
    return /\/\*/.test(line) || /\*\//.test(line) || /^\s*\*/.test(line.trim())
  })

  // Check if context has code structure (functions, classes, etc.)
  const hasCodeStructure = context.some(line => {
    return /(function|class|const|let|var|if|for|while|return|throw|export|import|def|async|await)/.test(line)
  })

  // Check if current line is a descriptive comment (followed by active code)
  const isDescriptiveComment = /^\s*\/\//.test(current.trim()) && hasActiveCodeAfter

  // Check for code-like syntax in comment (potential commented-out code)
  const hasCodeLikeSyntax = /\/\/\s*(export|function|class|const|let|var|if|for|while|return|throw|def|async|await|import)/.test(current)

  return {
    before,
    current,
    after,
    hasActiveCodeAfter,
    isInCommentBlock,
    hasCodeStructure,
    isDescriptiveComment,
    hasCodeLikeSyntax,
    contextLines: context
  }
}

/**
 * Calculate confidence score based on multiple indicators
 * Higher score = more likely to be a real issue
 * @param {string} line - Current line
 * @param {Object} context - Context analysis from analyzeContextWindow
 * @param {string} patternType - Type of pattern being checked
 * @returns {number} Confidence score (0-10)
 */
function calculateConfidenceScore(line, context, patternType) {
  let score = 0
  const lowerLine = line.toLowerCase()

  // Base score for pattern type
  const baseScores = {
    'EXPLICIT_TODO': 10, // Explicit markers are always high confidence
    'EXPLICIT_MARKERS': 8, // Explicit markers (STUB, XXX, BUG, incomplete) - high confidence
    'FOR_NOW': 8,
    'TEMPORAL_LANGUAGE': 7, // Temporal language (for now, temporary, etc.) - high confidence
    'TEMPORARY_CODE': 7, // Temporary code patterns - high confidence
    'MOCK_DATA': 6, // Mock data patterns - medium-high confidence
    'IN_PRODUCTION': 8,
    'COMMENTED_OUT_CODE': 5, // Lower base, needs context
    'INCOMPLETE_MARKER': 4,
    'BASIC_VERSION': 3,
    'PLACEHOLDER': 3,
    // New patterns added - need proper base scores
    'CONDITIONAL_FUTURE_IMPLEMENTATION': 7, // High confidence - explicit conditional
    'CONDITIONAL_REQUIREMENT': 6, // High confidence - explicit requirement
    'FULL_IMPLEMENTATION_REQUIREMENT': 8, // Very high - explicit requirement statement
    'PLACEHOLDER_WITH_REQUIREMENT': 9, // Very high - explicit placeholder with requirement
    'PARTIAL_IMPLEMENTATION': 7, // High confidence - explicit partial
    'NOT_YET_IMPLEMENTED_WITH_REASON': 8, // Very high - explicit not yet with reason
    'EXPLICIT_IMPLEMENTATION_PENDING': 10, // Maximum - explicit flag
    'EXPLICIT_PLACEHOLDER_STATUS': 9, // Very high - explicit status flag
    'FUTURE_DYNAMIC_LOADING': 6, // High confidence - explicit future loading
    'NOT_YET_EXPLICIT': 7, // High confidence - explicit not yet
    'FALSE_SUCCESS': 8,
    'FAKE_RUNTIME_SUCCESS': 10,
    'LOCAL_RUNTIME_OVERRIDE': 8,
    'RUNTIME_FALLBACK_DEFAULT': 10,
    'RUNTIME_GUARDRAIL_BYPASS': 10
  }

  score = baseScores[patternType] || 2

  // Boost confidence for multiple indicators
  const indicators = {
    'simple': /simple|basic|minimal/i,
    'placeholder': /placeholder|stub|mock|dummy|temporary/i,
    'todo': /todo|fixme|hack|xxx|tbd|nyi|wip/i,
    'incomplete': /not implemented|incomplete|missing|unfinished/i,
    'temporary': /for now|temporary|temp|workaround/i
  }

  let indicatorCount = 0
  for (const [name, regex] of Object.entries(indicators)) {
    if (regex.test(line)) {
      indicatorCount++
      score += 1
    }
  }

  // Context-based adjustments for different pattern types
  if (patternType === 'COMMENTED_OUT_CODE') {
    // High confidence if comment has code-like syntax AND no active code follows
    if (context.hasCodeLikeSyntax && !context.hasActiveCodeAfter) {
      score += 3
    }
    // Low confidence if it's a descriptive comment (followed by active code)
    if (context.isDescriptiveComment) {
      score = 0 // Descriptive comments are not commented-out code
    }
  }

  // Context-aware adjustments for RETURN_BASIC and docstring patterns
  // Docstrings/comments can indicate incomplete implementations - use context to determine
  if (patternType === 'RETURN_BASIC' || patternType === 'IMPORTANT_NOTES') {
    // Check if it's in a docstring (Python """ or ''' or JavaScript /** */)
    const isDocstring = /^(\s*)("""|''')/.test(line) || /("""|''')\s*$/.test(line) || /\/\*\*/.test(line)

    if (isDocstring) {
      // If docstring says "Returns basic" but code is complete, reduce confidence
      // If docstring says "Returns basic" and code is incomplete, increase confidence
      // Check context for incomplete indicators
      const contextText = context.contextLines.join(' ').toLowerCase()
      const hasIncompleteIndicators = /(?:not implemented|incomplete|stub|placeholder|temporary|for now|workaround|simplified|basic.*version|minimal)/i.test(contextText)

      if (hasIncompleteIndicators) {
        score += 2 // Docstring describing incomplete implementation - flag it!
      } else if (context.hasActiveCodeAfter && context.hasCodeStructure) {
        score -= 2 // Docstring describing complete implementation - likely false positive
      }
    }

    // Check if comment explains workaround/temporary solution (valuable to flag!)
    if (/workaround|temporary|for now|simplified|basic.*implementation|minimal/i.test(line)) {
      score += 3 // Comments explaining workarounds are valuable indicators
    }
  }

  // Boost confidence for documentation comments that indicate incomplete work
  // Pattern: "// Traditional approach (what you're avoiding):" followed by incomplete code
  if (/^\s*\/\/\s*(Traditional|Alternative|Example|Approach|Method|Pattern|Style|Way|Solution)\s+(approach|method|pattern|style|way|solution|example|alternative)\s*[:(]/i.test(line)) {
    // Check if this is explaining a workaround or incomplete approach
    if (/(?:avoid|avoiding|not.*use|don.*use|instead|prefer|recommend)/i.test(line)) {
      // This is documentation explaining what NOT to do - check if actual code is incomplete
      if (!context.hasActiveCodeAfter || /(?:TODO|FIXME|not implemented|incomplete|stub|placeholder)/i.test(context.contextLines.join(' '))) {
        score += 1 // Documentation explaining incomplete approach - flag it
      }
    }
  }

  // Boost if multiple indicators found
  if (indicatorCount >= 2) {
    score += 2
  }

  // Boost if explicit TODO/FIXME present
  if (/(TODO|FIXME|HACK|XXX)/i.test(line)) {
    score += 2
  }

  // Reduce confidence for standalone docstrings that are just descriptive (no incomplete indicators)
  // But keep them if they contain workaround/temporary language
  if (/^(\s*)("""|''')/.test(line) || /("""|''')\s*$/.test(line)) {
    const hasWorkaroundLanguage = /(?:workaround|temporary|for now|simplified|basic.*implementation|minimal|placeholder|stub|not.*implemented|incomplete)/i.test(line)
    if (!hasWorkaroundLanguage && context.hasActiveCodeAfter && !/(?:TODO|FIXME|HACK|XXX)/i.test(line)) {
      score = Math.max(0, score - 1) // Slight reduction for purely descriptive docstrings
    }
  }

  return Math.min(10, Math.max(0, score)) // Cap at 10, minimum 0
}

// Helper function to check if commented line is documentation/example vs actual code
// Check if a line is a documentation comment (docstring, JSDoc, etc.)
// Returns true if line appears to be documentation, false otherwise
function isDocumentationComment(line) {
  const lowerLine = line.toLowerCase()

  // Exclude descriptive comments (not commented out code)
  // Pattern: // filename or // description (context)
  // These are documentation comments describing what the code does, not commented code

  // File references: "// pyproject.toml (Poetry, Black, etc.)"
  if (/^\/\/\s*[a-z0-9_-]+\.(toml|txt|py|js|ts|json|yaml|yml|md|makefile|cmake|gradle|pom|xml)\s*\(/i.test(line.trim())) {
    return true
  }
  if (/^\/\/\s*[a-z0-9_-]+\.(toml|txt|py|js|ts|json|yaml|yml|md|makefile|cmake|gradle|pom|xml)\s*$/i.test(line.trim())) {
    return true
  }

  // Descriptive comments with proper nouns: "// PowerShell (default on Windows 10+)"
  // Pattern: "// ProperNoun (description)" - descriptive, not code
  // These are documentation comments, not commented out code
  // Match: "// ProperNoun (description)" where ProperNoun starts with capital letter
  // Handle proper nouns with multiple capitals like "PowerShell", "Windows", etc.
  const trimmed = line.trim()
  const properNounPattern = /^\/\/\s*([A-Z][A-Za-z]+)\s*\([^)]*\)\s*$/
  if (properNounPattern.test(trimmed)) {
    const match = trimmed.match(properNounPattern)
    const properNoun = match ? match[1] : ''
    // Common proper nouns used in descriptive comments (not code)
    const descriptiveNouns = ['PowerShell', 'Windows', 'Linux', 'MacOS', 'Git', 'Bash', 'CMD', 'WSL', 'Poetry', 'Black', 'pip', 'npm', 'yarn', 'pnpm']
    if (descriptiveNouns.includes(properNoun)) {
      return true
    }
    // Also exclude if it's clearly descriptive (starts with capital, no dot notation, no lowercase method name)
    if (/^[A-Z]/.test(properNoun) &&
        !/^\s*\/\/\s*\w+\.\w+\s*\(/.test(line) &&
        !/^\s*\/\/\s*(await\s+)?[a-z]\w*\s*\(/.test(line)) {
      return true
    }
  }

  // File type references: "// Makefile (common in Python projects)"
  if (/^\/\/\s*[A-Z][a-z]+file\s*\(/i.test(line.trim())) {
    return true
  }

  // Exclude documentation and examples
  if (/import.*from.*\/\/|usage:|example:|```|note:|future:|todo:|fixme:|hack:|avoid.*dependency|circular.*dependency|duplicate.*export/i.test(lowerLine)) {
    return true
  }

  // Exclude explanatory comments about file contents
  if (/type.*definition.*for|declarations.*for|type.*for.*exchanges|interface.*types|type.*aliases.*for.*compatibility/i.test(lowerLine)) {
    return true
  }

  // Exclude comments that are clearly headers or explanations
  if (/^\/\/\s*(={3,}|-+|type|export|class|function|interface|const|let|var)\s*$/i.test(line)) {
    return true
  }

  // Exclude section headers with uppercase text
  if (/^\/\/\s+[A-Z\s\(\)]+$/i.test(line)) {
    return true
  }

  // Exclude comments that explain why something is commented out
  if (/commented.*out.*to|avoid.*duplicate|created.*in.*main|not.*exist.*in|does.*not.*exist|moved.*to/i.test(lowerLine)) {
    return true
  }

  // Exclude comments that are just describing what the following code does
  if (/return.*in.*format|return.*as|return.*the|use.*for|add.*other|calculate.*based|required.*for|for.*future.*use|special.*case|replaces:/i.test(lowerLine)) {
    return true
  }

  // Exclude parenthetical explanations
  if (/^\s*\/\/\s*\([^)]*\)$/i.test(line)) {
    return true
  }

  // Exclude comments that contain programming keywords but are just explanations
  if (/^\/\/\s*(return|if|for|while|try|catch|throw|await|const|let|var|function|class)\s/i.test(line) &&
      !/\w+\s*\(|=\s*\{|=\s*\[|=\s*['"]|=\s*\d+|\.\w+\s*\(/.test(line)) {
    return true
  }

  return false
}

// ENHANCED PRIORITY DETERMINATION FUNCTION (from profitpilot version)
// Determine priority level (blocker/critical/major/minor) based on text content
// Returns priority string: 'blocker', 'critical', 'major', or 'minor'
function determinePriority(text) {
  const lowerText = text.toLowerCase()

  // Check blocker triggers first (highest priority)
  if (priorityLevels.blocker.triggers.some(trigger => lowerText.includes(trigger))) {
    return 'blocker'
  }

  // Check critical triggers
  if (priorityLevels.critical.triggers.some(trigger => lowerText.includes(trigger))) {
    return 'critical'
  }

  // Check major triggers
  if (priorityLevels.major.triggers.some(trigger => lowerText.includes(trigger))) {
    return 'major'
  }

  return 'minor'
}

// LEGACY Helper function to categorize TODO by priority (for backward compatibility)
// Returns numeric priority: 1 (blocker), 2 (critical), 3 (major), 4 (minor)
// @param {string} text - Text content to analyze
// @param {string} type - Issue type
// @param {string} severity - Issue severity
function categorizeTodo(text, type, severity) {
  const lowerText = text.toLowerCase()

  // Check config-based priority overrides first
  if (config && config.priorityOverrides && config.priorityOverrides[type]) {
    const override = config.priorityOverrides[type]
    if (typeof override === 'number') return override
    if (typeof override === 'string') {
      const priorityMap = { blocker: 1, critical: 2, major: 3, minor: 4 }
      return priorityMap[override.toLowerCase()] || 2
    }
  }

  // Check severity-based priority
  if (severity === "CRITICAL") return 1
  if (severity === "HIGH") return 2
  if (severity === "MEDIUM") return 3
  if (severity === "LOW") return 4

  // Check blocker keywords (highest priority)
  for (const keyword of priorityLevels.blocker.triggers) {
    if (lowerText.includes(keyword)) {
      return 1 // Blocker
    }
  }

  // Check critical keywords
  for (const keyword of priorityCategories.critical.keywords) {
    if (lowerText.includes(keyword)) {
      return 1 // Critical
    }
  }

  // Check high priority keywords
  for (const keyword of priorityCategories.high.keywords) {
    if (lowerText.includes(keyword)) {
      return 2 // High
    }
  }

  // Check medium priority keywords
  for (const keyword of priorityCategories.medium.keywords) {
    if (lowerText.includes(keyword)) {
      return 3 // Medium
    }
  }

  // Default to low priority
  return 4 // Low
}

// === FILE AND PROJECT DETECTION FUNCTIONS ===
// Functions for detecting file types, test files, and project architecture

// Detect file language from extension (architecture-aware detection)
// Returns language name (e.g., 'typescript', 'python', 'go')
function detectFileLanguage(filePath) {
  const ext = path.extname(filePath).toLowerCase()
  const languageMap = {
    // TypeScript/JavaScript
    '.ts': 'typescript',
    '.tsx': 'typescript',
    '.js': 'javascript',
    '.jsx': 'javascript',
    '.mjs': 'javascript',
    '.cjs': 'javascript',
    // Python
    '.py': 'python',
    '.pyw': 'python',
    // Other languages
    '.go': 'go',
    '.rs': 'rust',
    '.java': 'java',
    '.php': 'php',
    '.rb': 'ruby',
    '.kt': 'kotlin',
    '.kts': 'kotlin',
    '.swift': 'swift',
    '.scala': 'scala',
    '.cpp': 'cpp',
    '.cc': 'cpp',
    '.cxx': 'cpp',
    '.c++': 'cpp',
    '.hpp': 'cpp',
    '.h': 'c',
    '.c': 'c',
    '.cs': 'csharp',
    '.dart': 'dart',
    '.r': 'r',
    '.R': 'r',
    '.sh': 'shell',
    '.bash': 'shell',
    '.zsh': 'shell',
    '.sql': 'sql',
    '.vue': 'vue',
    '.svelte': 'svelte',
  }
  return languageMap[ext] || 'unknown'
}

// Detect if a file is a test file (architecture-aware detection)
// Tests are NOT source code and should be excluded from source code scanning
// Check if a file is a test file based on naming patterns and directory structure
// Tests are NOT source code and should be excluded from source code scanning
function isTestFile(filePath, rootDir) {
  const normalizedPath = filePath.replace(/\\/g, '/')
  const relativePath = path.relative(rootDir, filePath).replace(/\\/g, '/')
  const fileName = path.basename(filePath)
  const dirName = path.dirname(relativePath)

  // Test file patterns (common across languages)
  const testFilePatterns = [
    // File name patterns
    /\.test\./i,           // *.test.ts, *.test.js, *.test.py
    /\.spec\./i,           // *.spec.ts, *.spec.js, *.spec.py
    /test\./i,             // test.ts, test.js, test.py
    /spec\./i,             // spec.ts, spec.js, spec.py
    /_test\./i,            // *_test.py, *_test.go
    /_spec\./i,            // *_spec.rb, *_spec.rs
    /\.tests?\./i,         // *.tests.ts
    /\.specs?\./i,        // *.specs.ts

    // Directory patterns
    /\/__tests__\//i,      // __tests__/ directory
    /\/__test__\//i,       // __test__/ directory
    /\/tests?\//i,        // tests/, test/ directory
    /\/specs?\//i,        // specs/, spec/ directory
    /\/test-utils?\//i,   // test-utils/, test-util/ directory
    /\/testing\//i,       // testing/ directory
    /\/e2e\//i,           // e2e/ directory (end-to-end tests)
    /\/integration\//i,   // integration/ directory
    /\/unit\//i,          // unit/ directory
    /\/fixtures?\//i,     // fixtures/, fixture/ directory
    /\/mocks?\//i,        // mocks/, mock/ directory
    /\/stubs?\//i,        // stubs/, stub/ directory
    /\/helpers?\//i,      // helpers/, helper/ directory (test helpers)

    // Path patterns
    /^tests?\//i,         // tests/ at root
    /^specs?\//i,         // specs/ at root
    /^test\//i,           // test/ at root
    /^spec\//i,           // spec/ at root
  ]

  // Check file name
  for (const pattern of testFilePatterns) {
    if (pattern.test(fileName) || pattern.test(relativePath)) {
      return true
    }
  }

  // Check directory structure
  const pathParts = relativePath.split('/')
  for (const part of pathParts) {
    if (/^(tests?|specs?|__tests__|__test__|test-utils?|testing|e2e|integration|unit|fixtures?|mocks?|stubs?|helpers?)$/i.test(part)) {
      return true
    }
  }

  return false
}

// Detect if a directory is a test directory (architecture-aware detection)
// Tests are NOT source code and should be excluded from source code scanning
// Returns true if directory matches test directory patterns
function isTestDirectory(dirPath, rootDir) {
  const normalizedPath = dirPath.replace(/\\/g, '/')
  const relativePath = path.relative(rootDir, dirPath).replace(/\\/g, '/')
  const dirName = path.basename(dirPath)

  // Standard test directory patterns (common across languages)
  const testDirPatterns = [
    // Standard test directory names
    /^(tests?|specs?|__tests__|__test__)$/i,
    /^(test-utils?|test-util|testing)$/i,
    /^(e2e|integration|unit)$/i,
    /^(fixtures?|fixture|mocks?|mock|stubs?|stub)$/i,
    /^(helpers?|helper)$/i,
  ]

  // Check directory name
  for (const pattern of testDirPatterns) {
    if (pattern.test(dirName)) {
      return true
    }
  }

  // Check path structure
  const pathParts = relativePath.split('/')
  for (const part of pathParts) {
    if (/^(tests?|specs?|__tests__|__test__|test-utils?|testing|e2e|integration|unit|fixtures?|mocks?|stubs?|helpers?)$/i.test(part)) {
      return true
    }
  }

  return false
}

// Detect project architecture type (monorepo, standard, etc.)
// Returns object with architecture information (type, hasApps, hasPackages, etc.)
function detectProjectArchitecture(rootDir) {
  const architecture = {
    type: 'standard',  // standard, monorepo, microservices
    hasApps: false,
    hasPackages: false,
    hasSrc: false,
    hasLib: false,
    sourceDirs: []
  }

  const items = fs.readdirSync(rootDir)

  for (const item of items) {
    const itemPath = path.join(rootDir, item)
    try {
      const stat = fs.statSync(itemPath)
      if (stat.isDirectory() && !item.startsWith('.')) {
        if (item === 'apps' || item === 'app') {
          architecture.hasApps = true
          architecture.sourceDirs.push(item)
        } else if (item === 'packages' || item === 'package') {
          architecture.hasPackages = true
          architecture.sourceDirs.push(item)
        } else if (item === 'src') {
          architecture.hasSrc = true
          architecture.sourceDirs.push(item)
        } else if (item === 'lib') {
          architecture.hasLib = true
          architecture.sourceDirs.push(item)
        }
      }
    } catch (e) {
      // Skip if can't read
      continue
    }
  }

  // Determine architecture type
  if (architecture.hasApps && architecture.hasPackages) {
    architecture.type = 'monorepo'
  } else if (architecture.hasApps || architecture.hasPackages) {
    architecture.type = 'monorepo'
  } else if (architecture.hasSrc || architecture.hasLib) {
    architecture.type = 'standard'
  }

  return architecture
}

// Read .gitignore file and parse patterns
// === GITIGNORE FUNCTIONS ===
// Functions for reading and parsing .gitignore patterns

// Read and parse .gitignore file, converting patterns to regex
// Returns array of regex patterns for matching excluded files
function readGitignore(rootDir) {
  const cacheKey = path.resolve(rootDir)
  if (gitignoreCache.has(cacheKey)) {
    return gitignoreCache.get(cacheKey)
  }

  const gitignorePath = path.join(rootDir, '.gitignore')
  if (!fs.existsSync(gitignorePath)) {
    gitignoreCache.set(cacheKey, [])
    return []
  }

  const content = fs.readFileSync(gitignorePath, 'utf8')
  const patterns = content
    .split('\n')
    .map(line => line.trim())
    .filter(line => line && !line.startsWith('#'))
    .map(pattern => {
      // Convert gitignore patterns to regex
      // Escape special regex characters first, then handle gitignore wildcards
      const escaped = pattern
        .replace(/[.+^${}()|[\]\\]/g, '\\$&') // Escape regex special chars
        .replace(/\*\*/g, 'GLOBSTAR') // Temporarily replace **
        .replace(/\*/g, '[^/]*') // Replace * with non-slash chars
        .replace(/GLOBSTAR/g, '.*') // Replace ** back with .*
        .replace(/\?/g, '[^/]') // Replace ? with single non-slash char

      if (pattern.startsWith('/')) {
        // Absolute path from root
        return new RegExp('^' + escaped.slice(1) + '$')
      } else if (pattern.endsWith('/')) {
        // Directory
        return new RegExp(escaped + '.*')
      } else {
        // File or pattern - match anywhere in path
        return new RegExp(escaped)
      }
    })

  gitignoreCache.set(cacheKey, patterns)
  return patterns
}

function hasIncludeOverride(relativePath, normalizedFilePath, includeDirs) {
  if (includeFolderRegexes.length > 0) {
    for (const regex of includeFolderRegexes) {
      if (regex.test(relativePath) || regex.test(normalizedFilePath)) {
        return true
      }
    }
  }

  if (includeDirs.length > 0) {
    for (const includeDir of includeDirs) {
      if (relativePath.startsWith(includeDir) || normalizedFilePath.includes(includeDir)) {
        return true
      }
    }
  }

  return false
}

function isDocumentationScanPath(relativePath, normalizedFilePath) {
  return (
    relativePath.startsWith('docs/') ||
    relativePath.includes('/docs/') ||
    relativePath.startsWith('documentation/') ||
    relativePath.includes('/documentation/') ||
    /\.(?:md|mdx|rst|txt)$/i.test(relativePath) ||
    /\.(?:md|mdx|rst|txt)$/i.test(normalizedFilePath)
  )
}


// Check if file should be excluded based on config and gitignore
// Returns true if file should be excluded, false otherwise
// @param {string} filePath - Full path to file
// @param {string} rootDir - Root directory of project
// @param {boolean} skipGitignore - If true, skip gitignore checks (for explicitly focused files)
function shouldExcludeFile(filePath, rootDir, skipGitignore = false) {
  // Normalize filePath for cross-platform compatibility FIRST
  // This ensures all path comparisons work consistently on Windows/Linux/Mac
  const normalizedFilePath = filePath.replace(/\\/g, '/')
  const relativePath = path.relative(rootDir, filePath).replace(/\\/g, '/')
  const normalizedReportsDir = reportsDir.replace(/\\/g, '/')

  // ALWAYS exclude the script itself
  const normalizedScriptPath = SCRIPT_PATH.replace(/\\/g, '/')
  const normalizedScriptDir = SCRIPT_DIR.replace(/\\/g, '/')
  if (normalizedFilePath === normalizedScriptPath) {
    return true // Always exclude the script itself
  }
  if (isDocumentationScanPath(relativePath, normalizedFilePath)) {
    return true // Documentation is not a code-hygiene scan target.
  }
  // Check if file in script directory should be included
  if (normalizedFilePath.startsWith(normalizedScriptDir)) {
    // If --scripts flag is set, include scripts (except reports)
    if (includeScripts) {
      // Still exclude reports directory even with --scripts flag
      if (normalizedFilePath.startsWith(normalizedReportsDir) ||
          relativePath.startsWith('docs/todo-tracker/') ||
          relativePath.includes('/docs/todo-tracker/')) {
        return true // Always exclude reports directory
      }
      return false // Include scripts when --scripts flag is set
    }
    // Check if explicitly included via config.include.folders
    if (hasIncludeOverride(relativePath, normalizedFilePath, includeDirs)) {
      return false // Explicitly included, don't exclude
    }
    return true // Exclude other files in script directory
  }

  // Check if file in docs directory should be included
  if (normalizedFilePath.includes('/docs/') || relativePath.startsWith('docs/')) {
    return true // Exclude docs.
  }

  // ALWAYS exclude reports directory (script's own output files)
  // This prevents the script from scanning its own generated reports
  // Note: reportsDir is defined at line 507 as 'docs/todo-tracker'
  if (normalizedFilePath.startsWith(normalizedReportsDir) ||
      relativePath.startsWith('docs/todo-tracker/') ||
      relativePath.includes('/docs/todo-tracker/')) {
    return true // Always exclude reports directory
  }

  // ALWAYS check .gitignore first (permanent exclusion source)
  // This is a project-level exclusion mechanism - respect it always
  // Also exclude dot files/directories early (they're typically config/cache)
  if (!skipGitignore) {
    // Exclude dot files/directories (hidden files - config, cache, etc.)
    const fileName = path.basename(normalizedFilePath)
    if (fileName.startsWith('.') && fileName !== '.') {
      return true // Exclude dot files/directories
    }

    const gitignorePatterns = readGitignore(rootDir)
    for (const pattern of gitignorePatterns) {
      if (pattern.test(relativePath) || pattern.test(fileName)) {
        return true // Excluded by .gitignore
      }
    }
  }

  // Check if file is a test file (architecture-aware detection)
  // Tests are NOT source code - exclude them unless explicitly included via config
  // This check respects config.exclude.testFiles setting (default: true)
  const excludeTestFiles = config?.exclude?.testFiles !== false // Default: exclude tests
  if (excludeTestFiles && isTestFile(filePath, rootDir)) {
    // Check if test fixtures should be included (via --test-fixtures flag)
    if (includeTestFixtures && (normalizedFilePath.includes('/test-fixtures/') || relativePath.includes('test-fixtures/'))) {
      return false // Include test fixtures when --test-fixtures flag is set
    }
    // Check if tests are explicitly included via config or CLI
    if (hasIncludeOverride(relativePath, normalizedFilePath, includeDirs)) {
      return false // Explicitly included via config or CLI
    }

    return true // Exclude test files by default
  }

  // Apply config exclusions using excludeFiles array (loaded from config at top of file)
  // This ensures consistent exclusion logic - all exclusions are in config, checked via excludeFiles
  if (excludeFiles.length > 0) {
    // Check if file matches any exclusion pattern
    for (const pattern of excludeFiles) {
      if (pattern.test(relativePath) || pattern.test(normalizedFilePath)) {
        if (includeTestFixtures && (normalizedFilePath.includes('/test-fixtures/') || relativePath.includes('test-fixtures/'))) {
          return false
        }
        // Check if file is explicitly included (override exclusion)
        if (hasIncludeOverride(relativePath, normalizedFilePath, includeDirs)) {
          return false // Explicitly included via config or CLI
        }
        return true // Excluded by pattern
      }
    }
  } else {
    // Default behavior if no config - use TRULY minimal exclusions only
    // CODEBASE-AGNOSTIC: All project-specific exclusions should be in .todo-tracker.config.js
    // This fallback should rarely be needed (config should always be present)
    // Only exclude the absolute essentials: script itself and reports (already handled above)
    // Everything else (node_modules, .git, etc.) should be in config
    // Note: relativePath and normalizedFilePath are already defined at top of function (lines 2901-2902)

    // If no config, we've already excluded:
    // 1. Script itself (lines 2907-2922)
    // 2. Reports directory (lines 2924-2928)
    // That's all we need - everything else should be in config
    // If config is missing, let gitignore handle the rest

    // ALWAYS check .gitignore (permanent exclusion source - checked above for config path too)
    // This is the primary exclusion mechanism - project-level .gitignore is always respected
    if (!skipGitignore) {
      const gitignorePatterns = readGitignore(rootDir)
      for (const pattern of gitignorePatterns) {
        if (pattern.test(relativePath) || pattern.test(path.basename(normalizedFilePath))) {
          return true
        }
      }
    }
  }
  return false
}

// === GIT INTEGRATION FUNCTIONS ===

// Get list of changed files since git ref
function getChangedFilesSince(sinceRef) {
  try {
    const output = execFileSync('git', ['diff', '--name-only', '-z', '--end-of-options', sinceRef, '--'],
      { encoding: 'utf8', cwd: process.cwd() })
    return output.split('\0').filter(Boolean)
  } catch (error) {
    warn(`⚠️  Warning: Could not get changed files from git: ${error.message}`)
    return null
  }
}

// Get git blame info for a file and line
function getGitBlame(file, line) {
  if (!includeBlame && !includeAge) return null

  try {
    const output = execFileSync('git', ['blame', '-L', `${line},${line}`, '--porcelain', '--', file],
      { encoding: 'utf8', cwd: process.cwd() })
    const lines = output.split('\n')

    const blame = {
      author: null,
      authorEmail: null,
      authorTime: null,
      summary: null
    }

    for (let i = 0; i < lines.length; i++) {
      if (lines[i].startsWith('author ')) {
        blame.author = lines[i].substring(7)
      } else if (lines[i].startsWith('author-mail ')) {
        blame.authorEmail = lines[i].substring(12).replace(/[<>]/g, '')
      } else if (lines[i].startsWith('author-time ')) {
        blame.authorTime = parseInt(lines[i].substring(12), 10)
        if (includeAge) {
          const ageMs = Date.now() / 1000 - blame.authorTime
          const ageDays = Math.floor(ageMs / 86400)
          const ageMonths = Math.floor(ageDays / 30)
          const ageYears = Math.floor(ageDays / 365)

          if (ageYears > 0) {
            blame.age = `${ageYears} year${ageYears > 1 ? 's' : ''}`
          } else if (ageMonths > 0) {
            blame.age = `${ageMonths} month${ageMonths > 1 ? 's' : ''}`
          } else {
            blame.age = `${ageDays} day${ageDays !== 1 ? 's' : ''}`
          }
        }
      } else if (lines[i].startsWith('summary ')) {
        blame.summary = lines[i].substring(8)
      }
    }

    return blame.author ? blame : null
  } catch (error) {
    // File might not be in git, or git might not be available
    return null
  }
}

// Check if git is available
// Check if git is available in the system
// Returns true if git command is available, false otherwise
function isGitAvailable() {
  try {
    execFileSync('git', ['--version'], { stdio: 'ignore' })
    return true
  } catch {
    return false
  }
}

// Add git blame/age info to todo item
// Adds author, date, and age information if --blame or --age flags are set
// @param {Object} todoItem - TODO item object to add git info to
// @param {string} file - File path
// @param {number} line - Line number
// @returns {Object} TODO item with git info added
function addGitInfoToTodoItem(todoItem, file, line) {
  if (includeBlame || includeAge) {
    const blame = getGitBlame(file, line)
    if (blame) {
      if (includeBlame) {
        todoItem.blame = {
          author: blame.author,
          authorEmail: blame.authorEmail,
          date: blame.authorTime ? new Date(blame.authorTime * 1000).toISOString() : null
        }
      }
      if (includeAge && blame.age) {
        todoItem.age = blame.age
      }
    }
  }
  return todoItem
}

// === MAIN SCAN FUNCTION ===
// Comprehensive code scanning function that processes all files and detects issues
// Global variables for summary statistics
let processedCount = 0
let filesWithIssues = new Set()

// Helper function to track files with issues
function trackFileWithIssue(file) {
  if (!filesWithIssues.has(file)) {
    filesWithIssues.add(file)
  }
}

function trackIssueItem(todoItem) {
  if (todoItem && todoItem.file) {
    trackFileWithIssue(todoItem.file)
  }
}

// This is the main entry point for scanning the codebase
function scanCodeComprehensive() {
  scanStartTime = Date.now() // Set scan start time
  const codeFiles = []
  const rootDir = process.cwd()

  // Reset counters for this scan
  processedCount = 0
  filesWithIssues = new Set()

  // Get file extensions from config or use defaults
  // Support multiple languages: TypeScript, JavaScript, Python, Go, Rust, Java, PHP, Ruby
  let extensions = config?.scan?.extensions || [
    '.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs',  // TypeScript/JavaScript
    '.py', '.pyw',                                   // Python
    '.go',                                           // Go
    '.rs',                                           // Rust
    '.java',                                         // Java
    '.php',                                          // PHP
    '.rb',                                           // Ruby
    '.kt', '.kts',                                   // Kotlin
    '.swift',                                        // Swift
    '.scala',                                        // Scala
    '.cpp', '.cc', '.cxx', '.c++', '.hpp', '.h',     // C/C++
    '.cs',                                           // C#
    '.dart',                                         // Dart
    '.r', '.R',                                      // R
    '.sh', '.bash', '.zsh',                         // Shell scripts
    '.sql',                                          // SQL
    '.vue', '.svelte',                              // Vue/Svelte
  ]

  // Add config file extensions if --configs flag is set
  if (includeConfigs) {
    const configExtensions = ['.yaml', '.yml', '.json', '.toml', '.ini', '.cfg', '.conf', '.config']
    extensions = [...new Set([...extensions, ...configExtensions])] // Remove duplicates
  }

  // Escape special regex characters in extensions (e.g., c++ -> c\+\+)
  const escapedExtensions = extensions.map(ext => ext.slice(1).replace(/[+*?^${}()|[\]\\]/g, '\\$&'))
  const extensionRegex = new RegExp(`\\.(${escapedExtensions.join('|')})$`)

  // Build exclude directories list from config
  // CODEBASE-AGNOSTIC: All exclusions are in .todo-tracker.config.js
  // Extract directory names from glob patterns (e.g., "node_modules/**" -> "node_modules")
  // This is used for fast directory-level exclusion during scanning
  // Note: File-level exclusions (excludeFiles) are checked later via shouldExcludeFile()
  let excludeDirs = []

  // Combine always and default exclusions for directory-level exclusion
  // This ensures docs and scripts are excluded by default (from config.exclude.default)
  const allExcludePatterns = [
    ...(config?.exclude?.always || []),
    ...(config?.exclude?.default || [])
  ]

  // Extract top-level directory names strictly from single-level directory glob patterns (e.g. "docs/**", "node_modules/**")
  // Avoid capturing files ("turbo.json", "package.json") or parent directories of deep paths ("tools/todo-tracker/**")
  for (const pattern of allExcludePatterns) {
    const parts = pattern.split('/')
    if (parts.length === 2 && parts[1] === '**' && !/[*?.]/.test(parts[0])) {
      if (!excludeDirs.includes(parts[0])) {
        excludeDirs.push(parts[0])
      }
    }
  }


  // FALLBACK: Minimal directory exclusions if config failed to load
  // This is a safety net for directory scanning when config.exclude.always is unavailable
  // Purpose: Prevent scanning of universal build/dependency directories even if config fails
  // Why needed: Directory scanning happens before file-level exclusions, so we need directory names here
  // Note: This should rarely execute - config should always be present
  if (excludeDirs.length === 0) {
    excludeDirs = [
      "node_modules",  // Dependencies
      ".git",          // Git repository
      ".next",         // Next.js build
      "dist",          // Distribution/build output
      "build",         // Build output
      "coverage",      // Test coverage reports
    ]
  }

  // Remove scripts and docs from exclusion if flags are set
  if (includeScripts) {
    excludeDirs = excludeDirs.filter(dir => dir !== "scripts")
    // Also remove from excludeFiles array (file path patterns)
    excludeFiles = excludeFiles.filter(pattern => {
      const patternStr = pattern.toString()
      // Remove patterns matching scripts/** or scripts/
      return !patternStr.includes('scripts') || patternStr.includes('scripts/todo-tracker') || patternStr.includes('tools/todo-tracker')
    })
  }

  // Always add script's own directory (todo-tracker subfolder)
  const scriptDirName = path.basename(SCRIPT_DIR)
  if (!excludeDirs.includes(scriptDirName)) {
    excludeDirs.push(scriptDirName)
  }

  function scanDirectory(dir) {
    if (!fs.existsSync(dir)) return

    const files = fs.readdirSync(dir, { withFileTypes: true })
    files.forEach((entry) => {
      const file = entry.name
      const fullPath = path.join(dir, file)

      // Skip if directory is excluded
      if (entry.isDirectory()) {
        if (['node_modules', '.next', '.tmp', 'dist', 'build', '__pycache__'].includes(file)
          || file.startsWith('.next-deploy-')
          || (path.basename(dir) === 'scripts' && file === 'archive')) return
        // Check if directory should be excluded
        if (excludeDirs.includes(file)) {
          if (includeTestFixtures && file === 'test-fixtures') {
            // Include test fixtures when --test-fixtures flag is set
          } else {
            return
          }
        }

        // Exclude test directories (tests are NOT source code)
        const excludeTestDirs = config?.exclude?.testFiles !== false // Default: exclude tests
        if (excludeTestDirs && isTestDirectory(fullPath, rootDir)) {
          // Check if tests are explicitly included via config
          if (config?.include?.folders) {
            let explicitlyIncluded = false
            const relativeDirPath = path.relative(rootDir, fullPath).replace(/\\/g, '/')
            for (const includePattern of config.include.folders) {
              const regex = new RegExp(includePattern.replace(/\*\*/g, '.*').replace(/\*/g, '[^/]*'))
              if (regex.test(relativeDirPath) || regex.test(file)) {
                explicitlyIncluded = true
                break
              }
            }
            if (!explicitlyIncluded) {
              return // Skip test directories
            }
          } else {
            return // Skip test directories by default
          }
        }

        // Recursively scan subdirectories
        scanDirectory(fullPath)
        return
      }

      if (!entry.isFile()) {
        return
      }

      // Check for files with known backup/temp extensions (before extension pattern check)
      // These extensions indicate backup/temp files regardless of base extension
      const backupExtensions = [
        '.backup', '.bak', '.old', '.orig', '.save',
        '.tmp', '.temp', '.cache',
        '.archive', '.archived',
        '.final', '.wip', '.work', '.draft',
        '.staging', '.dev', '.test', '.local', '.copy',
        // Numbered variants
        '.backup1', '.backup2', '.bak1', '.bak2',
        '.old1', '.old2', '.tmp1', '.tmp2', '.temp1', '.temp2'
      ]

      // Check if file has backup/temp extension
      const fileExt = path.extname(file).toLowerCase()
      if (backupExtensions.includes(fileExt)) {
        return // Skip files with backup/temp extensions
      }

      // Check if file has multiple extensions with backup/temp in middle
      // e.g., file.backup.ts, file.old.js, file.tmp.py
      const fileName = file.toLowerCase()
      const backupInName = backupExtensions.some(ext => {
        const extWithoutDot = ext.substring(1) // Remove leading dot
        return fileName.includes(`.${extWithoutDot}.`) || fileName.endsWith(`.${extWithoutDot}`)
      })
      if (backupInName) {
        return // Skip files with backup/temp in extension chain
      }

      // Skip if file doesn't match extension pattern
      if (!extensionRegex.test(file)) {
        return
      }

      // Check file exclusions using shouldExcludeFile (comprehensive check)
      // This ensures consistent exclusion logic whether file is focused or scanned from directory
      if (!shouldExcludeFile(fullPath, rootDir, false)) {
        codeFiles.push(fullPath)
      }
    })
  }

  // Auto-detect directories to scan (codebase-agnostic)
  // Scans root directory and excludes known build/dependency directories
  // IMPORTANT: Excludes dot files/directories and checks gitignore FIRST
  function autoDetectDirectories() {
    const detectedDirs = []
    const rootItems = fs.readdirSync(rootDir, { withFileTypes: true })

    // Pre-load gitignore patterns for early exclusion
    const gitignorePatterns = readGitignore(rootDir)

    for (const entry of rootItems) {
      const item = entry.name
      const itemPath = path.join(rootDir, item)
      try {
        if (!entry.isDirectory()) continue

        // ALWAYS skip dot files/directories (config, cache, hidden files)
        // These are typically in gitignore but we skip them early
        if (item.startsWith('.')) {
          continue
        }

        // Check if directory should be excluded using config-based exclusions
        // This uses excludeDirs which is built from config.exclude.always
        // Also check excludeFiles patterns for directory-level exclusions (e.g., "docs/**", "scripts/**")
        let shouldExcludeDir = false

        // Check excludeDirs (from config.exclude.always)
        if (excludeDirs.includes(item)) {
          shouldExcludeDir = true
        }

        // Check excludeFiles patterns for directory exclusions (from config.exclude.default)
        // This handles patterns like "docs/**" and "scripts/**"
        if (!shouldExcludeDir && excludeFiles.length > 0) {
          const relativeItemPath = path.relative(rootDir, itemPath).replace(/\\/g, '/')
          for (const pattern of excludeFiles) {
            // Test against directory name, relative path, and path with trailing slash
            if (pattern.test(item) ||
                pattern.test(relativeItemPath) ||
                pattern.test(relativeItemPath + '/') ||
                pattern.test('/' + relativeItemPath) ||
                pattern.test('/' + relativeItemPath + '/')) {
              // Check if directory should be included via flags
              if (item === 'scripts' && includeScripts) {
                shouldExcludeDir = false // Include scripts when --scripts flag is set
              } else {
                shouldExcludeDir = true
              }
              break
            }
          }
        }

        if (shouldExcludeDir) {
          continue
        }

        // Exclude test directories (tests are NOT source code)
        // This uses architecture-aware detection to identify standard test folders
        const excludeTestDirs = config?.exclude?.testFiles !== false // Default: exclude tests
        if (excludeTestDirs && isTestDirectory(itemPath, rootDir)) {
          // Check if test fixtures should be included (via --test-fixtures flag)
          if (includeTestFixtures && (item === 'test-fixtures' || itemPath.includes('/test-fixtures/') || itemPath.includes('\\test-fixtures\\'))) {
            // Include test fixtures when --test-fixtures flag is set
          } else {
            // Check if tests are explicitly included via config or CLI
            if (config?.include?.folders) {
              let explicitlyIncluded = false
              for (const includePattern of config.include.folders) {
                const regex = new RegExp(includePattern.replace(/\*\*/g, '.*').replace(/\*/g, '[^/]*'))
                const relativeItemPath = path.relative(rootDir, itemPath).replace(/\\/g, '/')
                if (regex.test(relativeItemPath) || regex.test(item)) {
                  explicitlyIncluded = true
                  break
                }
              }
              if (explicitlyIncluded) {
                // Explicitly included, don't skip
              } else {
                continue // Skip test directories
              }
            } else {
              continue // Skip test directories by default
            }
          }
        }

        // Check gitignore FIRST (before shouldExcludeFile to avoid unnecessary work)
        // Match both directory name and path
        const relativePath = path.relative(rootDir, itemPath).replace(/\\/g, '/')
        let excludedByGitignore = false
        for (const pattern of gitignorePatterns) {
          // Test against directory name, relative path, and path with trailing slash
          if (pattern.test(item) ||
              pattern.test(relativePath) ||
              pattern.test(relativePath + '/') ||
              pattern.test('/' + relativePath) ||
              pattern.test('/' + relativePath + '/')) {
            excludedByGitignore = true
            break
          }
        }
        if (excludedByGitignore) {
          continue
        }

        // Additional check: Use shouldExcludeFile for comprehensive exclusion logic
        // This ensures directories are excluded if they match file exclusion patterns from config
        // (e.g., "docs/**" pattern will exclude "docs" directory)
        if (shouldExcludeFile(itemPath, rootDir, false)) {
          continue
        }

        // Push directory name (relative to root) - scanDirectory will handle path resolution
        detectedDirs.push(item)
      } catch (e) {
        // Skip if can't read
        continue
      }
    }

    return detectedDirs.length > 0 ? detectedDirs : ['.'] // Fallback to root if nothing detected
  }

  // Support focused scanning - scan source code directories only (architecture-aware)
  // CODEBASE-AGNOSTIC: Auto-detects directories instead of hardcoding paths
  let directories = []
  let filesToScanDirectly = []

  if (focusTargets.length > 0) {
    // Support multiple --focus flags (files and/or directories)
    focusTargets.forEach(target => {
      if (fs.existsSync(target)) {
        const stat = fs.statSync(target)
        if (stat.isFile()) {
          filesToScanDirectly.push(target)
        } else {
          directories.push(target)
        }
      } else {
        // Focus target doesn't exist, assume it's a directory pattern
        directories.push(target)
      }
    })
  }

  // Only auto-detect directories if we haven't set any yet (not focusing on a file)
  if (directories.length === 0 && filesToScanDirectly.length === 0) {
    if (includeDirs.length > 0) {
    // Check each includeDir - could be file or directory
    includeDirs.forEach(dir => {
      if (fs.existsSync(dir)) {
        const stat = fs.statSync(dir)
        if (stat.isFile()) {
          filesToScanDirectly.push(dir)
        } else {
          directories.push(dir)
        }
      } else {
        directories.push(dir) // Assume directory if doesn't exist (will be skipped in scanDirectory)
      }
    })
    } else if (includeAll) {
      // --all flag: scan root directory (exclusions will filter out build artifacts)
      directories = ["."]
    } else {
      // Default: auto-detect source directories (codebase-agnostic)
      // Scans root and excludes known build/dependency dirs
      directories = autoDetectDirectories()
    }
  }

  // ADD config-specified folders to auto-detected directories (additive, not replacement)
  // But skip if we're focusing on a specific file (don't add directories when focusing on a file)
  if (config?.include?.folders && config.include.folders.length > 0 && filesToScanDirectly.length === 0) {
    // Add config folders to detected directories (avoid duplicates)
    for (const includeFolder of config.include.folders) {
      // Resolve glob patterns to actual directories if needed
      const resolvedFolder = includeFolder.replace(/\*\*/g, '').replace(/\*/g, '')
      if (!directories.includes(resolvedFolder) && !directories.includes(includeFolder)) {
        directories.push(includeFolder)
      }
    }
  }

  if (directories.length > 0) {
    log(`📂 Scanning directories: ${directories.join(', ')}`)
  }
  if (filesToScanDirectly.length > 0) {
    log(`📄 Scanning files directly: ${filesToScanDirectly.join(', ')}`)
  }
  if (includeDirs.length > 0 && filesToScanDirectly.length === 0) {
    log(`➕ Including: ${includeDirs.join(', ')}`)
  }

  directories.forEach(dir => {
    // Resolve relative paths to absolute paths for Windows compatibility
    const resolvedDir = path.isAbsolute(dir) ? dir : path.resolve(rootDir, dir)
    scanDirectory(resolvedDir)
  })

  // Add files to scan directly (if they match extension pattern and aren't excluded)
  filesToScanDirectly.forEach(file => {
    // Check if file was explicitly passed via --focus
    const isExplicitlyFocused = focusTargets.some(target => file === target || file.endsWith(target) || file.includes(target))
    // Check extension pattern
    if (!extensionRegex.test(file)) return
    // Check exclusions (skip gitignore for explicitly focused files)
    // Note: excludeFiles patterns are checked in shouldExcludeFile, so we only need one check
    if (shouldExcludeFile(file, rootDir, isExplicitlyFocused)) return
    codeFiles.push(file)
  })

  // Filter files by --since if specified
  let filesToScan = codeFiles
  if (sinceArg) {
    if (!isGitAvailable()) {
      warn(`⚠️  Warning: Git not available, --since flag ignored`)
    } else {
      const changedFiles = getChangedFilesSince(sinceArg)
      if (changedFiles && changedFiles.length > 0) {
        // Convert to absolute paths for comparison
        const changedFilesAbs = changedFiles.map(f => path.resolve(process.cwd(), f))
        filesToScan = codeFiles.filter(file => {
          const fileAbs = path.resolve(file)
          return changedFilesAbs.some(changed => fileAbs === changed || fileAbs.startsWith(changed))
        })
        log(`📝 Git mode: Scanning ${filesToScan.length} changed files (from ${codeFiles.length} total)`)
      } else {
        log(`📝 Git mode: No changed files found since ${sinceArg}`)
        filesToScan = []
      }
    }
  }

  // Load exclusion file if it exists
  const exclusionFile = path.join(rootDir, '.todo-tracker.exclude')
  const exclusionFileJson = path.join(rootDir, '.todo-tracker.exclusions.json')
  let lineExclusions = new Map() // Map of "file:line" -> Set of pattern types to exclude
  let linePatternExclusions = [] // Array of { fileRegex, lineRegex|lineNumber, patternType, patternTypeTokens, reason }
  let filePatternExclusions = [] // Array of { filePattern, patternType, reason }
  let globalPatternExclusions = [] // Array of { patternType, match, reason }

  const compileGlobToRegex = (globPattern) => new RegExp(
    String(globPattern)
      .replace(/\*\*/g, '.*')
      .replace(/\*/g, '[^/]*')
  )

  // Load simple exclusion file (.todo-tracker.exclude)
  if (fs.existsSync(exclusionFile)) {
    try {
      const exclusionContent = fs.readFileSync(exclusionFile, 'utf8')
      const exclusionLines = exclusionContent.split('\n')
      exclusionLines.forEach((exclusionLine, idx) => {
        const trimmed = exclusionLine.trim()
        // Skip comments and empty lines
        if (!trimmed || trimmed.startsWith('#')) return

        // Format: file:line:pattern:reason
        // Format: file:*:pattern:reason (all lines in file)
        // Format: **/*.ts:*:pattern:reason (glob pattern)
        const parts = trimmed.split(':')
        if (parts.length >= 3) {
          const filePattern = parts[0].trim()
          const linePattern = parts[1].trim()
          const patternType = parts[2].trim()
          const reason = parts.slice(3).join(':').trim() || 'User exclusion'

          if (linePattern === '*') {
            // File-level exclusion
            filePatternExclusions.push({
              filePattern,
              fileRegex: compileGlobToRegex(filePattern),
              patternType,
              patternTypeTokens: splitPatternTypes(patternType),
              reason
            })
          } else {
            // Line-specific exclusion
            const normalizedLinePattern = String(linePattern).trim()
            if (/^\d+$/.test(normalizedLinePattern)) {
              const key = `${filePattern}:${normalizedLinePattern}`
              if (!lineExclusions.has(key)) {
                lineExclusions.set(key, new Set())
              }
              lineExclusions.get(key).add(patternType)
            } else {
              try {
                linePatternExclusions.push({
                  filePattern,
                  fileRegex: compileGlobToRegex(filePattern),
                  lineRegex: new RegExp(normalizedLinePattern),
                  lineNumber: null,
                  patternType,
                  patternTypeTokens: splitPatternTypes(patternType),
                  reason
                })
              } catch (regexError) {
                exitWithError(
                  `Invalid regex in exclusion line pattern from ${exclusionFile}: "${normalizedLinePattern}"\n` +
                  `Error: ${regexError.message}\n` +
                  `This is a critical error. Please fix the regex pattern.`,
                  1
                )
              }
            }
          }
        }
      })
      log(`📋 Loaded ${lineExclusions.size} line exclusions and ${filePatternExclusions.length} file pattern exclusions from .todo-tracker.exclude`)
    } catch (err) {
      // Exclusion file errors are critical - fail loudly
      exitWithError(
        `Failed to load exclusion file ${exclusionFile}: ${err.message}\n` +
        `This is a critical error. Please fix the exclusion file before running the scanner.`,
        1
      )
    }
  }

  // Load JSON exclusion file (.todo-tracker.exclusions.json)
  if (fs.existsSync(exclusionFileJson)) {
    try {
      const exclusionData = JSON.parse(fs.readFileSync(exclusionFileJson, 'utf8'))

      // Process pattern exclusions
      if (exclusionData.patterns) {
        if (!Array.isArray(exclusionData.patterns)) {
          exitWithError(
            `Invalid exclusion file format: "patterns" must be an array\n` +
            `File: ${exclusionFileJson}\n` +
            `This is a critical error. Please fix the exclusion file structure.`,
            1
          )
        }
        exclusionData.patterns.forEach((exclusion, index) => {
          if (!exclusion || typeof exclusion !== 'object') {
            exitWithError(
              `Invalid exclusion entry at patterns[${index}]: must be an object\n` +
              `File: ${exclusionFileJson}\n` +
              `This is a critical error. Please fix the exclusion file.`,
              1
            )
          }
          const filePattern = exclusion.file || exclusion.files
          const linePattern = exclusion.line || '*'
          const patternType = exclusion.pattern || exclusion.type
          const reason = exclusion.reason || 'User exclusion'

          if (!filePattern) {
            exitWithError(
              `Invalid exclusion entry at patterns[${index}]: missing "file" or "files" property\n` +
              `File: ${exclusionFileJson}\n` +
              `This is a critical error. Please fix the exclusion file.`,
              1
            )
          }
          if (!patternType) {
            exitWithError(
              `Invalid exclusion entry at patterns[${index}]: missing "pattern" or "type" property\n` +
              `File: ${exclusionFileJson}\n` +
              `This is a critical error. Please fix the exclusion file.`,
              1
            )
          }

          if (linePattern === '*' || !linePattern) {
            filePatternExclusions.push({
              filePattern,
              fileRegex: compileGlobToRegex(filePattern),
              patternType,
              patternTypeTokens: splitPatternTypes(patternType),
              reason
            })
          } else {
            const normalizedLinePattern = String(linePattern).trim()
            if (/^\d+$/.test(normalizedLinePattern)) {
              const key = `${filePattern}:${normalizedLinePattern}`
              if (!lineExclusions.has(key)) {
                lineExclusions.set(key, new Set())
              }
              lineExclusions.get(key).add(patternType)
            } else {
              // Validate and store line-content regex exclusion
              try {
                linePatternExclusions.push({
                  filePattern,
                  fileRegex: compileGlobToRegex(filePattern),
                  lineRegex: new RegExp(normalizedLinePattern),
                  lineNumber: null,
                  patternType,
                  patternTypeTokens: splitPatternTypes(patternType),
                  reason
                })
              } catch (regexError) {
                exitWithError(
                  `Invalid regex in exclusion entry at patterns[${index}].line: "${linePattern}"\n` +
                  `Error: ${regexError.message}\n` +
                  `File: ${exclusionFileJson}\n` +
                  `This is a critical error. Please fix the regex pattern.`,
                  1
                )
              }
            }
          }
        })
      }

      // Process global exclusions
      if (exclusionData.globalExclusions && exclusionData.globalExclusions.patterns) {
        if (!Array.isArray(exclusionData.globalExclusions.patterns)) {
          exitWithError(
            `Invalid exclusion file format: "globalExclusions.patterns" must be an array\n` +
            `File: ${exclusionFileJson}\n` +
            `This is a critical error. Please fix the exclusion file structure.`,
            1
          )
        }
        exclusionData.globalExclusions.patterns.forEach((exclusion, index) => {
          if (!exclusion || typeof exclusion !== 'object') {
            exitWithError(
              `Invalid global exclusion entry at globalExclusions.patterns[${index}]: must be an object\n` +
              `File: ${exclusionFileJson}\n` +
              `This is a critical error. Please fix the exclusion file.`,
              1
            )
          }
          if (!exclusion.type && !exclusion.pattern) {
            exitWithError(
              `Invalid global exclusion entry at globalExclusions.patterns[${index}]: missing "type" or "pattern" property\n` +
              `File: ${exclusionFileJson}\n` +
              `This is a critical error. Please fix the exclusion file.`,
              1
            )
          }
          try {
            const exclusionFilePattern = exclusion.file || exclusion.files
            globalPatternExclusions.push({
              patternType: exclusion.type || exclusion.pattern,
              patternTypeTokens: splitPatternTypes(exclusion.type || exclusion.pattern),
              match: exclusion.match ? new RegExp(exclusion.match) : null,
              filePattern: exclusionFilePattern || null,
              fileRegex: exclusionFilePattern ? compileGlobToRegex(exclusionFilePattern) : null,
              reason: exclusion.reason || 'Global exclusion'
            })
          } catch (regexError) {
            // Invalid regex in global exclusion
            exitWithError(
              `Invalid regex pattern in globalExclusions.patterns[${index}]: "${exclusion.match}"\n` +
              `Error: ${regexError.message}\n` +
              `File: ${exclusionFileJson}\n` +
              `This is a critical error. Please fix the regex pattern.`,
              1
            )
          }
        })
      }

      log(`📋 Loaded exclusions from .todo-tracker.exclusions.json`)
    } catch (err) {
      // JSON exclusion file errors are critical - fail loudly
      // Check if it's a JSON parse error vs file read error
      if (err instanceof SyntaxError) {
        exitWithError(
          `Invalid JSON in exclusion file ${exclusionFileJson}: ${err.message}\n` +
          `Line: ${err.message.match(/position (\d+)/)?.[1] || 'unknown'}\n` +
          `This is a critical error. Please fix the JSON syntax before running the scanner.`,
          1
        )
      } else {
        exitWithError(
          `Failed to load JSON exclusion file ${exclusionFileJson}: ${err.message}\n` +
          `This is a critical error. Please fix the exclusion file before running the scanner.`,
          1
        )
      }
    }
  }

  // Load pattern exclusions from config file
  if (config && config.patternExclusions && Array.isArray(config.patternExclusions)) {
    config.patternExclusions.forEach((exclusion) => {
      if (exclusion.file || exclusion.files) {
        // File pattern exclusion
        const filePattern = exclusion.file || exclusion.files
        const patternType = exclusion.pattern || exclusion.type
        const reason = exclusion.reason || 'Config exclusion'
        filePatternExclusions.push({
          filePattern,
          fileRegex: compileGlobToRegex(filePattern),
          patternType,
          patternTypeTokens: splitPatternTypes(patternType),
          reason
        })
      } else {
        // Global pattern exclusion
        globalPatternExclusions.push({
          patternType: exclusion.pattern || exclusion.type,
          patternTypeTokens: splitPatternTypes(exclusion.pattern || exclusion.type),
          match: exclusion.match ? new RegExp(exclusion.match) : null,
          reason: exclusion.reason || 'Config exclusion'
        })
      }
    })
    log(`📋 Loaded ${config.patternExclusions.length} pattern exclusions from config`)
  }

  // Track inline exclusion state (for block-level exclusions)
  const inlineExclusionState = new Map() // Map of file -> { disabled: boolean, disabledPatterns: Set }

  const globalPatternExclusionsByType = new Map()
  for (const exclusion of globalPatternExclusions) {
    const tokens = exclusion.patternTypeTokens && exclusion.patternTypeTokens.length > 0
      ? exclusion.patternTypeTokens
      : splitPatternTypes(exclusion.patternType)
    for (const token of tokens) {
      if (!globalPatternExclusionsByType.has(token)) {
        globalPatternExclusionsByType.set(token, [])
      }
      globalPatternExclusionsByType.get(token).push(exclusion)
    }
  }

  // Extract comprehensive issues from files
  log(`🔍 Processing ${filesToScan.length} files...`)
  let cacheHits = 0
  let cacheMisses = 0
  let astParsed = 0
  let cleanCacheHits = 0
  const scanCacheContext = getScanCacheContext(rootDir)

  filesToScan.forEach((file, index) => {
    // Show progress every 10% or every 50 files, whichever is more frequent
    if (filesToScan.length > 10 && (index % Math.max(1, Math.floor(filesToScan.length / 10)) === 0 || index % 50 === 0)) {
      const percent = Math.round((index / filesToScan.length) * 100)
      log(`   Progress: ${percent}% (${index}/${filesToScan.length} files)`)
    }
    processedCount++

    if (getCleanFileCache(file, scanCacheContext)) {
      cleanCacheHits++
      return
    }

    const content = fs.readFileSync(file, "utf8")
    if (!isStrict && !hasFastScanHint(content)) {
      setCleanFileCache(file, scanCacheContext)
      return
    }
    const lines = content.split("\n")

    // Detect file language for architecture-aware detection
    const fileExt = path.extname(file).toLowerCase()
    const fileLanguage = detectFileLanguage(file)

    // AST parsing is expensive and currently only feeds optional diagnostics.
    // Keep normal gate runs on the faster regex path unless explicitly requested.
    const ast = enableAstParsing ? parseFileWithAST(file, content) : null

    // Track cache statistics
    if (ast) {
      astParsed++
      // Cache accounting is intentionally lightweight for performance.
      // Avoid repeated hash+disk reads just to determine cache hit/miss.
      cacheMisses++
    }

    // Initialize inline exclusion state for this file
    const relativePath = path.relative(rootDir, file).replace(/\\/g, '/')
    inlineExclusionState.set(file, { disabled: false, disabledPatterns: new Set(), pythonBlockDisabled: false })
    const filePatternExclusionsForFile = filePatternExclusions.filter(exclusion => exclusion.fileRegex.test(relativePath))
    const linePatternExclusionsForFile = linePatternExclusions.filter(exclusion => exclusion.fileRegex.test(relativePath))

    // Helper function to check if a line is in a field definition context
    // This excludes words that appear in field defaults, enum values, or descriptions
    // Works for any word, not just specific ones like "incomplete"
    const isInFieldDefinitionContext = (line, prevLine = '', nextLine = '') => {
      // Check for field defaults: default="word" or default='word'
      if (/default\s*=\s*["'][^"']+["']/i.test(line)) {
        return true
      }

      // Check for enum type definitions: Literal["word1", "word2", ...]
      if (/Literal\[[^\]]+\]/i.test(line)) {
        return true
      }

      // Check for Pydantic Field definitions: Field(..., default="word", ...)
      if (/Field\([^)]*default\s*=\s*["'][^"']+["']/i.test(line)) {
        return true
      }

      // Check for field descriptions that explain enum values
      if (/description\s*=\s*[^,)]*["'][^"']+["']/i.test(line)) {
        return true
      }

      // Check if previous line has Field( and current line has default or description
      if (/Field\s*\(/i.test(prevLine) && (/\bdefault\s*=/i.test(line) || /\bdescription\s*=/i.test(line))) {
        return true
      }

      // Check for comments explaining that a word is a valid enum/status value
      // This catches comments like: # "incomplete" is a valid status value...
      // Only exclude if next line has a field definition (Literal enum or Field default)
      if ((/^#.*valid.*(?:enum|status|value|field|default)/i.test(line) ||
           /^\/\/.*valid.*(?:enum|status|value|field|default)/i.test(line) ||
           /^#.*is a valid.*(?:enum|status|value|field|default)/i.test(line) ||
           /^\/\/.*is a valid.*(?:enum|status|value|field|default)/i.test(line) ||
           /^#.*not.*incomplete.*code/i.test(line)) &&
          nextLine && (/Literal\[/i.test(nextLine) || /Field\(/i.test(nextLine) || /\w+:\s*Literal\[/i.test(nextLine))) {
        return true
      }

      // Check if this is a comment line and the next line has a field definition
      if ((/^#.*/i.test(line) || /^\/\/.*/i.test(line)) &&
          nextLine &&
          (/Literal\[[^\]]+\]/i.test(nextLine) ||
           /Field\([^)]*default\s*=\s*["'][^"']+["']/i.test(nextLine) ||
           /default\s*=\s*["'][^"']+["']/i.test(nextLine) ||
           /\w+:\s*Literal\[/i.test(nextLine))) {
        return true
      }

      // Check if this is a comment line documenting an enum value
      // (comment contains quoted word, next line has Literal enum with that word)
      if ((/^#.*/i.test(line) || /^\/\/.*/i.test(line)) && nextLine && /Literal\[[^\]]+\]/i.test(nextLine)) {
        // First check: if comment explicitly says it's a valid enum/status value
        // This catches: # "incomplete" is a valid status value...
        // Match patterns like: "valid status value", "is a valid status value", "valid enum value", etc.
        // Also catch: "not incomplete code" which explicitly states it's not incomplete
        if (/valid.*(?:enum|status|value|field|default)/i.test(line) ||
            /is a valid.*(?:enum|status|value|field|default)/i.test(line) ||
            /valid.*status.*value/i.test(line) ||
            /not.*incomplete.*code/i.test(line) ||
            /not incomplete code/i.test(line)) {
          return true
        }

        // Second check: Extract quoted words from comment (e.g., "'incomplete'", '"incomplete"')
        const quotedMatches = line.match(/["']([^"']+)["']/g)
        if (quotedMatches) {
          // Check if any quoted word from comment appears in the next line's Literal enum
          for (const quoted of quotedMatches) {
            const word = quoted.replace(/["']/g, '').trim()
            if (!word) continue
            // Escape special regex characters in word
            const escapedWord = word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
            // Check if word appears in nextLine's Literal enum (with quotes)
            if (new RegExp(`["']${escapedWord}["']`, 'i').test(nextLine)) {
              return true // Comment is documenting this enum value
            }
          }
        }
      }

      // Check if this is a comment line and the previous line has a field definition context
      // (for multi-line field definitions where comment is in the middle)
      if ((/^#.*/i.test(line) || /^\/\/.*/i.test(line)) &&
          prevLine &&
          (/Field\s*\(/i.test(prevLine) ||
           /Literal\[[^\]]+\]/i.test(prevLine))) {
        return true
      }

      return false
    }

    lines.forEach((line, index) => {
      const lineNumber = index + 1
      const trimmedLine = line.trim()
      const fileState = inlineExclusionState.get(file)
      const prevLine = index > 0 ? lines[index - 1] : ''
      const nextLine = index < lines.length - 1 ? lines[index + 1] : ''

      // Check for inline exclusion comments
      // Format: // todo-tracker-disable-next-line (JavaScript/TypeScript)
      // Format: # todo-tracker-disable-next-line (Python)
      // Format: // todo-tracker-disable-next-line: SIMPLIFIED
      // Format: # todo-tracker-disable-next-line: SIMPLIFIED
      // Format: // todo-tracker-disable-line
      // Format: # todo-tracker-disable-line
      // Format: /* todo-tracker-disable */ (JavaScript/TypeScript)
      // Format: # todo-tracker-disable (Python block - until # todo-tracker-enable)
      // Format: /* todo-tracker-enable */
      // Format: # todo-tracker-enable
      const disableNextLineMatch = line.match(/(?:\/\/|#)\s*todo-tracker-disable-next-line(?::\s*(\w+))?/i)
      const disableLineMatch = line.match(/(?:\/\/|#)\s*todo-tracker-disable-line(?::\s*(\w+))?/i)
      const disableBlockMatch = line.match(/(?:\/\*|#)\s*todo-tracker-disable(?::\s*(\w+))?(?:\s*\*\/)?/i)
      const enableBlockMatch = line.match(/(?:\/\*\s*todo-tracker-enable\s*\*\/|#\s*todo-tracker-enable)/i)

      if (disableBlockMatch) {
        const patternType = disableBlockMatch[1]
        if (patternType) {
          fileState.disabledPatterns.add(patternType.toUpperCase())
        } else {
          fileState.disabled = true
        }
      } else if (enableBlockMatch) {
        fileState.disabled = false
        fileState.disabledPatterns.clear()
      }

      if (shouldExclude(line, file)) return // Skip excluded lines

      // Check inline exclusions
      if (fileState.disabled) return // Skip if block is disabled
      if (disableLineMatch) {
        const patternType = disableLineMatch[1]
        if (patternType) {
          fileState.disabledPatterns.add(patternType.toUpperCase())
        } else {
          return // Skip this line entirely
        }
      }

      // Check if previous line had disable-next-line (for THIS line only - don't persist state)
      // This allows disable-next-line to work correctly without affecting subsequent lines
      // Supports both // (JavaScript/TypeScript) and # (Python) comment styles
      const prevLineDisabledPatterns = new Set()
      if (index > 0) {
        const prevLine = lines[index - 1]
        const prevDisableMatch = prevLine.match(/(?:\/\/|#)\s*todo-tracker-disable-next-line(?::\s*(\w+))?/i)
        if (prevDisableMatch) {
          if (prevDisableMatch[1]) {
            // Pattern-specific exclusion for this line only
            prevLineDisabledPatterns.add(prevDisableMatch[1].toUpperCase())
          } else {
            // General exclusion for this line only (don't persist to fileState)
            // Skip this line entirely if previous line had disable-next-line without pattern
            return
          }
        }
      }
      const allDisabledPatterns = new Set([...fileState.disabledPatterns, ...prevLineDisabledPatterns])

      // Check exclusion file exclusions
      const exclusionKey = `${relativePath}:${lineNumber}`
      const fileExclusionKey = `${relativePath}:*`

      // Helper to check if pattern should be excluded
      const isPatternExcluded = (patternType) => {
        // Check inline exclusions (from current line or previous line disable-next-line)
        if (allDisabledPatterns.has(patternType)) return true

        // Check line-specific exclusions
        if (lineExclusions.has(exclusionKey)) {
          const configuredTypes = lineExclusions.get(exclusionKey)
          for (const configuredType of configuredTypes) {
            if (matchesPatternType(configuredType, patternType)) return true
          }
        }

        // Check line-regex exclusions for this file
        for (const exclusion of linePatternExclusionsForFile) {
          if (exclusion.patternTypeTokens?.includes(patternType.toUpperCase()) || matchesPatternType(exclusion.patternType, patternType)) {
            if ((exclusion.lineNumber && exclusion.lineNumber === lineNumber) ||
                (exclusion.lineRegex && exclusion.lineRegex.test(line))) {
              return true
            }
          }
        }

        // Check file pattern exclusions
        for (const exclusion of filePatternExclusionsForFile) {
          if (exclusion.patternTypeTokens?.includes(patternType.toUpperCase()) || matchesPatternType(exclusion.patternType, patternType)) return true
        }

        // Check global pattern exclusions
        const typedGlobalExclusions = globalPatternExclusionsByType.get(patternType.toUpperCase()) || []
        for (const exclusion of typedGlobalExclusions) {
          if (exclusion.patternTypeTokens?.includes(patternType.toUpperCase()) || matchesPatternType(exclusion.patternType, patternType)) {
            if (exclusion.fileRegex && !exclusion.fileRegex.test(relativePath)) continue
            if (!exclusion.match || exclusion.match.test(line)) return true
          }
        }

        return false
      }

      if (!trimmedLine || trimmedLine.length < 3) return // Skip empty/short lines

      // Built-in context-aware exclusions for common code patterns
      // These reduce false positives without requiring extensive exclusion files
      const isLegitimateCode = (patternType, matchedText) => {
        const trimmed = trimmedLine.trim()
        const isComment = trimmed.startsWith('//') || trimmed.startsWith('*') || trimmed.startsWith('/*')
        const isStringLiteral = /^[furbFURB]*['"`]/.test(trimmed) || /['"`].*['"`]/.test(line)

        // Only apply context checks for patterns prone to false positives
        if (!['INCOMPLETE_WORK', 'INCOMPLETE_MARKER', 'CLEANUP_NEEDED', 'FUTURE_FEATURE', 'PYTHON_PASS_ONLY_FUNCTION', 'PYTHON_DOCSTRING_TODO', 'PYTHON_NOTIMPLEMENTED_CONSTANT'].includes(patternType)) {
          return false
        }

        // Extract individual words from matched text for context checking
        const matchedWords = matchedText ? matchedText.toLowerCase().trim().split(/\s+/) : []

        // Exclude if any matched word is part of a method call (e.g., array.add(), list.remove(), this.skills.delete())
        // Check if matched word appears as method name: obj.matchedWord( or this.obj.matchedWord(
        for (const word of matchedWords) {
          if (word && /\w+/.test(word)) {
            // Check for method calls: obj.method(), this.obj.method(), array.method()
            const methodCallPattern = new RegExp(`(?:\\w+\\.|this\\.\\w+\\.)${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*\\(`, 'i')
            if (methodCallPattern.test(line)) {
              return true
            }
            // Also check for standalone method calls: delete(), remove(), etc.
            if (['delete', 'remove', 'clean', 'cleanup'].includes(word.toLowerCase()) &&
                new RegExp(`\\b${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*\\(`, 'i').test(line) &&
                !trimmedLine.startsWith('//') && !trimmedLine.startsWith('*')) {
              return true
            }
          }
        }

        // Exclude if any matched word is part of a variable/function declaration
        // (e.g., const add = ..., function remove() {...})
        for (const word of matchedWords) {
          if (word && /\w+/.test(word) && new RegExp(`\\b(const|let|var|function|async|class|interface|type|enum)\\s+\\w*${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\w*\\s*[=:(]`, 'i').test(line)) {
            return true
          }
        }

        // Exclude if any matched word is an object property key (e.g., { add: ..., remove: ... })
        for (const word of matchedWords) {
          if (word && /\w+/.test(word) && new RegExp(`\\b${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*:\\s*`, 'i').test(line) && !isComment) {
            return true
          }
        }

        // Exclude string literals (unless they're in comments with incomplete indicators)
        if (isStringLiteral && !isComment) {
          return true
        }

        // IMPORTANT: We DO scan JSDoc comments for incomplete work indicators
        // Only exclude JSDoc if it's clearly descriptive AND doesn't contain incomplete work context
        // The patterns themselves should be context-aware to distinguish:
        // - Descriptive: "Adds two numbers" (should NOT flag)
        // - Incomplete work: "TODO: add validation" or "needs to be implemented" (SHOULD flag)

        // Language-aware context checks (only apply to matching language)
        // Python-specific context checks (only for Python files)
        if (fileLanguage === 'python') {
          if (patternType === 'PYTHON_PASS_ONLY_FUNCTION') {
            // Exclude if function has decorators indicating it's abstract or a legitimate stub
            if (/@abstractmethod|@abc\.abstractmethod|def __\w+__|def _\w+__\w+/.test(lines.slice(Math.max(0, index - 2), index + 1).join('\n'))) {
              return true
            }
            // Exclude if function name suggests it's a test stub
            if (/def test_|def _test_/.test(line)) {
              return true
            }
          }

          if (patternType === 'PYTHON_NOTIMPLEMENTED_CONSTANT') {
            // Exclude if NotImplemented is used in rich comparison methods (legitimate use)
            if (/def __eq__|def __lt__|def __gt__|def __le__|def __ge__/.test(lines.slice(Math.max(0, index - 5), index + 1).join('\n'))) {
              return true
            }
            // Exclude if NotImplemented is used in type hints or isinstance checks
            if (/isinstance.*NotImplemented|NotImplemented.*type|Type\[.*NotImplemented\]/.test(line)) {
              return true
            }
          }

          if (patternType === 'PYTHON_DOCSTRING_TODO') {
            // Exclude docstrings that are just descriptive, not indicating incomplete work
            if (/This (method|function|class).*TODO.*done|TODO.*already|TODO.*completed/.test(matchedText)) {
              return true
            }
          }

          if (patternType === 'INCOMPLETE_MARKER' &&
              /\.done\s*\(\s*\)/.test(line) &&
              !isComment) {
            return true
          }

          if (patternType === 'PYTHON_RETURN_NONE_ONLY') {
            // Exclude methods that legitimately return None (property getters, event handlers, etc.)
            if (/def (get|set|is_|has_|can_|should_|will_)|def on_|def handle_/.test(line)) {
              return true
            }
          }

          if (patternType === 'PYTHON_RETURN_EMPTY_LIST' || patternType === 'PYTHON_RETURN_EMPTY_DICT') {
            // Exclude methods that might legitimately return empty collections
            if (/def get_.*_list|def get_.*_dict|def list_|def dict_/.test(line)) {
              return true
            }
          }

          if (patternType === 'PYTHON_SUPER_ONLY_METHOD') {
            // This is already quite specific, but exclude if it's clearly just delegation
            if (/def __init__|def __new__|def __del__/.test(line)) {
              return true
            }
          }

          if (patternType === 'PYTHON_WIP_COMMENT') {
            // Exclude if it's clearly marked as intentionally incomplete
            if (/intentionally|by design|placeholder|stub/.test(line)) {
              return true
            }
          }
        }

        // TypeScript/JavaScript-specific context checks
        if (fileLanguage === 'typescript' || fileLanguage === 'javascript') {
          // Exclude import/export statements
          if (/^\s*(import|export)\s+.*\b(from|as|default)\b/i.test(line)) {
            return true
          }

          // Exclude type definitions (TypeScript only)
          if (fileLanguage === 'typescript' && /^\s*(type|interface|enum|namespace)\s+\w+/i.test(line)) {
            return true
          }
        }

        // Exclude MOCK_DATA pattern - specific false positive patterns identified
        // These are comments/documentation about mocks, not actual mock data in code
        if (patternType === 'MOCK_DATA') {
          // Exclude documentation explaining NO mock data or intentional mock usage
          if (/no mock data|production-safe.*mock|intentional.*mock|documentation.*mock|mocks for testing/i.test(line) &&
              (/\/\/|\/\*|\*|#/).test(line.trim())) {
            return true
          }
          // Generic false positive patterns for test/config infrastructure.
          const falsePositivePatterns = [
            /Tests often use [`'"]any[`'"] for mocks/i,
            /Tests may need local types for mocks/i,
            /Tests may use hardcoded URLs for mocks/i,
            /Tests may need local enums for mocks/i,
            /Clear mocks between tests/i,
            /Restore mocks between tests/i,
            /clearMocks:\s*true/i,
            /restoreMocks:\s*true/i,
            /Handle mock API scenarios/i,
          ]

          // Check if line matches any false positive pattern
          for (const pattern of falsePositivePatterns) {
            if (pattern.test(line)) {
              return true // Exclude this false positive
            }
          }
        }

        return false
      }

      let matched = false

      // 1. Check for explicit TODO patterns
      if (EXPLICIT_LINE_HINT_REGEX.test(line)) {
      for (const pattern of explicitTodoPatterns) {
        // Reset regex lastIndex to prevent state issues
        pattern.lastIndex = 0
        if (pattern.test(line)) {
          // Check if EXPLICIT_TODO is excluded
          if (isPatternExcluded("EXPLICIT_TODO")) {
            continue
          }

          // EXPLICIT_TODO is always a blocker - needs case-by-case review
          const priority = 1 // Blocker - explicit TODOs must be reviewed
          const todoItem = addGitInfoToTodoItem({
            file,
            line: lineNumber,
            type: "EXPLICIT_TODO",
            text: trimmedLine,
            priority: priority,
            category: "explicit",
            source: "explicit_todo"
          }, file, lineNumber)


          todos.explicit.push(todoItem)
          todos.byCategory.explicit.push(todoItem)
          trackIssueItem(todoItem)

          // Categorize by priority
          switch (todoItem.priority) {
            case 1:
              todos.critical.push(todoItem)
              break
            case 2:
              todos.high.push(todoItem)
              break
            case 3:
              todos.medium.push(todoItem)
              break
            case 4:
              todos.low.push(todoItem)
              break
          }
          matched = true
          break // Only match first pattern
        }
      }
      }

      if (matched) return // Skip other checks if explicit TODO found

      // 2. Check for deceptive language patterns
      if (DECEPTIVE_LINE_HINT_REGEX.test(line)) {
      for (const pattern of deceptivePatterns) {
        // Skip excluded patterns (like regex.exec)
        if (pattern.exclude) continue

        // Check if this pattern is excluded via inline comment or exclusion file
        if (isPatternExcluded(pattern.type)) continue

        // Check pattern match first. Most tracker regexes are global (/g), so
        // reset lastIndex before and after test() or the follow-up exec() can
        // start after the match and silently miss it.
        pattern.regex.lastIndex = 0
        if (!pattern.regex.test(line)) {
          pattern.regex.lastIndex = 0
          continue
        }
        pattern.regex.lastIndex = 0

        // Skip if line is in a field definition context (field defaults, enum values, descriptions)
        // This prevents matching words that are valid enum values, not lazy coding markers
        // Only check AFTER pattern matches to avoid excluding legitimate matches
        if (isInFieldDefinitionContext(line, prevLine, nextLine)) {
          continue
        }

        // Skip STUB_IN_PRODUCTION and MOCK_DATA inside actual test files (tests legitimately mock methods/services)
        if ((pattern.type === "STUB_IN_PRODUCTION" || pattern.type === "MOCK_DATA") &&
            isTestFile(file, rootDir)) {
          continue
        }

        // Check for false positive patterns BEFORE pattern matching
        // This prevents matching known false positives
        if (pattern.type === 'MOCK_DATA') {
          const falsePositivePatterns = [
            /Tests often use [`'"]any[`'"] for mocks/i,
            /Tests may need local types for mocks/i,
            /Tests may use hardcoded URLs for mocks/i,
            /Tests may need local enums for mocks/i,
            /Clear mocks between tests/i,
            /Restore mocks between tests/i,
            /clearMocks:\s*true/i,
            /restoreMocks:\s*true/i,
            /Handle mock API scenarios/i,
          ]
          if (falsePositivePatterns.some(fp => fp.test(line))) {
            continue // Skip this false positive
          }
        }

        // Skip QUICK_HACK if it's in documentation or searching for HACK
        if (pattern.type === "QUICK_HACK" &&
            (/Find.*HACK|Search.*HACK|Detect.*HACK|Check.*HACK|TODO\|FIXME\|HACK/i.test(line) ||
             /['"]\w*HACK\w*['"]/.test(line))) {
          continue
        }

        // Skip SHORTCUT_SOLUTION if it's a comment explaining what code does (not lazy coding)
        if (pattern.type === "SHORTCUT_SOLUTION" &&
            (/\/\/\s*(Create|Add|Generate|Build|Setup|Initialize|Configure|Install|Enable|Activate|Start|Run|Execute|Call|Invoke|Return|Throw|Catch|Log|Print|Display|Show|Output|Input|Read|Write|Save|Load|Import|Export|Include|Exclude|Skip|Ignore|Filter|Sort|Map|Reduce|Iterate|Loop|Traverse|Navigate|Access|Modify|Change|Edit|Fix|Repair|Restore|Backup|Copy|Move|Rename|Delete|Clear|Reset|Initialize|Setup|Configure|Install|Uninstall|Enable|Disable|Activate|Deactivate|Start|Stop|Pause|Resume|Continue|Break|Exit|Quit|Abort|Cancel|Confirm|Prompt|Ask|Request|Response|Send|Receive|Connect|Disconnect|Open|Close|Lock|Unlock|Encrypt|Decrypt|Encode|Decode|Hash|Verify|Sign|Validate|Check|Test|Debug|Trace|Monitor|Watch|Listen|Observe|Notify|Alert|Warn|Error|Info|Success|Fail|Pass|Skip|Retry|Timeout|Wait|Sleep|Delay|Schedule|Queue|Stack|Heap|Cache|Store|Retrieve|Fetch|Pull|Push|Pop|Peek|Insert|Append|Prepend|Remove|Delete|Clear|Empty|Fill|Drain|Flush|Sync|Async|Await|Promise|Resolve|Reject|Then|Catch|Finally|Try|Catch|Finally|Throw|Raise|Handle|Process|Manage|Control|Govern|Regulate|Limit|Restrict|Allow|Permit|Deny|Block|Unblock|Grant|Revoke|Approve|Reject|Accept|Decline|Confirm|Cancel|Commit|Rollback|Abort|Finish|Complete|Done|Ready|Pending|Waiting|Processing|Running|Stopped|Paused|Resumed|Started|Initialized|Configured|Setup|Installed|Enabled|Disabled|Activated|Deactivated|Opened|Closed|Locked|Unlocked|Connected|Disconnected|Sent|Received|Loaded|Saved|Created|Updated|Deleted|Modified|Changed|Edited|Fixed|Repaired|Restored|Backed|Copied|Moved|Renamed|Cleared|Reset)\s+\w+\s+shortcut/i.test(line) ||
             /\*\s*(Create|Add|Generate|Build|Setup|Initialize|Configure|Install|Enable|Activate|Start|Run|Execute|Call|Invoke|Return|Throw|Catch|Log|Print|Display|Show|Output|Input|Read|Write|Save|Load|Import|Export|Include|Exclude|Skip|Ignore|Filter|Sort|Map|Reduce|Iterate|Loop|Traverse|Navigate|Access|Modify|Change|Edit|Fix|Repair|Restore|Backup|Copy|Move|Rename|Delete|Clear|Reset|Initialize|Setup|Configure|Install|Uninstall|Enable|Disable|Activate|Deactivate|Start|Stop|Pause|Resume|Continue|Break|Exit|Quit|Abort|Cancel|Confirm|Prompt|Ask|Request|Response|Send|Receive|Connect|Disconnect|Open|Close|Lock|Unlock|Encrypt|Decrypt|Encode|Decode|Hash|Verify|Sign|Validate|Check|Test|Debug|Trace|Monitor|Watch|Listen|Observe|Notify|Alert|Warn|Error|Info|Success|Fail|Pass|Skip|Retry|Timeout|Wait|Sleep|Delay|Schedule|Queue|Stack|Heap|Cache|Store|Retrieve|Fetch|Pull|Push|Pop|Peek|Insert|Append|Prepend|Remove|Delete|Clear|Empty|Fill|Drain|Flush|Sync|Async|Await|Promise|Resolve|Reject|Then|Catch|Finally|Try|Catch|Finally|Throw|Raise|Handle|Process|Manage|Control|Govern|Regulate|Limit|Restrict|Allow|Permit|Deny|Block|Unblock|Grant|Revoke|Approve|Reject|Accept|Decline|Confirm|Cancel|Commit|Rollback|Abort|Finish|Complete|Done|Ready|Pending|Waiting|Processing|Running|Stopped|Paused|Resumed|Started|Initialized|Configured|Setup|Installed|Enabled|Disabled|Activated|Deactivated|Opened|Closed|Locked|Unlocked|Connected|Disconnected|Sent|Received|Loaded|Saved|Created|Updated|Deleted|Modified|Changed|Edited|Fixed|Repaired|Restored|Backed|Copied|Moved|Renamed|Cleared|Reset)\s+\w+\s+shortcut/i.test(line))) {
          continue
        }

        // Skip QUICK_FIX if it's in a string literal describing functionality (not lazy coding)
        if (pattern.type === "QUICK_FIX" &&
            /['"`].*Quick.*auto-fix.*['"`]/.test(line)) {
          continue
        }

        // Skip TEMPORAL_LANGUAGE if it's in a string literal describing functionality
        if (pattern.type === "TEMPORAL_LANGUAGE" &&
            (/['"`].*Quick.*auto-fix.*['"`]/.test(line) ||
             /console\.(warn|error|log)\s*\([^)]*(?:bypass|opportunity|security|limitation)/i.test(line) ||
             /\/\/.*(Get|Create|Return|Fallback|Default).*(minimal|basic).*(valid|skill|object|structure)/i.test(line))) {
          continue
        }

        // Skip BYPASS_SOLUTION if it's a warning message about security (not lazy coding, just informing users)
        if (pattern.type === "BYPASS_SOLUTION" &&
            /console\.(warn|error|log)\s*\([^)]*(?:bypass|security|limitation|opportunity)/i.test(line)) {
          continue
        }

        // Skip MINIMAL_IMPLEMENTATION if it's describing a fallback structure (not lazy coding)
        if (pattern.type === "MINIMAL_IMPLEMENTATION" &&
            /\/\/.*(Get|Create|Return|Fallback|Default).*(minimal|basic).*(valid|skill|object|structure|implementation)/i.test(line)) {
          continue
        }

        // Skip SIMPLIFIED if it's a comment explaining intentional simplification (not lazy coding)
        if (pattern.type === "SIMPLIFIED" &&
            (/\/\/\s*Simplified.*\(.*unused.*scans.*all/i.test(line) ||
             /\/\/\s*(This is a simplified|Simplified).*(implementation|version).*(In a real-world|In reality)/i.test(line) ||
             /\/\/\s*Generate.*\(simplified\)/i.test(line))) {
          // These are documented simplifications - exclude them but they should be improved
          continue
        }

        if (pattern.type === "MASKED_TODO" &&
            /\bstatus\b.*\bcomplete\b.*\bpartial\b/i.test(line) &&
            /\bmissing(?:_|\s+)?facts?\b/i.test(line)) {
          continue
        }

        // Note: Field definition context check above handles MASKED_TODO false positives
        // No need for word-specific exclusions here

        // Skip UNSAFE_ASSUMPTIONS if it's a safe fallback (not unsafe)
        if (pattern.type === "UNSAFE_ASSUMPTIONS" &&
            (/\/\/.*assume.*different.*\(safer\)/i.test(line) ||
             /\/\/.*assume.*different.*\(safe\)/i.test(line) ||
             /\/\/.*Different.*metadata.*assume.*different/i.test(line))) {
          continue
        }

        // Skip UNIMPLEMENTED_FEATURE if it's a warning about unsupported features (not lazy coding)
        if (pattern.type === "UNIMPLEMENTED_FEATURE" &&
            /console\.(warn|error|log)\s*\([^)]*(?:not fully supported|not supported|unsupported|not implemented)/i.test(line)) {
          continue
        }

        // Skip WOULD_NEED if it's a comment explaining future enhancement (not lazy coding)
        if (pattern.type === "WOULD_NEED" &&
            /\/\/.*(This is a simplified|simplified).*(in reality|would need)/i.test(line)) {
          continue
        }

        // Pattern exclusions are now handled via .todo-tracker.exclusions.json or config.patternExclusions
        // All false positive exclusions have been moved to configuration files

        // Skip EXPLICIT_MARKERS if it's a test name or test assertion (not lazy coding, just test naming)
        if (pattern.type === "EXPLICIT_MARKERS" &&
            (/^\s*(it|test|describe|context)\s*\(['"].*FIX_BUGS/i.test(line) ||
             /expect\(.*\)\.to(Contain|Equal|Be|Match)/i.test(line) ||
             /assert\(|should\(|\.should\./i.test(line))) {
          continue
        }

        // Skip EXPLICIT_MARKERS if it's in an exclusion comment explaining why something is NOT incomplete
        if (pattern.type === "EXPLICIT_MARKERS" &&
            (/todo-tracker-disable/i.test(line) ||
             /is.*not incomplete/i.test(line) ||
             /not incomplete code/i.test(line) ||
             /valid.*status value/i.test(line) ||
             /intentional.*not incomplete/i.test(line))) {
          continue
        }

        // Skip EXPLICIT_MARKERS if it's explaining external library type definition gaps (not our code)
        // These are documentation about third-party library issues, not incomplete implementations
        if (pattern.type === "EXPLICIT_MARKERS" &&
            (/external.*library.*type.*definition/i.test(line) ||
             /library.*type.*definition.*incomplete/i.test(line) ||
             /type.*definition.*incomplete.*external.*library/i.test(line))) {
          continue
        }

        // Skip AI_GENERATED_MARKER if it's a legitimate auto-generated file marker with update instructions
        if (pattern.type === "AI_GENERATED_MARKER" &&
            (/This file was auto-generated.*Run.*sync/i.test(line) ||
             /This file was auto-generated.*Run.*update/i.test(line) ||
             /This file was auto-generated.*Run.*regenerate/i.test(line) ||
             /program\.(name|description|version)/i.test(line))) {
          continue
        }

        // Skip INCOMPLETE_WORK if it's a comment explaining what to do (not incomplete work)
        if (pattern.type === "INCOMPLETE_WORK" &&
            trimmedLine.startsWith('//') &&
            (trimmedLine.includes('Add') || trimmedLine.includes('Example') || trimmedLine.includes('Format')) &&
            !trimmedLine.includes('TODO') && !trimmedLine.includes('FIXME') && !trimmedLine.includes('HACK') &&
            !trimmedLine.includes('not implemented') && !trimmedLine.includes('missing')) {
          continue
        }

        // Skip DEPRECATED_CODE if it's a string literal/template literal used as ID (not deprecated code)
        if (pattern.type === "DEPRECATED_CODE" &&
            (/\b(id|key|name|identifier)\s*[:=]\s*['"`]DEPRECATED/i.test(line) ||
             /\b(id|key|name|identifier)\s*[:=]\s*['"`].*DEPRECATED/i.test(line) ||
             /^[furbFURB]*['"`].*[Dd]eprecated.*['"`]\s*,?\s*$/.test(trimmedLine))) {
          continue
        }

        // Skip HARDCODED_PLACEHOLDER_TEXT if it's design token documentation
        if (pattern.type === "HARDCODED_PLACEHOLDER_TEXT" &&
            (/design token|WORLDBEATING.*placeholder|token defines.*placeholder|semantic.*design token/i.test(line) &&
             (/\/\/|\/\*|\*|#/).test(line.trim()))) {
          continue
        }

        // Skip PLACEHOLDER_VALUES if it's in variable names or code handling placeholders
        if (pattern.type === "PLACEHOLDER_VALUES") {
          // Exclude variable names containing "placeholder" (const placeholderRegex = ...)
          if (/\b\w*placeholder\w*\s*[=:]/i.test(line)) {
            continue
          }
          // Exclude code that handles/replaces placeholders (.test(placeholderRegex), .replace(placeholderRegex))
          if (/\.(replace|test|match|exec|search|split)\s*\(\s*\w*placeholder\w*/i.test(line)) {
            continue
          }
          // Exclude comments about placeholder handling (any comment explaining placeholder handling)
          if (/\/\/.*(Replace|Remove|Add|Update|Set|Get|Check|Validate|Handle|Process).*(custom|header|footer|template).*placeholder/i.test(line)) {
            continue
          }
          // Exclude comments explaining placeholder behavior (not lazy coding)
          if (/\/\/.*placeholder.*(not found|doesn't have|doesn't need|skip|fine|ok|that's fine)/i.test(line)) {
            continue
          }
          // Exclude any line that's actually implementing placeholder handling (not lazy coding)
          if (/placeholderRegex|placeholderPattern|placeholder\s*=/i.test(line) &&
              !/\/\/.*placeholder.*(?:TODO|FIXME|HACK|XXX|TBD|NYI|WIP|incomplete|not implemented|not finished|unfinished|broken|fixme|hack|workaround|quick fix|quick hack|temporary fix|temporary solution|simplified|minimal|partial|incomplete|unimplemented|missing|needed|required|should|must|will|would|can|could|may|might|maybe|perhaps|probably|likely|unlikely|possibly|potentially)/i.test(line)) {
            continue
          }
        }

        // Check if pattern matches (use exec to get capture groups)
        const match = pattern.regex.exec(line)
        pattern.regex.lastIndex = 0 // Reset regex
        if (!match) continue // Pattern doesn't match

        const matchedText = match[0] || ''
        const capturedGroup = match[1] || '' // For patterns with capture groups
        const currentIssueFilePath = String(
          typeof filePath !== 'undefined'
            ? filePath
            : (typeof file !== 'undefined' ? file : '')
        ).replace(/\\/g, '/')

        if ((pattern.type === "FAKE_RUNTIME_SUCCESS" || pattern.type === "FALSE_SUCCESS") &&
            /\b(?:don'?t|do\s+not|never|avoid|avoids|prevent|prevents|refuse|refuses|refusing|not|instead\s+of)\b.*\b(?:fake|dummy|simulated|synthetic|pretend)\s+(?:success|fill|filled|order|execution|broker|runtime|trade|response|receipt)\b/i.test(line)) {
          continue
        }

        if (pattern.type === "RUNTIME_FALLBACK_DEFAULT" &&
            (/\b(?:without\s+inventing|disabled|disable|refuse|refuses|refusing|avoid|avoids|prevent|prevents|do\s+not|never|not)\b.*\bfallback\b/i.test(line) ||
             /\bcannot\b.*\bfallback\b/i.test(line) ||
             /\bfallback\b.*\b(?:disabled|disable|refuse|refuses|refusing|not\s+allowed|cannot|without\s+inventing)\b/i.test(line) ||
             /(?:^|\/)(?:test|tests|spec|__tests__|fixtures|backtest|backtesting)(?:\/|$)/i.test(currentIssueFilePath) ||
             /\b(?:backtest|backtesting|replay|historical|parity)\b.*\bfallback\b/i.test(line) ||
             /\bfallback\b.*\b(?:backtest|backtesting|replay|historical|parity)\b/i.test(line) ||
             /\b(?:backward-compatible|backwards-compatible|compatibility)\b.*\bfallback\b/i.test(line) ||
             /\bfallback\b.*\b(?:backward-compatible|backwards-compatible|compatibility)\b/i.test(line) ||
             /\b(?:broker callback failed|error detail|response text|responsetext)\b.*\bfallback\b/i.test(line) ||
             /\bfallback\b.*\b(?:broker callback failed|error detail|response text|responsetext)\b/i.test(line) ||
             /\bfallback strategy\b/i.test(line) ||
             /\bcanonical source fallback\b/i.test(line) ||
             /\bfallback\b.*\b(?:polling|order event|parse|persisted order state|audit logging|sync audit|canonical)\b/i.test(line) ||
             /\b(?:polling|order event|parse|persisted order state|audit logging|sync audit|canonical)\b.*\bfallback\b/i.test(line) ||
             /\bfallback\b.*\b(?:headers|circuit breaker|callback|cancel\+place|cancel old order|place new one|emergency stop|kill switch)\b/i.test(line) ||
             /\b(?:headers|circuit breaker|callback|cancel\+place|cancel old order|place new one|emergency stop|kill switch)\b.*\bfallback\b/i.test(line))) {
          continue
        }

        if (pattern.type === "RUNTIME_GUARDRAIL_BYPASS" &&
            (/\b(?:avoid|avoids|prevent|prevents|blocking|blocks|blocked|rather\s+than|missing|invalid)\b.*\b(?:bypass|bypassing|risk|validation|audit|event)\b/i.test(line) ||
             /\bskipping\b.*\b(?:audit log|audit event|event)\b.*\b(?:missing|invalid)\b/i.test(line) ||
             /\bskipping\b.*\bjob\b.*\bbecause\b/i.test(line) ||
             /\bskipping\b.*\bjob\b.*\bbecause\b.*\bis not configured\b/i.test(line))) {
          continue
        }

        // Skip GENERIC_ERROR_THROW if error message is specific enough
        if (pattern.type === "GENERIC_ERROR_THROW") {
          // Extract error message from matched text or capture group
          const errorMsgMatch = matchedText.match(/["']([^"']+)["']/)
          const errorMsg = (capturedGroup || (errorMsgMatch && errorMsgMatch[1]) || '').toLowerCase()

          if (errorMsg) {
            // Exclude specific error messages (e.g., "Skill is required", "User not found")
            const specificIndicators = ['is required', 'not found', 'not available', 'not allowed', 'invalid', 'missing', 'required', 'must be', 'should be', 'cannot be', 'failed to', 'unable to', 'expected', 'actual', 'found', 'exists', 'does not', "doesn't", 'is not', 'are not', 'was not', 'were not', 'has not', 'have not', 'will not', 'would not', 'can not', 'cannot', 'should not', 'must not', 'may not', 'might not', 'could not', 'did not', 'do not']
            if (specificIndicators.some(indicator => errorMsg.includes(indicator))) {
              continue
            }
          }
        }

        // Skip if it's legitimate code (method calls, variable declarations, etc.)
        if (isLegitimateCode(pattern.type, matchedText)) {
          continue
        }

        // CONTEXT-AWARE: Calculate confidence score
        const context = analyzeContextWindow(lines, index, 3)
        const confidence = calculateConfidenceScore(line, context, pattern.type)

        // Skip low-confidence matches for certain patterns
        // This reduces false positives from isolated keywords
        // Docstrings/comments are analyzed contextually - low confidence means likely false positive
        if (['BASIC_VERSION', 'PLACEHOLDER_VALUES', 'INCOMPLETE_MARKER', 'INCOMPLETE_WORK', 'RETURN_BASIC', 'IMPORTANT_NOTES'].includes(pattern.type) && confidence < 4) {
          continue
        }

        // For other patterns, require minimum confidence
        // Note: We don't hard-exclude docstrings - context-aware scoring handles them
        if (confidence < 3) {
          continue
        }

        const todoItem = addGitInfoToTodoItem({
            file,
            line: lineNumber,
            type: pattern.type,
            text: trimmedLine,
            priority: categorizeTodo(trimmedLine, pattern.type, pattern.severity),
            category: pattern.category,
            severity: pattern.severity,
            source: "deceptive_language",
            confidence: confidence // Add confidence score
          }, file, lineNumber)
          todos.deceptive.push(todoItem)
          todos.byCategory[pattern.category].push(todoItem)
          trackIssueItem(todoItem)

          switch (todoItem.priority) {
            case 1:
              todos.critical.push(todoItem)
              break
            case 2:
              todos.high.push(todoItem)
              break
            case 3:
              todos.medium.push(todoItem)
              break
            case 4:
              todos.low.push(todoItem)
              break
          }
          matched = true
          break // Only match first deceptive pattern
      }
      }

      if (matched) return // Skip other checks if deceptive pattern found

      // 3. Check for temporary code patterns
      if (TEMPORARY_LINE_HINT_REGEX.test(line)) {
      for (const pattern of temporaryCodePatterns) {
        if (pattern.test(line)) {
          // Check if TEMPORARY_CODE is excluded
          if (isPatternExcluded("TEMPORARY_CODE")) continue

          // Exclude false positives: "templates", "template", etc. (not temporary code)
          if (/\b(templates?|templateDir|templatePath|templateName|templateFile)\b/i.test(line) &&
              !/\b(temporary|temp |TEMP)\b/i.test(line)) {
            continue
          }

          // Exclude regular comments that don't indicate temporary code
          if (trimmedLine.startsWith('//') &&
              !trimmedLine.toLowerCase().includes('temporary') &&
              !trimmedLine.toLowerCase().includes('temp ') &&
              !trimmedLine.toLowerCase().includes('quick fix') &&
              !trimmedLine.toLowerCase().includes('workaround') &&
              !trimmedLine.toLowerCase().includes('placeholder') &&
              !trimmedLine.toLowerCase().includes('stub') &&
              !trimmedLine.toLowerCase().includes('mock')) {
            continue
          }

          const todoItem = addGitInfoToTodoItem({
            file,
            line: lineNumber,
            type: "TEMPORARY_CODE",
            text: trimmedLine,
            priority: categorizeTodo(trimmedLine, "TEMPORARY", "MEDIUM"),
            category: "temporary",
            source: "temporary_code"
          }, file, lineNumber)
          todos.temporary.push(todoItem)
          todos.byCategory.temporary.push(todoItem)
          trackFileWithIssue(file)

          switch (todoItem.priority) {
            case 1:
              todos.critical.push(todoItem)
              break
            case 2:
              todos.high.push(todoItem)
              break
            case 3:
              todos.medium.push(todoItem)
              break
            case 4:
              todos.low.push(todoItem)
              break
          }
          matched = true
          break
        }
      }
      }

      if (matched) return // Skip other checks if temporary pattern found

      // 3b. Check for debug statements (only if --debug flag is set)
      if (includeDebug) {
        for (const pattern of debugStatementPatterns) {
          if (pattern.test(line)) {
            const todoItem = {
              file,
              line: lineNumber,
              type: "DEBUG_STATEMENT",
              text: trimmedLine,
              priority: categorizeTodo(trimmedLine, "DEBUG", "LOW"),
              category: "temporary",
              source: "debug_statement"
            }
            todos.temporary.push(todoItem)
            todos.byCategory.temporary.push(todoItem)
          trackIssueItem(todoItem)
            todos.debugging.push(todoItem)
            trackFileWithIssue(file)

            switch (todoItem.priority) {
              case 1:
                todos.critical.push(todoItem)
                break
              case 2:
                todos.high.push(todoItem)
                break
              case 3:
                todos.medium.push(todoItem)
                break
              case 4:
                todos.low.push(todoItem)
                break
            }
            matched = true
            break // Only match first pattern
          }
        }
      }

      if (matched) return // Skip other checks if debug pattern found

      // 4. Check for incomplete implementations
      if (INCOMPLETE_LINE_HINT_REGEX.test(line)) {
      for (const pattern of incompletePatterns) {
        // Skip field definition context BEFORE pattern matching to avoid false positives
        // This prevents matching words that are valid enum values, not incomplete code
        // Check BEFORE pattern matching to avoid flagging comments that document enum values
        if (isInFieldDefinitionContext(line, prevLine, nextLine)) {
          continue // Skip this pattern entirely if in field definition context
        }

        if (pattern.test(line)) {
          // Check if INCOMPLETE_IMPLEMENTATION is excluded
          if (isPatternExcluded("INCOMPLETE_IMPLEMENTATION")) continue

          // Exclude standard API method calls ONLY when they're clearly complete implementations
          // Pattern: object.method() where method is a standard API method (abort, close, etc.)
          // This excludes: controller.abort(), stream.close(), connection.disconnect(), etc.
          // But does NOT exclude: standalone abort() calls (C/C++) which might be incomplete
          // Also check for incomplete indicators - if present, don't exclude (it's a real issue)
          const hasIncompleteIndicator = /\b(TODO|FIXME|not implemented|incomplete|stub|placeholder|add|needs|missing)\b/i.test(line)
          if (!hasIncompleteIndicator && /\.(abort|close|disconnect|destroy|cleanup|dispose|stop|end)\(\)/i.test(line)) {
            // This is a standard API method call on an object - likely complete implementation
            // Examples: controller.abort(), stream.close(), connection.disconnect()
            continue
          }

          // Special handling for Zod schema patterns - check for context indicating incompleteness
          const isZodSchemaPattern = /z\.(?:string|number|boolean|object)/i.test(line)
          if (isZodSchemaPattern) {
            // For Zod schemas, require incomplete indicator in same line or next line
            const zodHasIncompleteIndicator = /\b(TODO|FIXME|not implemented|incomplete|add validation|needs validation|stub|placeholder|add default|needs default|add properties|needs properties)\b/i.test(line)

            // Check next line if current line doesn't have indicator
            let nextLineHasIndicator = false
            if (!zodHasIncompleteIndicator && index < lines.length - 1) {
              const nextLine = lines[index + 1].trim()
              nextLineHasIndicator = /^\s*(?:\/\/|\/\*).*\b(TODO|FIXME|not implemented|incomplete|add validation|needs validation|stub|placeholder|add default|needs default|add properties|needs properties)\b/i.test(nextLine)
            }

            // Skip if no incomplete indicator found (valid schema)
            if (!zodHasIncompleteIndicator && !nextLineHasIndicator) {
              continue
            }

            // Also check if schema has validation methods (min, max, int, etc.) - these are complete
            const hasValidation = /\.(?:min|max|int|positive|negative|nonnegative|nonpositive|finite|safe|multipleOf|refine|transform|pipe|or|and|union|intersection|default|optional|nullable)\s*\(/i.test(line)
            if (hasValidation && !zodHasIncompleteIndicator && !nextLineHasIndicator) {
              continue
            }
          }

          const todoItem = addGitInfoToTodoItem({
            file,
            line: lineNumber,
            type: "INCOMPLETE_IMPLEMENTATION",
            text: trimmedLine,
            priority: categorizeTodo(trimmedLine, "INCOMPLETE", "HIGH"),
            category: "incomplete",
            source: "incomplete_implementation"
          }, file, lineNumber)
          todos.incomplete.push(todoItem)
          todos.byCategory.incomplete.push(todoItem)
          trackFileWithIssue(file)

          switch (todoItem.priority) {
            case 1:
              todos.critical.push(todoItem)
              break
            case 2:
              todos.high.push(todoItem)
              break
            case 3:
              todos.medium.push(todoItem)
              break
            case 4:
              todos.low.push(todoItem)
              break
          }
          matched = true
          break // Only match first pattern
        }
      }
      }

      if (matched) return // Skip other checks if incomplete pattern found

      // 4b. Check for code patterns (functions that always return empty/null - no comments needed)
      // These are symptomatic of lazy coding/stubs even without comments
      const trimmedLineForCode = trimmedLine.replace(/\s+/g, ' ') // Normalize whitespace

      // Functions that always return empty array (no comment needed - code pattern)
      if (/function\s+\w+(?:Data|List|Items|Results|Records|Users)\w*\s*\([^)]*\)\s*\{[^}]*return\s+\[\]\s*;?\s*\}/gi.test(trimmedLineForCode)) {
        const todoItem = addGitInfoToTodoItem({
          file,
          line: lineNumber,
          type: "EMPTY_RETURN_PATTERN",
          text: trimmedLine,
          priority: categorizeTodo(trimmedLine, "EMPTY_RETURN", "HIGH"),
          category: "incomplete",
          source: "code_pattern"
        }, file, lineNumber)
        todos.incomplete.push(todoItem)
        todos.byCategory.incomplete.push(todoItem)
          trackIssueItem(todoItem)
        if (!filesWithIssues.has(file)) filesWithIssues.add(file)
        matched = true
      }

      // Functions that always return empty object
      if (/function\s+\w+(?:Data|Result|Response|Object|Config)\w*\s*\([^)]*\)\s*\{[^}]*return\s+\{\}\s*;?\s*\}/gi.test(trimmedLineForCode)) {
        const todoItem = addGitInfoToTodoItem({
          file,
          line: lineNumber,
          type: "EMPTY_RETURN_PATTERN",
          text: trimmedLine,
          priority: categorizeTodo(trimmedLine, "EMPTY_RETURN", "HIGH"),
          category: "incomplete",
          source: "code_pattern"
        }, file, lineNumber)
        todos.incomplete.push(todoItem)
        todos.byCategory.incomplete.push(todoItem)
          trackIssueItem(todoItem)
        if (!filesWithIssues.has(file)) filesWithIssues.add(file)
        matched = true
      }

      // Async functions that immediately resolve (no-op async)
      if (/async\s+function\s+\w+\s*\([^)]*\)\s*\{[^}]*return\s+Promise\.resolve/gi.test(trimmedLineForCode)) {
        const todoItem = addGitInfoToTodoItem({
          file,
          line: lineNumber,
          type: "NO_OP_ASYNC",
          text: trimmedLine,
          priority: categorizeTodo(trimmedLine, "NO_OP_ASYNC", "HIGH"),
          category: "incomplete",
          source: "code_pattern"
        }, file, lineNumber)
        todos.incomplete.push(todoItem)
        todos.byCategory.incomplete.push(todoItem)
          trackIssueItem(todoItem)
        if (!filesWithIssues.has(file)) filesWithIssues.add(file)
        matched = true
      }

      // Validation functions that always return true/false (no validation logic) - JavaScript/TypeScript
      if (/function\s+(?:validate|check|verify|isValid|canAccess|hasPermission)\w*\s*\([^)]*\)\s*\{[^}]*return\s+(?:true|false)\s*;?\s*\}/gi.test(trimmedLineForCode)) {
        const todoItem = addGitInfoToTodoItem({
          file,
          line: lineNumber,
          type: "ALWAYS_RETURNS_BOOLEAN",
          text: trimmedLine,
          priority: categorizeTodo(trimmedLine, "ALWAYS_RETURNS", "HIGH"),
          category: "incomplete",
          source: "code_pattern"
        }, file, lineNumber)
        todos.incomplete.push(todoItem)
        todos.byCategory.incomplete.push(todoItem)
          trackIssueItem(todoItem)
        if (!filesWithIssues.has(file)) filesWithIssues.add(file)
        matched = true
      }

      // Python - Functions that always return empty list/dict/None (check return line + previous line for function def)
      const prevLineTrimmed = index > 0 ? lines[index - 1].trim() : ''
      if (/^\s*return\s+\[\]\s*$/.test(trimmedLine) && /^def\s+\w+(?:Data|List|Items|Results|Records|Users|Items)\w*\s*\(/.test(prevLineTrimmed)) {
        const todoItem = addGitInfoToTodoItem({
          file,
          line: lineNumber,
          type: "EMPTY_RETURN_PATTERN",
          text: `${prevLine}\n${trimmedLine}`,
          priority: categorizeTodo(trimmedLine, "EMPTY_RETURN", "HIGH"),
          category: "incomplete",
          source: "code_pattern"
        }, file, lineNumber)
        todos.incomplete.push(todoItem)
        todos.byCategory.incomplete.push(todoItem)
          trackIssueItem(todoItem)
        if (!filesWithIssues.has(file)) filesWithIssues.add(file)
        matched = true
      }
      if (/^\s*return\s+\{\}\s*$/.test(trimmedLine) && /^def\s+\w+(?:Data|Result|Response|Object|Config|Settings)\w*\s*\(/.test(prevLine)) {
        const todoItem = addGitInfoToTodoItem({
          file,
          line: lineNumber,
          type: "EMPTY_RETURN_PATTERN",
          text: `${prevLine}\n${trimmedLine}`,
          priority: categorizeTodo(trimmedLine, "EMPTY_RETURN", "HIGH"),
          category: "incomplete",
          source: "code_pattern"
        }, file, lineNumber)
        todos.incomplete.push(todoItem)
        todos.byCategory.incomplete.push(todoItem)
          trackIssueItem(todoItem)
        if (!filesWithIssues.has(file)) filesWithIssues.add(file)
        matched = true
      }
      if (/^\s*return\s+None\s*$/.test(trimmedLine) && /^def\s+\w+(?:Data|Result|Value|Item|User)\w*\s*\(/.test(prevLine)) {
        const todoItem = addGitInfoToTodoItem({
          file,
          line: lineNumber,
          type: "EMPTY_RETURN_PATTERN",
          text: `${prevLine}\n${trimmedLine}`,
          priority: categorizeTodo(trimmedLine, "EMPTY_RETURN", "HIGH"),
          category: "incomplete",
          source: "code_pattern"
        }, file, lineNumber)
        todos.incomplete.push(todoItem)
        todos.byCategory.incomplete.push(todoItem)
          trackIssueItem(todoItem)
        if (!filesWithIssues.has(file)) filesWithIssues.add(file)
        matched = true
      }

      // Python - Validation functions that always return True/False
      if (/^\s*return\s+(?:True|False)\s*$/.test(trimmedLine) && /^def\s+(?:validate|check|verify|is_valid|can_access|has_permission)\w*\s*\(/.test(prevLine)) {
        const todoItem = addGitInfoToTodoItem({
          file,
          line: lineNumber,
          type: "ALWAYS_RETURNS_BOOLEAN",
          text: `${prevLine}\n${trimmedLine}`,
          priority: categorizeTodo(trimmedLine, "ALWAYS_RETURNS", "HIGH"),
          category: "incomplete",
          source: "code_pattern"
        }, file, lineNumber)
        todos.incomplete.push(todoItem)
        todos.byCategory.incomplete.push(todoItem)
          trackIssueItem(todoItem)
        if (!filesWithIssues.has(file)) filesWithIssues.add(file)
        matched = true
      }

      // Python - Empty function bodies (pass or return input/data)
      if ((/^\s*pass\s*$/.test(trimmedLine) || /^\s*return\s+(?:input|data|True|False|None|0|''|\[\]|\{\})\s*$/.test(trimmedLine)) && /^def\s+\w+(?:Data|Input|User|Value|Result|Process|Calculate|Transform|Compute)\w*\s*\(/.test(prevLine)) {
        const todoItem = addGitInfoToTodoItem({
          file,
          line: lineNumber,
          type: "EMPTY_FUNCTION_BODY",
          text: `${prevLine}\n${trimmedLine}`,
          priority: categorizeTodo(trimmedLine, "EMPTY_FUNCTION", "HIGH"),
          category: "incomplete",
          source: "code_pattern"
        }, file, lineNumber)
        todos.incomplete.push(todoItem)
        todos.byCategory.incomplete.push(todoItem)
          trackIssueItem(todoItem)
        if (!filesWithIssues.has(file)) filesWithIssues.add(file)
        matched = true
      }

      if (matched) return // Skip other checks if code pattern found

      // 5a. Check for misuse of todo-tracker exclusions (if --check-exclusions flag is set)
      if (checkExclusions) {
        // Detect suspicious exclusion usage patterns
        const exclusionMisusePatterns = [
          // Exclusion without proper reason/documentation
          { regex: /\/\/\s*todo-tracker-disable-(?:next-line|line)(?!\s*:)/i, type: "EXCLUSION_WITHOUT_REASON", severity: "HIGH" },
          // Multiple exclusions in quick succession (agents bypassing multiple issues)
          { regex: /\/\/\s*todo-tracker-disable-(?:next-line|line)/i, type: "MULTIPLE_EXCLUSIONS", severity: "CRITICAL" },
          // Exclusion of critical patterns (blockers) - suspicious
          { regex: /\/\/\s*todo-tracker-disable-(?:next-line|line):\s*(COMMENTED_OUT_CODE|FOR_NOW|IN_PRODUCTION)/i, type: "EXCLUSION_OF_BLOCKER", severity: "CRITICAL" },
          // Exclusion file entries without reasons
          { regex: /^[^#].*:.*:.*:(?!.*[a-zA-Z])/i, type: "EXCLUSION_FILE_WITHOUT_REASON", severity: "HIGH" },
        ]

        // Check if this line has exclusion and previous line also had exclusion (multiple exclusions)
        if (index > 0) {
          const prevLine = lines[index - 1]
          const currentHasExclusion = /\/\/\s*todo-tracker-disable-(?:next-line|line)/i.test(line)
          const prevHasExclusion = /\/\/\s*todo-tracker-disable-(?:next-line|line)/i.test(prevLine)

          if (currentHasExclusion && prevHasExclusion) {
            const todoItem = addGitInfoToTodoItem({
              file,
              line: lineNumber,
              type: "MULTIPLE_EXCLUSIONS",
              text: trimmedLine,
              priority: 1, // Blocker - agents bypassing multiple issues
              category: "deceptive",
              severity: "CRITICAL",
              source: "exclusion_misuse"
            }, file, lineNumber)
            todos.deceptive.push(todoItem)
            todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
            todos.critical.push(todoItem)
            matched = true
          }
        }

        // Check for exclusion without reason
        if (/\/\/\s*todo-tracker-disable-(?:next-line|line)(?!\s*:)/i.test(line)) {
          const todoItem = addGitInfoToTodoItem({
            file,
            line: lineNumber,
            type: "EXCLUSION_WITHOUT_REASON",
            text: trimmedLine,
            priority: 2, // Critical
            category: "deceptive",
            severity: "HIGH",
            source: "exclusion_misuse"
          }, file, lineNumber)
          todos.deceptive.push(todoItem)
          todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
          todos.critical.push(todoItem)
          matched = true
        }

        // Check for exclusion of blocker patterns
        if (/\/\/\s*todo-tracker-disable-(?:next-line|line):\s*(COMMENTED_OUT_CODE|FOR_NOW|IN_PRODUCTION)/i.test(line)) {
          const todoItem = addGitInfoToTodoItem({
            file,
            line: lineNumber,
            type: "EXCLUSION_OF_BLOCKER",
            text: trimmedLine,
            priority: 1, // Blocker - excluding blockers defeats the purpose
            category: "deceptive",
            severity: "CRITICAL",
            source: "exclusion_misuse"
          }, file, lineNumber)
          todos.deceptive.push(todoItem)
          todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
          todos.critical.push(todoItem)
          matched = true
        }
      }

      // 5b. Check for lazy config patterns (if --configs flag is set or --all)
      if (includeConfigs) {
        // ESLint disable comments
        if (/eslint-disable(?:-next-line|-line)?/i.test(line)) {
          const todoItem = addGitInfoToTodoItem({
            file,
            line: lineNumber,
            type: "ESLINT_DISABLE",
            text: trimmedLine,
            priority: categorizeTodo(trimmedLine, "ESLINT_DISABLE", "HIGH"),
            category: "technical_debt",
            severity: "HIGH",
            source: "lazy_config"
          }, file, lineNumber)
          todos.temporary.push(todoItem)
          todos.byCategory.technical_debt.push(todoItem)
          trackIssueItem(todoItem)
          todos.critical.push(todoItem)
          matched = true
        }

        // TypeScript nocheck comments
        if (/@ts-nocheck|@ts-ignore|@ts-expect-error/i.test(line)) {
          const todoItem = addGitInfoToTodoItem({
            file,
            line: lineNumber,
            type: "TS_NOCHECK",
            text: trimmedLine,
            priority: categorizeTodo(trimmedLine, "TS_NOCHECK", "CRITICAL"),
            category: "technical_debt",
            severity: "CRITICAL",
            source: "lazy_config"
          }, file, lineNumber)
          todos.temporary.push(todoItem)
          todos.byCategory.technical_debt.push(todoItem)
          trackIssueItem(todoItem)
          todos.critical.push(todoItem)
          matched = true
        }
      }

      if (matched) return // Skip other checks if exclusion misuse or lazy config found

      // 5. Check for commented out code patterns (TOP BLOCKER)
      // Only flag actual executable code, not documentation
      // CONTEXT-AWARE: Use context window to distinguish descriptive comments from commented-out code
      const context = analyzeContextWindow(lines, index, 3)

      for (const pattern of commentedCodePatterns) {
        if (pattern.test(line) && !isDocumentationComment(line)) {
          // Check if COMMENTED_OUT_CODE is excluded
          if (isPatternExcluded("COMMENTED_OUT_CODE")) continue

          // CONTEXT-AWARE CHECK: Skip if this is a descriptive comment (followed by active code)
          // Descriptive comments like "// Delete duplicates" are NOT commented-out code
          if (context.isDescriptiveComment) {
            // This is a descriptive comment explaining code below, not commented-out code
            continue
          }

          // Only flag if comment has code-like syntax AND no active code follows
          // This indicates actual commented-out code, not a descriptive comment
          if (!context.hasCodeLikeSyntax && context.hasActiveCodeAfter) {
            // Descriptive comment, not commented-out code
            continue
          }

          // Calculate confidence score
          const confidence = calculateConfidenceScore(line, context, "COMMENTED_OUT_CODE")

          // Only flag if confidence is high enough (>= 5)
          if (confidence < 5) {
            continue
          }

          const todoItem = addGitInfoToTodoItem({
            file,
            line: lineNumber,
            type: "COMMENTED_OUT_CODE",
            text: trimmedLine,
            priority: 1, // Always blocker priority for commented code
            category: "commented_code",
            source: "commented_code",
            confidence: confidence // Add confidence score for reporting
          }, file, lineNumber)
          todos.commented_code.push(todoItem)
          todos.byCategory.commented_code.push(todoItem)
          trackIssueItem(todoItem)
          filesWithIssues.add(file)
          todos.critical.push(todoItem) // Add to critical since it's a blocker

          matched = true
          break // Only match first pattern
        }
      }
    })

    if (!filesWithIssues.has(file)) {
      setCleanFileCache(file, scanCacheContext)
    }
  })
  log(`✅ Processed ${processedCount} files (${filesWithIssues.size} with issues, ${processedCount - filesWithIssues.size} clean)`)
  if (cleanCacheHits > 0) {
    log(`⚡ Clean file cache: ${cleanCacheHits} files skipped`)
  }
  if (parser.available && astParsed > 0) {
    log(`📦 AST Parsing: ${astParsed} files parsed (${cacheHits} from cache, ${cacheMisses} new)`)
  }

  // Scan config files for lazy patterns (if --configs or --all flag is set)
  if (includeConfigs) {
    scanConfigFilesForLazyPatterns(rootDir, codeFiles)
  }

  // Check exclusion files and configs for misuse (if --check-exclusions flag is set)
  if (checkExclusions) {
    checkExclusionFileMisuse(rootDir)
  }
}

// Scan config files for lazy patterns (simplified ESLint/tsconfig)
// Scan config files for lazy patterns (disabled checks, loose settings, etc.)
// @param {string} rootDir - Root directory of project
// @param {Array} codeFiles - Array of code file paths
function scanConfigFilesForLazyPatterns(rootDir, codeFiles) {
  log(`🔍 Scanning config files for lazy patterns...`)

  // Find ESLint config files
  const eslintConfigFiles = codeFiles.filter(file =>
    /\.eslintrc(?:\.(js|json|yaml|yml))?$|eslint\.config\.(js|mjs|cjs)$/i.test(file)
  )

  // Find tsconfig files
  const tsconfigFiles = codeFiles.filter(file =>
    /tsconfig(?:\.\w+)?\.json$/i.test(file)
  )

  // Scan ESLint configs
  eslintConfigFiles.forEach(file => {
    try {
      const content = fs.readFileSync(file, 'utf8')
      let config = null

      // Try to parse JSON
      if (file.endsWith('.json')) {
        try {
          config = JSON.parse(content)
        } catch (e) {
          // Not valid JSON, might be JS
        }
      }

      // Try to require JS config
      if (!config && (file.endsWith('.js') || file.endsWith('.mjs') || file.endsWith('.cjs'))) {
        try {
          delete require.cache[require.resolve(file)]
          config = require(file)
        } catch (e) {
          // Can't require
        }
      }

      // Check for lazy patterns
      if (config) {
        // Check for disabled rules (lazy coding)
        if (config.rules && typeof config.rules === 'object') {
          const disabledRules = Object.entries(config.rules).filter(([rule, value]) =>
            value === 'off' || value === 0 || (Array.isArray(value) && value[0] === 'off')
          )

          if (disabledRules.length > 0) {
            const todoItem = {
              file,
              line: 1,
              type: "ESLINT_DISABLED_RULES",
              text: `ESLint config has ${disabledRules.length} disabled rule(s): ${disabledRules.slice(0, 5).map(([r]) => r).join(', ')}${disabledRules.length > 5 ? '...' : ''}`,
              priority: 2, // Critical
              category: "technical_debt",
              severity: "HIGH",
              source: "lazy_config"
            }
            todos.temporary.push(todoItem)
            todos.byCategory.technical_debt.push(todoItem)
          trackIssueItem(todoItem)
            todos.critical.push(todoItem)
          }
        }

        // Check for non-strict parser options
        if (config.parserOptions) {
          const hasLooseSettings =
            (config.parserOptions.ecmaVersion && config.parserOptions.ecmaVersion < 2020) ||
            (config.parserOptions.sourceType === 'script') ||
            (config.parserOptions.allowReserved === true)

          if (hasLooseSettings) {
            const todoItem = {
              file,
              line: 1,
              type: "ESLINT_LOOSE_PARSER_OPTIONS",
              text: "ESLint config has loose/non-strict parser options",
              priority: 3, // Major
              category: "technical_debt",
              severity: "MEDIUM",
              source: "lazy_config"
            }
            todos.temporary.push(todoItem)
            todos.byCategory.technical_debt.push(todoItem)
          trackIssueItem(todoItem)
            todos.major.push(todoItem)
          }
        }
      }

      // Check content for lazy patterns even if not parseable
      const lines = content.split('\n')
      lines.forEach((line, index) => {
        // Check for disabled rules in comments or strings
        if (/"off"|'off'|0\s*,/i.test(line) && /rules/i.test(line)) {
          const todoItem = {
            file,
            line: index + 1,
            type: "ESLINT_DISABLED_RULE_IN_CONFIG",
            text: line.trim(),
            priority: 2, // Critical
            category: "technical_debt",
            severity: "HIGH",
            source: "lazy_config"
          }
          todos.temporary.push(todoItem)
          todos.byCategory.technical_debt.push(todoItem)
          trackIssueItem(todoItem)
          todos.critical.push(todoItem)
        }
      })
    } catch (error) {
      // Skip files that can't be read
    }
  })

  // Scan tsconfig files
  tsconfigFiles.forEach(file => {
    try {
      const content = fs.readFileSync(file, 'utf8')
      const config = JSON.parse(content)

      // Check for non-strict compiler options
      if (config.compilerOptions) {
        const looseSettings = []

        // Check for non-strict settings
        if (config.compilerOptions.strict === false) {
          looseSettings.push('strict: false')
        }
        if (config.compilerOptions.noImplicitAny === false) {
          looseSettings.push('noImplicitAny: false')
        }
        if (config.compilerOptions.strictNullChecks === false) {
          looseSettings.push('strictNullChecks: false')
        }
        if (config.compilerOptions.strictFunctionTypes === false) {
          looseSettings.push('strictFunctionTypes: false')
        }
        if (config.compilerOptions.strictPropertyInitialization === false) {
          looseSettings.push('strictPropertyInitialization: false')
        }
        if (config.compilerOptions.noImplicitReturns === false) {
          looseSettings.push('noImplicitReturns: false')
        }
        if (config.compilerOptions.noUnusedLocals === false) {
          looseSettings.push('noUnusedLocals: false')
        }
        if (config.compilerOptions.noUnusedParameters === false) {
          looseSettings.push('noUnusedParameters: false')
        }
        if (config.compilerOptions.noImplicitThis === false) {
          looseSettings.push('noImplicitThis: false')
        }
        if (config.compilerOptions.alwaysStrict === false) {
          looseSettings.push('alwaysStrict: false')
        }
        if (config.compilerOptions.skipLibCheck === true) {
          looseSettings.push('skipLibCheck: true (lazy - skips type checking)')
        }

        if (looseSettings.length > 0) {
          const todoItem = {
            file,
            line: 1,
            type: "TSCONFIG_NON_STRICT",
            text: `tsconfig has non-strict settings: ${looseSettings.join(', ')}`,
            priority: config.compilerOptions.strict === false ? 1 : 2, // Blocker if strict: false, critical otherwise
            category: "technical_debt",
            severity: config.compilerOptions.strict === false ? "CRITICAL" : "HIGH",
            source: "lazy_config"
          }
          todos.temporary.push(todoItem)
          todos.byCategory.technical_debt.push(todoItem)
          trackIssueItem(todoItem)
          if (config.compilerOptions.strict === false) {
            todos.critical.push(todoItem)
          } else {
            todos.critical.push(todoItem)
          }
        }
      }
    } catch (error) {
      // Skip files that can't be parsed
    }
  })
}

// Check exclusion file for misuse
// Check for misuse of exclusion files (exclusions without reasons, blocker patterns, etc.)
// @param {string} rootDir - Root directory of project
function checkExclusionFileMisuse(rootDir) {
  log(`🔍 Checking exclusion files for misuse...`)

  const exclusionFile = path.join(rootDir, '.todo-tracker.exclude')
  const exclusionFileJson = path.join(rootDir, '.todo-tracker.exclusions.json')
  const configFile = path.join(rootDir, configPath)

  // Track exclusion statistics
  let totalExclusions = 0
  let exclusionsWithoutReason = 0
  let blockerExclusions = 0
  let broadExclusions = 0

  // Check simple exclusion file
  if (fs.existsSync(exclusionFile)) {
    try {
      const content = fs.readFileSync(exclusionFile, 'utf8')
      const lines = content.split('\n')

      lines.forEach((line, index) => {
        const trimmed = line.trim()
        if (!trimmed || trimmed.startsWith('#')) return

        totalExclusions++

        // Check for exclusion without reason (format: file:line:pattern:reason)
        const parts = trimmed.split(':')
        if (parts.length >= 3) {
          const filePattern = parts[0].trim()
          const linePattern = parts[1].trim()
          const patternType = parts[2].trim()
          const reason = parts.slice(3).join(':').trim()

          // Check for broad file patterns (excludes too much)
          if (filePattern === '**' || filePattern === '**/*' || filePattern === '*') {
            broadExclusions++
            const todoItem = {
              file: exclusionFile,
              line: index + 1,
              type: "BROAD_EXCLUSION_PATTERN",
              text: trimmed,
              priority: 1, // Blocker - too broad
              category: "deceptive",
              severity: "CRITICAL",
              source: "exclusion_misuse"
            }
            todos.deceptive.push(todoItem)
            todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
            todos.critical.push(todoItem)
          }

          // Check for file-level exclusion (excludes entire file)
          if (linePattern === '*' && !filePattern.includes('test') && !filePattern.includes('spec')) {
            broadExclusions++
            const todoItem = {
              file: exclusionFile,
              line: index + 1,
              type: "FILE_LEVEL_EXCLUSION",
              text: trimmed,
              priority: 2, // Critical - excludes entire file
              category: "deceptive",
              severity: "HIGH",
              source: "exclusion_misuse"
            }
            todos.deceptive.push(todoItem)
            todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
            todos.critical.push(todoItem)
          }

          // No reason or very short reason (likely lazy exclusion)
          if (!reason || reason.length < 10) {
            exclusionsWithoutReason++
            const todoItem = {
              file: exclusionFile,
              line: index + 1,
              type: "EXCLUSION_FILE_WITHOUT_REASON",
              text: trimmed,
              priority: 2, // Critical
              category: "deceptive",
              severity: "HIGH",
              source: "exclusion_misuse"
            }
            todos.deceptive.push(todoItem)
            todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
            todos.critical.push(todoItem)
          }

          // Check for exclusion of blocker patterns
          const blockerPatterns = ['COMMENTED_OUT_CODE', 'FOR_NOW', 'IN_PRODUCTION', 'SILENT_FALLBACK', 'EMPTY_ERROR_HANDLER', 'MOCK_IN_PRODUCTION']
          if (blockerPatterns.includes(patternType)) {
            blockerExclusions++
            const todoItem = {
              file: exclusionFile,
              line: index + 1,
              type: "EXCLUSION_OF_BLOCKER_IN_FILE",
              text: trimmed,
              priority: 1, // Blocker
              category: "deceptive",
              severity: "CRITICAL",
              source: "exclusion_misuse"
            }
            todos.deceptive.push(todoItem)
            todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
            todos.critical.push(todoItem)
          }

          // Check for generic/vague reasons
          const vagueReasons = ['ok', 'fine', 'works', 'ignore', 'skip', 'known', 'accepted', 'temporary']
          if (vagueReasons.some(v => reason.toLowerCase().includes(v)) && reason.length < 30) {
            const todoItem = {
              file: exclusionFile,
              line: index + 1,
              type: "VAGUE_EXCLUSION_REASON",
              text: trimmed,
              priority: 3, // High
              category: "deceptive",
              severity: "MEDIUM",
              source: "exclusion_misuse"
            }
            todos.deceptive.push(todoItem)
            todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
            todos.high.push(todoItem)
          }
        }
      })
    } catch (error) {
      warn(`⚠️  Failed to check exclusion file ${exclusionFile}: ${error.message}`)
    }
  }

  // Check JSON exclusion file
  if (fs.existsSync(exclusionFileJson)) {
    try {
      const exclusionData = JSON.parse(fs.readFileSync(exclusionFileJson, 'utf8'))

      if (exclusionData.patterns) {
        exclusionData.patterns.forEach((exclusion, index) => {
          totalExclusions++
          const patternType = exclusion.pattern || exclusion.type
          const reason = exclusion.reason || ''
          const filePattern = exclusion.file || exclusion.files || ''

          // Check for broad file patterns
          if (filePattern === '**' || filePattern === '**/*' || filePattern === '*') {
            broadExclusions++
            const todoItem = {
              file: exclusionFileJson,
              line: index + 1,
              type: "BROAD_EXCLUSION_PATTERN",
              text: JSON.stringify(exclusion),
              priority: 1, // Blocker
              category: "deceptive",
              severity: "CRITICAL",
              source: "exclusion_misuse"
            }
            todos.deceptive.push(todoItem)
            todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
            todos.critical.push(todoItem)
          }

          // Check for exclusion without reason
          if (!reason || reason.length < 10) {
            exclusionsWithoutReason++
            const todoItem = {
              file: exclusionFileJson,
              line: index + 1,
              type: "EXCLUSION_FILE_WITHOUT_REASON",
              text: JSON.stringify(exclusion),
              priority: 2, // Critical
              category: "deceptive",
              severity: "HIGH",
              source: "exclusion_misuse"
            }
            todos.deceptive.push(todoItem)
            todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
            todos.critical.push(todoItem)
          }

          // Check for exclusion of blocker patterns
          const blockerPatterns = ['COMMENTED_OUT_CODE', 'FOR_NOW', 'IN_PRODUCTION', 'SILENT_FALLBACK', 'EMPTY_ERROR_HANDLER', 'MOCK_IN_PRODUCTION']
          if (blockerPatterns.includes(patternType)) {
            blockerExclusions++
            const todoItem = {
              file: exclusionFileJson,
              line: index + 1,
              type: "EXCLUSION_OF_BLOCKER_IN_FILE",
              text: JSON.stringify(exclusion),
              priority: 1, // Blocker
              category: "deceptive",
              severity: "CRITICAL",
              source: "exclusion_misuse"
            }
            todos.deceptive.push(todoItem)
            todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
            todos.critical.push(todoItem)
          }
        })
      }
    } catch (error) {
      warn(`⚠️  Failed to check JSON exclusion file ${exclusionFileJson}: ${error.message}`)
    }
  }

  // Check config file for pattern exclusions
  if (checkExclusions && fs.existsSync(configFile)) {
    try {
      const configContent = fs.readFileSync(configFile, 'utf8')
      // Check if config has patternExclusions
      if (config && config.patternExclusions && Array.isArray(config.patternExclusions)) {
        config.patternExclusions.forEach((exclusion, index) => {
          totalExclusions++
          const reason = exclusion.reason || ''
          const filePattern = exclusion.file || exclusion.files || ''

          // Check for broad patterns
          if (filePattern === '**' || filePattern === '**/*' || filePattern === '*') {
            broadExclusions++
            const todoItem = {
              file: configFile,
              line: index + 1,
              type: "BROAD_EXCLUSION_IN_CONFIG",
              text: JSON.stringify(exclusion),
              priority: 1, // Blocker
              category: "deceptive",
              severity: "CRITICAL",
              source: "exclusion_misuse"
            }
            todos.deceptive.push(todoItem)
            todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
            todos.critical.push(todoItem)
          }

          // Check for exclusion without reason
          if (!reason || reason.length < 10) {
            exclusionsWithoutReason++
            const todoItem = {
              file: configFile,
              line: index + 1,
              type: "CONFIG_EXCLUSION_WITHOUT_REASON",
              text: JSON.stringify(exclusion),
              priority: 2, // Critical
              category: "deceptive",
              severity: "HIGH",
              source: "exclusion_misuse"
            }
            todos.deceptive.push(todoItem)
            todos.byCategory.deceptive.push(todoItem)
          trackIssueItem(todoItem)
            todos.critical.push(todoItem)
          }
        })
      }
    } catch (error) {
      // Config might not be JSON, skip
    }
  }

  if (totalExclusions > 0) {
    log(`📊 Exclusion Statistics: ${totalExclusions} total, ${exclusionsWithoutReason} without reason, ${blockerExclusions} blocker patterns, ${broadExclusions} broad patterns`)
  }
}

// Run comprehensive analysis
scanCodeComprehensive()

const scanDuration = Date.now() - scanStartTime
log(`⏱️  Scan completed in ${(scanDuration / 1000).toFixed(2)} seconds`)

// Transfer items from todos to analysis.byPriority for reporting
log("🔄 Transferring items to priority buckets...")
// Priority mapping: 1=blocker, 2=critical, 3=high→major, 4=medium→minor
analysis.byPriority.blocker = [...todos.critical, ...todos.high, ...todos.medium, ...todos.low].filter(item => item.priority === 1)
analysis.byPriority.critical = [...todos.critical, ...todos.high, ...todos.medium, ...todos.low].filter(item => item.priority === 2)
analysis.byPriority.major = [...todos.critical, ...todos.high, ...todos.medium, ...todos.low].filter(item => item.priority === 3)
analysis.byPriority.minor = [...todos.critical, ...todos.high, ...todos.medium, ...todos.low].filter(item => item.priority === 4)

// LEARNING FUNCTIONS (from profitpilot version)
// Learn from analysis results to improve pattern detection
// Tracks false positives and real issues for pattern improvement
function learnFromAnalysis() {
  log("🧠 Learning from analysis results...")

  // Track issue mix over time so future detector changes can be compared
  // against actual tracker output instead of stale side-channel counters.

  const currentIssues = [
    ...todos.explicit,
    ...todos.deceptive,
    ...todos.temporary,
    ...todos.incomplete,
    ...todos.commented_code,
  ]
  const totalIssues = currentIssues.length
  const taskIssues = todos.explicit.length + todos.deceptive.length
  const learningRate = totalIssues > 0 ? (taskIssues / totalIssues * 100).toFixed(1) : 0

  learningState.analysisHistory.push({
    timestamp: new Date().toISOString(),
    totalIssues: totalIssues,
    tasksFound: taskIssues,
    debugFound: todos.debugging.length,
    incompleteFound: todos.incomplete.length,
    scanDuration: scanDuration,
    learningRate: learningRate
  })

  log(`  - Analysis stored for future pattern improvement`)
  log(`  - Current learning rate: ${learningRate}% actionable tasks`)
}

// Check for potentially missed critical issues (security, auth, etc.)
// Returns array of potentially missed issues
function checkForMissedCriticalIssues() {
  log("🔍 Checking for potentially missed critical issues...")

  const potentiallyMissed = []

  // Check for patterns that might indicate critical issues
  const criticalPatterns = [
    'security', 'vulnerability', 'authentication', 'authorization',
    'password', 'token', 'secret', 'credential',
    'sql injection', 'xss', 'csrf',
    'error handling', 'exception', 'throw new error',
    'not implemented', 'todo implement', 'fixme implement',
    'broken', 'failing',
    'memory leak', 'infinite loop',
    'data loss', 'corruption', 'inconsistency',
  ]

  // Check all found issues for critical patterns that might have been missed
  const allIssues = [
    ...todos.explicit,
    ...todos.deceptive,
    ...todos.temporary,
    ...todos.incomplete,
    ...todos.commented_code,
  ]

  for (const issue of allIssues) {
    const content = issue.text.toLowerCase()

    for (const pattern of criticalPatterns) {
      if (content.includes(pattern) && issue.priority !== 1) {
        const severity = calculateSeverity(pattern, content)
        if (severity === 'low') continue
        potentiallyMissed.push({
          issue: issue,
          pattern: pattern,
          severity,
          reason: `Contains critical pattern: ${pattern}`,
        })
      }
    }
  }

  log(`  - Potentially missed critical issues: ${potentiallyMissed.length}`)

  if (potentiallyMissed.length > 0) {
    log("\n⚠️  POTENTIALLY MISSED CRITICAL ISSUES:")
    for (const missed of potentiallyMissed.slice(0, 5)) {
      log(`  - ${missed.issue.file}:${missed.issue.line} - ${missed.pattern} (${missed.severity})`)
    }
    if (potentiallyMissed.length > 5) {
      log(`  - ... and ${potentiallyMissed.length - 5} more issues`)
    }
  }

  return potentiallyMissed
}

// Calculate severity level for a pattern match
// Returns severity string: 'CRITICAL', 'HIGH', 'MEDIUM', or 'LOW'
// @param {Object} pattern - Pattern object with type and category
// @param {string} content - Content that matched the pattern
function calculateSeverity(pattern, content) {
  const securityPatterns = ['security', 'vulnerability', 'injection', 'xss', 'csrf']
  const authPatterns = ['authentication', 'authorization', 'password', 'token', 'secret']
  const errorPatterns = ['error handling', 'exception', 'throw new error']

  if (securityPatterns.some(p => pattern.includes(p))) {
    return 'critical'
  }

  if (authPatterns.some(p => pattern.includes(p))) {
    return 'high'
  }

  if (errorPatterns.some(p => pattern.includes(p))) {
    return 'medium'
  }

  return 'low'
}

// LEARN FROM ANALYSIS RESULTS
learnFromAnalysis()

// CHECK FOR POTENTIALLY MISSED CRITICAL ISSUES
const potentiallyMissed = checkForMissedCriticalIssues()

// === DEDUPLICATION FUNCTION ===

// Shared constants for priority and category ordering (used by both deduplicateIssues and generateJSONReport)
const PRIORITY_ORDER = { 1: 0, 2: 1, 3: 2, 4: 3 } // 1 (blocker) > 2 (critical) > 3 (major) > 4 (minor)
const CATEGORY_ORDER = {
  'commented_code': 8,    // Blocks production - type errors
  'security': 7,           // Security vulnerabilities
  'explicit': 6,           // Explicit TODOs - intentional markers
  'temporal': 5,           // Temporary code in production ("for now")
  'incomplete': 4,         // Missing functionality
  'deceptive': 3,          // Deceptive patterns (quality issues)
  'technical_debt': 2,     // Code quality issues
  'temporary': 1           // Temporary code (console.log, etc.)
}

// Shared helper function to deduplicate issues array (used by both deduplicateIssues and generateJSONReport)
// Returns deduplicated array keeping highest priority/category order issues
// @param {Array} issues - Array of issue objects to deduplicate
// @returns {Array} Deduplicated array of issues
function deduplicateIssuesArray(issues) {
  const seen = new Map()
  const deduped = []

  for (const issue of issues) {
    const key = `${issue.file}:${issue.line}`
    const existing = seen.get(key)

    if (!existing) {
      seen.set(key, issue)
      deduped.push(issue)
    } else {
      // Compare and keep the better issue
      const existingPriority = PRIORITY_ORDER[existing.priority] ?? 999
      const currentPriority = PRIORITY_ORDER[issue.priority] ?? 999

      if (currentPriority < existingPriority) {
        // Current has higher priority, replace
        const index = deduped.indexOf(existing)
        if (index !== -1) {
          deduped[index] = issue
          seen.set(key, issue)
        }
      } else if (currentPriority === existingPriority) {
        // Priorities equal, compare by category order
        const existingCategoryOrder = CATEGORY_ORDER[existing.category] ?? 0
        const currentCategoryOrder = CATEGORY_ORDER[issue.category] ?? 0

        if (currentCategoryOrder > existingCategoryOrder) {
          // Current has higher category order, replace
          const index = deduped.indexOf(existing)
          if (index !== -1) {
            deduped[index] = issue
            seen.set(key, issue)
          }
        }
      }
    }
  }

  return deduped
}

// Deduplicate issues by file:line, keeping only the highest priority issue
// When priorities are equal, keeps the issue with higher category order
// Uses shared deduplication helper function for consistency
// Deduplicate all issues across all categories
// Removes duplicate issues (same file:line) keeping highest priority/category
function deduplicateIssues() {
  // Collect all issues first
  const allIssuesBefore = [...todos.explicit, ...todos.deceptive, ...todos.temporary, ...todos.incomplete, ...todos.commented_code]

  // Deduplicate across ALL categories (not per category) using shared helper
  // This ensures if the same line has issues from different categories, only the best one is kept
  const allIssuesDeduped = deduplicateIssuesArray(allIssuesBefore)

  // Rebuild category arrays from deduplicated issues
  todos.explicit = allIssuesDeduped.filter(i => i.source === 'explicit_todo' || i.category === 'explicit')
  todos.deceptive = allIssuesDeduped.filter(i => i.source === 'deceptive_language' && ['temporal', 'incomplete', 'deceptive', 'technical_debt'].includes(i.category))
  todos.temporary = allIssuesDeduped.filter(i => i.source === 'temporary_code' || i.source === 'debug_statement' || i.category === 'temporary')
  todos.incomplete = allIssuesDeduped.filter(i => i.source === 'incomplete_implementation' || i.source === 'code_pattern' || i.category === 'incomplete')
  todos.commented_code = allIssuesDeduped.filter(i => i.source === 'commented_code' || i.category === 'commented_code')

  // Rebuild priority buckets
  todos.critical = []
  todos.high = []
  todos.medium = []
  todos.low = []

  allIssuesDeduped.forEach(item => {
    switch (item.priority) {
      case 1: todos.critical.push(item); break
      case 2: todos.high.push(item); break
      case 3: todos.medium.push(item); break
      case 4: todos.low.push(item); break
    }
  })

  // Rebuild category buckets
  todos.byCategory = {
    temporal: allIssuesDeduped.filter(i => i.category === 'temporal'),
    incomplete: allIssuesDeduped.filter(i => i.category === 'incomplete'),
    deceptive: allIssuesDeduped.filter(i => i.category === 'deceptive'),
    technical_debt: allIssuesDeduped.filter(i => i.category === 'technical_debt'),
    explicit: allIssuesDeduped.filter(i => i.category === 'explicit'),
    temporary: allIssuesDeduped.filter(i => i.category === 'temporary'),
    commented_code: allIssuesDeduped.filter(i => i.category === 'commented_code'),
    security: allIssuesDeduped.filter(i => i.category === 'security')
  }

  // Rebuild priority analysis buckets
  analysis.byPriority.blocker = allIssuesDeduped.filter(item => item.priority === 1)
  analysis.byPriority.critical = allIssuesDeduped.filter(item => item.priority === 2)
  analysis.byPriority.major = allIssuesDeduped.filter(item => item.priority === 3)
  analysis.byPriority.minor = allIssuesDeduped.filter(item => item.priority === 4)

  const beforeCount = allIssuesBefore.length
  const afterCount = allIssuesDeduped.length

  if (beforeCount !== afterCount) {
    log(`🔄 Deduplicated issues: ${beforeCount} → ${afterCount} (removed ${beforeCount - afterCount} duplicates)`)
  }
}

// === FILTERING FUNCTIONS ===

// Filter issues by priority and category
// @param {Array} issues - Array of issue objects to filter
// @param {string} priorityFilter - Priority filter ('blocker', 'critical', 'major', 'minor', 'all')
// @param {string} categoryFilter - Category filter (category name or 'all')
// @returns {Array} Filtered array of issues
function filterIssues(issues, priorityFilter, categoryFilter) {
  return issues.filter(issue => {
    // Priority filter
    if (priorityFilter !== 'all') {
      const issuePriority = issue.priority === 1 ? 'blocker' :
                           issue.priority === 2 ? 'critical' :
                           issue.priority === 3 ? 'major' : 'minor'
      if (issuePriority !== priorityFilter) {
        return false
      }
    }

    // Category filter
    if (categoryFilter !== 'all') {
      if (issue.category !== categoryFilter) {
        return false
      }
    }

    if (typeFilter.size > 0 && !typeFilter.has(String(issue.type || '').toUpperCase())) {
      return false
    }

    return true
  })
}

// Apply filters to all issue collections
// Apply priority and category filters to all issue arrays
// Filters todos arrays based on priorityFilter and categoryFilter settings
function applyFilters() {
  if (priorityFilter !== 'all' || categoryFilter !== 'all' || typeFilter.size > 0) {
    todos.explicit = filterIssues(todos.explicit, priorityFilter, categoryFilter)
    todos.deceptive = filterIssues(todos.deceptive, priorityFilter, categoryFilter)
    todos.temporary = filterIssues(todos.temporary, priorityFilter, categoryFilter)
    todos.incomplete = filterIssues(todos.incomplete, priorityFilter, categoryFilter)
    todos.commented_code = filterIssues(todos.commented_code, priorityFilter, categoryFilter)

    // Rebuild priority buckets
    todos.critical = []
    todos.high = []
    todos.medium = []
    todos.low = []

    const allFiltered = [...todos.explicit, ...todos.deceptive, ...todos.temporary, ...todos.incomplete, ...todos.commented_code]
    allFiltered.forEach(item => {
      switch (item.priority) {
        case 1: todos.critical.push(item); break
        case 2: todos.high.push(item); break
        case 3: todos.medium.push(item); break
        case 4: todos.low.push(item); break
      }
    })

    // Rebuild category buckets
    todos.byCategory = {
      temporal: todos.deceptive.filter(i => i.category === 'temporal'),
      incomplete: [...todos.incomplete, ...todos.deceptive.filter(i => i.category === 'incomplete')],
      deceptive: todos.deceptive.filter(i => i.category === 'deceptive'),
      technical_debt: todos.deceptive.filter(i => i.category === 'technical_debt'),
      explicit: todos.explicit,
      temporary: todos.temporary,
      commented_code: todos.commented_code
    }

    // Rebuild priority analysis buckets
    analysis.byPriority.blocker = allFiltered.filter(item => item.priority === 1)
    analysis.byPriority.critical = allFiltered.filter(item => item.priority === 2)
    analysis.byPriority.major = allFiltered.filter(item => item.priority === 3)
    analysis.byPriority.minor = allFiltered.filter(item => item.priority === 4)
  }
}

// === FORMATTER FUNCTIONS ===

// Generate JSON report
// Returns JSON string with all issues, metadata, and summary
function generateJSONReport() {
  // Collect all issues and deduplicate by file:line (in case an issue appears in multiple category arrays)
  const allIssuesRaw = [...todos.explicit, ...todos.deceptive, ...todos.temporary, ...todos.incomplete, ...todos.commented_code]

  // Use shared deduplication helper function
  const allIssues = deduplicateIssuesArray(allIssuesRaw)

  return JSON.stringify({
    metadata: {
      version: TODO_TRACKER_VERSION,
      timestamp: timestamp,
      date: dateOnly,
      time: timeOnly,
      format: 'json'
    },
    summary: {
      total: allIssues.length,
      bySource: {
        explicit: todos.explicit.length,
        deceptive: todos.deceptive.length,
        temporary: todos.temporary.length,
        incomplete: todos.incomplete.length,
        commented_code: todos.commented_code.length
      },
      byPriority: {
        blocker: analysis.byPriority.blocker.length,
        critical: analysis.byPriority.critical.length,
        major: analysis.byPriority.major.length,
        minor: analysis.byPriority.minor.length
      },
      byCategory: {
        temporal: todos.byCategory.temporal.length,
        incomplete: todos.byCategory.incomplete.length,
        deceptive: todos.byCategory.deceptive.length,
        technical_debt: todos.byCategory.technical_debt.length,
        explicit: todos.byCategory.explicit.length,
        temporary: todos.byCategory.temporary.length,
        commented_code: todos.byCategory.commented_code.length
      }
    },
    filters: {
      priority: priorityFilter,
      category: categoryFilter,
      type: [...typeFilter].sort()
    },
    issues: allIssues.map(issue => ({
      file: issue.file,
      line: issue.line,
      type: issue.type,
      text: issue.text,
      priority: issue.priority === 1 ? 'blocker' : issue.priority === 2 ? 'critical' : issue.priority === 3 ? 'major' : 'minor',
      category: issue.category,
      severity: issue.severity || 'MEDIUM',
      source: issue.source,
      guidance: getIssueGuidance(issue.type),
      ...(issue.blame ? { blame: issue.blame } : {}),
      ...(issue.age ? { age: issue.age } : {})
    })),
    blockers: analysis.byPriority.blocker.map(issue => ({
      file: issue.file,
      line: issue.line,
      type: issue.type,
      text: issue.text
    })),
    critical: analysis.byPriority.critical.map(issue => ({
      file: issue.file,
      line: issue.line,
      type: issue.type,
      text: issue.text
    }))
  }, null, 2)
}

// Generate table report (console only)
// Generate HTML report
// Returns HTML string with formatted report including styling and interactive elements
function generateHTMLReport() {
  const allIssues = [...todos.explicit, ...todos.deceptive, ...todos.temporary, ...todos.incomplete, ...todos.commented_code]

  const priorityColors = {
    blocker: '#d32f2f',
    critical: '#f57c00',
    major: '#fbc02d',
    minor: '#388e3c'
  }

  const priorityLabels = {
    blocker: '🚫 Blocker',
    critical: '🚨 Critical',
    major: '⚠️ Major',
    minor: 'ℹ️ Minor'
  }

  function escapeHtml(text) {
    if (!text) return ''
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;')
  }

  const html = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>TODO Tracker Report v${TODO_TRACKER_VERSION} - ${dateOnly} ${timeOnly}</title>
  <style>
    * { margin: 0; padding: 0; box-sizing: border-box; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
      line-height: 1.6;
      color: #333;
      background: #f5f5f5;
      padding: 20px;
    }
    .container {
      max-width: 1200px;
      margin: 0 auto;
      background: white;
      border-radius: 8px;
      box-shadow: 0 2px 8px rgba(0,0,0,0.1);
      padding: 30px;
    }
    h1 {
      color: #2c3e50;
      border-bottom: 3px solid #3498db;
      padding-bottom: 10px;
      margin-bottom: 20px;
    }
    .summary {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 15px;
      margin: 20px 0;
    }
    .summary-card {
      background: #f8f9fa;
      padding: 15px;
      border-radius: 6px;
      border-left: 4px solid #3498db;
    }
    .summary-card h3 {
      font-size: 14px;
      color: #7f8c8d;
      margin-bottom: 5px;
    }
    .summary-card .value {
      font-size: 32px;
      font-weight: bold;
      color: #2c3e50;
    }
    .issue {
      border: 1px solid #e0e0e0;
      border-radius: 6px;
      padding: 15px;
      margin: 15px 0;
      background: #fafafa;
      transition: box-shadow 0.2s;
    }
    .issue:hover {
      box-shadow: 0 2px 8px rgba(0,0,0,0.1);
    }
    .issue-header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      margin-bottom: 10px;
    }
    .issue-file {
      font-family: 'Monaco', 'Courier New', monospace;
      font-size: 14px;
      color: #2c3e50;
      font-weight: 600;
    }
    .issue-priority {
      padding: 4px 12px;
      border-radius: 4px;
      font-size: 12px;
      font-weight: 600;
      color: white;
    }
    .priority-blocker { background: ${priorityColors.blocker}; }
    .priority-critical { background: ${priorityColors.critical}; }
    .priority-major { background: ${priorityColors.major}; }
    .priority-minor { background: ${priorityColors.minor}; }
    .issue-type {
      display: inline-block;
      background: #ecf0f1;
      padding: 2px 8px;
      border-radius: 3px;
      font-size: 11px;
      color: #7f8c8d;
      margin-top: 5px;
    }
    .issue-text {
      background: #fff;
      padding: 10px;
      border-radius: 4px;
      border: 1px solid #e0e0e0;
      font-family: 'Monaco', 'Courier New', monospace;
      font-size: 13px;
      margin-top: 10px;
      white-space: pre-wrap;
      word-break: break-all;
    }
    .issue-guidance {
      margin-top: 10px;
      padding: 10px;
      background: #fff3cd;
      border-left: 3px solid #ffc107;
      border-radius: 4px;
      font-size: 13px;
    }
    .issue-blame {
      margin-top: 10px;
      font-size: 12px;
      color: #7f8c8d;
    }
    .no-issues {
      text-align: center;
      padding: 40px;
      color: #27ae60;
      font-size: 18px;
    }
  </style>
</head>
<body>
  <div class="container">
    <h1>🔍 TODO Tracker Report</h1>
    <p style="color: #7f8c8d; margin-bottom: 20px;">
      <strong>Version:</strong> ${TODO_TRACKER_VERSION}<br>
      <strong>Analysis Date:</strong> ${dateOnly}<br>
      <strong>Analysis Time:</strong> ${timeOnly}<br>
      <strong>Generated:</strong> ${timestamp}<br>
      <strong>Total Issues:</strong> ${allIssues.length}
    </p>

    <div class="summary">
      <div class="summary-card">
        <h3>Blockers</h3>
        <div class="value" style="color: ${priorityColors.blocker}">${analysis.byPriority.blocker.length}</div>
      </div>
      <div class="summary-card">
        <h3>Critical</h3>
        <div class="value" style="color: ${priorityColors.critical}">${analysis.byPriority.critical.length}</div>
      </div>
      <div class="summary-card">
        <h3>Major</h3>
        <div class="value" style="color: ${priorityColors.major}">${analysis.byPriority.major.length}</div>
      </div>
      <div class="summary-card">
        <h3>Minor</h3>
        <div class="value" style="color: ${priorityColors.minor}">${analysis.byPriority.minor.length}</div>
      </div>
    </div>

    ${allIssues.length === 0 ? `
      <div class="no-issues">
        ✅ Codebase is clean - no issues found!
      </div>
    ` : `
      <h2 style="color: #34495e; margin-top: 30px; margin-bottom: 15px;">Issues Found (${allIssues.length})</h2>
      ${allIssues.map(issue => {
        const priorityClass = issue.priority === 1 ? 'blocker' : issue.priority === 2 ? 'critical' : issue.priority === 3 ? 'major' : 'minor'
        return `
          <div class="issue">
            <div class="issue-header">
              <div>
                <div class="issue-file">${escapeHtml(issue.file)}:${issue.line}</div>
                <div class="issue-type">${escapeHtml(issue.type)}</div>
              </div>
              <div class="issue-priority priority-${priorityClass}">
                ${priorityLabels[priorityClass]}
              </div>
            </div>
            <div class="issue-text">${escapeHtml(issue.text || '')}</div>
            ${issue.guidance ? `<div class="issue-guidance">💡 ${escapeHtml(issue.guidance)}</div>` : ''}
            ${issue.blame ? `<div class="issue-blame">👤 ${escapeHtml(issue.blame.author)}${issue.blame.date ? ` • ${new Date(issue.blame.date).toLocaleDateString('en-IN', { timeZone: 'Asia/Kolkata' })}` : ''}</div>` : ''}
            ${issue.age ? `<div class="issue-blame">⏱️ Age: ${escapeHtml(issue.age)}</div>` : ''}
          </div>
        `
      }).join('')}
    `}
  </div>
</body>
</html>`

  return html
}

// Generate table report (console-friendly format)
// Returns formatted table string for console output
function generateTableReport() {
  const allIssues = [...todos.explicit, ...todos.deceptive, ...todos.temporary, ...todos.incomplete, ...todos.commented_code]

  if (allIssues.length === 0) {
    return "✅ No issues found!\n"
  }

  let table = "\n📊 TODO Tracker Results\n"
  table += "=".repeat(100) + "\n\n"

  // Summary section
  table += "SUMMARY:\n"
  table += `  Total Issues: ${allIssues.length}\n`
  table += `  Blockers: ${analysis.byPriority.blocker.length}\n`
  table += `  Critical: ${analysis.byPriority.critical.length}\n`
  table += `  Major: ${analysis.byPriority.major.length}\n`
  table += `  Minor: ${analysis.byPriority.minor.length}\n\n`

  // Top issues table
  table += "TOP ISSUES:\n"
  table += "-".repeat(100) + "\n"
  table += "Priority | File | Line | Type | Text\n"
  table += "-".repeat(100) + "\n"

  // Show top 20 issues
  const topIssues = allIssues
    .sort((a, b) => a.priority - b.priority)
    .slice(0, 20)

  topIssues.forEach(issue => {
    const priority = issue.priority === 1 ? 'BLOCKER' : issue.priority === 2 ? 'CRITICAL' : issue.priority === 3 ? 'MAJOR' : 'MINOR'
    const fileShort = issue.file.length > 40 ? '...' + issue.file.slice(-37) : issue.file
    const textShort = issue.text.length > 50 ? issue.text.slice(0, 47) + '...' : issue.text
    table += `${priority.padEnd(8)} | ${fileShort.padEnd(40)} | ${String(issue.line).padEnd(4)} | ${issue.type.padEnd(20)} | ${textShort}\n`
  })

  if (allIssues.length > 20) {
    table += `\n... and ${allIssues.length - 20} more issues\n`
  }

  table += "\n" + "=".repeat(100) + "\n"

  return table
}

// Calculate totals
const totalIssues = todos.explicit.length + todos.deceptive.length + todos.temporary.length + todos.incomplete.length + todos.commented_code.length

// Deduplicate issues (keep only highest priority per file:line) before filtering
deduplicateIssues()

// Apply filters before generating report
applyFilters()

// Recalculate totals after filtering using the same unique issue contract as JSON reports.
const filteredIssuesDeduped = deduplicateIssuesArray([
  ...todos.explicit,
  ...todos.deceptive,
  ...todos.temporary,
  ...todos.incomplete,
  ...todos.commented_code,
])
const filteredTotalIssues = filteredIssuesDeduped.length
const filteredIssueFiles = new Set(filteredIssuesDeduped.map(item => item.file).filter(Boolean))
const hasActiveFilters = priorityFilter !== 'all' || categoryFilter !== 'all' || typeFilter.size > 0

// Generate comprehensive report
report += `## Comprehensive Issue Analysis Results

**Total Issues Found:** ${filteredTotalIssues}${hasActiveFilters ? ` (filtered from ${totalIssues} total)` : ''}
- **Explicit TODOs:** ${todos.explicit.length} (TODO/FIXME/HACK comments)
- **Deceptive Language:** ${todos.deceptive.length} (broad pattern detection)
- **Temporary Code:** ${todos.temporary.length} (console.log, workarounds, etc.)
- **Incomplete Implementations:** ${todos.incomplete.length} (not implemented, stubs)
- **Commented Out Code:** ${todos.commented_code.length} (review lifecycle and callers before any restoration)

**Priority Breakdown:**
- **Blockers:** ${analysis.byPriority.blocker.length} (${priorityLevels.blocker.impact})
- **Critical:** ${analysis.byPriority.critical.length} (${priorityLevels.critical.impact})
- **Major:** ${analysis.byPriority.major.length} (${priorityLevels.major.impact})
- **Minor:** ${analysis.byPriority.minor.length} (${priorityLevels.minor.impact})

**Category Breakdown:**
- **Temporal Issues:** ${todos.byCategory.temporal.length} (time-based temporary code)
- **Incomplete Features:** ${todos.byCategory.incomplete.length} (missing implementations)
- **Deceptive Patterns:** ${todos.byCategory.deceptive.length} (misleading comments/code)
- **Technical Debt:** ${todos.byCategory.technical_debt.length} (hardcoded values, deprecated code)
- **Explicit Markers:** ${todos.byCategory.explicit.length} (direct TODOs/bugs)
- **Temporary Solutions:** ${todos.byCategory.temporary.length} (workarounds, stubs)
- **Commented Out Code:** ${todos.byCategory.commented_code.length} (TOP BLOCKER - causing type errors)

---

`

// Add blocker issues section (from profitpilot version) - skip if summary only
if (!summaryOnly && analysis.byPriority.blocker.length > 0) {
  report += `## 🚫 Blocker Issues (${analysis.byPriority.blocker.length})\n\n`
  analysis.byPriority.blocker.forEach((item, idx) => {
    report += `${idx + 1}. **${item.file}:${item.line}** (${item.type})\n`
    report += `   \`${item.text}\`\n`
    if (item.blame) {
      report += `   *Author: ${item.blame.author} | Date: ${item.blame.date}*\n`
    }
    if (item.age) {
      report += `   *Age: ${item.age}*\n`
    }
    report += `   *Priority: Blocker | Impact: ${priorityLevels.blocker.impact}*\n\n`
  })
}

// Add critical issues section - skip if summary only
if (!summaryOnly && analysis.byPriority.critical.length > 0) {
  report += `## 🚨 Critical Issues (${analysis.byPriority.critical.length})\n\n`
  todos.critical.forEach((item, idx) => {
    report += `${idx + 1}. **${item.file}:${item.line}** (${item.type})\n`
    report += `   \`${item.text}\`\n`
    if (item.blame) {
      report += `   *Author: ${item.blame.author} | Date: ${item.blame.date}*\n`
    }
    if (item.age) {
      report += `   *Age: ${item.age}*\n`
    }
    report += `   *Priority: Critical | Category: ${item.category} | Source: ${item.source}*\n\n`
  })
}

// Add high priority issues with concise actions - skip if summary only
if (!summaryOnly && todos.high.length > 0) {
  report += `## 🎯 High Priority Issues\n\n`

  // Show top 20 issues with concise file listings
  todos.high.slice(0, 20).forEach((item, idx) => {
    const guidance = getIssueGuidance(item.type)
    report += `${idx + 1}. **${item.file}:${item.line}** (${item.type})\n`
    report += `   \`${item.text}\`\n`
    if (item.blame) {
      report += `   *Author: ${item.blame.author}*\n`
    }
    if (item.age) {
      report += `   *Age: ${item.age}*\n`
    }
    report += `   *${guidance}*\n\n`
  })

  if (todos.high.length > 20) {
    report += `... and ${todos.high.length - 20} more high priority issues\n\n`
  }
}

// Add debugging statements section (only if --debug flag was used) - skip if summary only
if (!summaryOnly && includeDebug && todos.debugging && todos.debugging.length > 0) {
  report += `## 🐛 Debugging Statements to Remove (${todos.debugging.length})\n\n`
  todos.debugging.slice(0, 10).forEach((item, idx) => {
    report += `${idx + 1}. **${item.file}:${item.line}**\n`
    report += `   \`${item.text}\`\n\n`
  })
  if (todos.debugging.length > 10) {
    report += `... and ${todos.debugging.length - 10} more debugging statements\n\n`
  }
}

// Add category guidance with one-liners - skip if summary only
if (!summaryOnly) {
  report += `## 📋 Action Guide

### ${todos.byCategory.deceptive.length} Deceptive Patterns
**READ:** Product docs, technical foundation
**MAKE PRODUCTION READY:** Replace workarounds with proper implementations

### ${todos.byCategory.incomplete.length} Incomplete Features
**READ:** Feature specs, API contracts
**MAKE PRODUCTION READY:** Complete missing integrations and placeholders

### ${todos.byCategory.temporal.length} Temporal Issues
**READ:** Product roadmap, deployment requirements
**MAKE PRODUCTION READY:** Replace temporary code with permanent solutions

### ${todos.byCategory.technical_debt.length} Technical Debt
**READ:** Architecture docs, coding standards
**MAKE PRODUCTION READY:** Refactor hardcoded values, add error handling

### ${todos.byCategory.explicit.length} Explicit TODOs
**READ:** Issue context, acceptance criteria
**MAKE PRODUCTION READY:** Complete TODOs and remove comments

### ${todos.byCategory.temporary.length} Temporary Solutions
**READ:** Timeline constraints, business requirements
**MAKE PRODUCTION READY:** Replace placeholders with real implementations

### ${todos.byCategory.commented_code.length} Commented Out Code (TOP BLOCKER)
**READ:** Current lifecycle decision, canonical owner, type errors, consumer requirements
**ACTION:** Preserve intentionally retired/inactive code; restore only a confirmed defect in a capability intended to be active

---

`
  } // End of summary-only check

// Add summary and recommendations
report += `## 📈 Summary & Recommendations

Findings require current-owner and lifecycle review under AGENTS.md. Intentional OFF,
inert, retired, shadow/advisory behavior and compatibility no-ops are not activation
work. A TODO, missing event, or stale test does not authorize restoring an actuator.

### Immediate Actions Required:
`

if (analysis.byPriority.blocker.length > 0) {
  report += `- **${analysis.byPriority.blocker.length} BLOCKER issues** must be resolved before any deployment\n`
}

if (analysis.byPriority.critical.length > 0) {
  report += `- **${analysis.byPriority.critical.length} CRITICAL issues** must be resolved before production\n`
}

if (analysis.byPriority.major.length > 0) {
  report += `- **${analysis.byPriority.major.length} MAJOR issues** should be addressed in current sprint\n`
}

if (includeDebug && todos.debugging && todos.debugging.length > 0) {
  report += `- **${todos.debugging.length} debugging statements** should be removed for production\n`
}

if (todos.byCategory.deceptive.length > 0) {
  report += `- **${todos.byCategory.deceptive.length} deceptive patterns** need review for misleading code\n`
}

if (totalIssues === 0) {
  report += `✅ **Codebase is clean!** No critical TODO or deceptive language issues found.\n`
} else if (analysis.byPriority.blocker.length === 0 && analysis.byPriority.critical.length <= 5) {
  report += `✅ **Good status** - No blockers, manageable critical items.\n`
} else if (analysis.byPriority.blocker.length > 0) {
  report += `❌ **Action required** - Blocker issues must be resolved immediately.\n`
}

// Build report file list for markdown report (before generation)
const expectedReportFiles = formatOutputPairs
  .filter(({ format, outputPath }) => format !== 'table' && outputPath)
  .map(({ outputPath }) => outputPath)
const reportFileList = expectedReportFiles.length > 0
  ? expectedReportFiles.map(f => `- ${f}`).join('\n')
  : (reportFile ? reportFile : 'Console output only')
report += `\n**Reports:**\n${reportFileList}
`

// Generate and write all requested formats
const generatedFiles = []
for (const { format, outputPath } of formatOutputPairs) {
  let outputContent

  if (format === 'json') {
    outputContent = generateJSONReport()
  } else if (format === 'html') {
    outputContent = generateHTMLReport()
  } else if (format === 'table') {
    outputContent = generateTableReport()
    // Table format: print to console, don't write file
    log(outputContent)
    if (outputPath) {
      // If output path specified, write markdown summary instead
      fs.writeFileSync(outputPath, report)
      generatedFiles.push(outputPath)
      log(`📄 Summary report saved: ${outputPath}`)
    }
    continue // Skip file writing for table format
  } else {
    // Markdown format (default)
    outputContent = report
  }

  // Write report to file
  if (outputPath) {
    fs.writeFileSync(outputPath, outputContent)
    generatedFiles.push(outputPath)
  }
}

// Console summary
log("\n✅ Analysis Complete!")
if (generatedFiles.length > 0) {
  if (generatedFiles.length === 1) {
    log(`📄 Report saved: ${generatedFiles[0]}`)
  } else {
    log(`📄 Reports saved:`)
    generatedFiles.forEach(file => log(`   - ${file}`))
  }
}
if (priorityFilter !== 'all' || categoryFilter !== 'all' || typeFilter.size > 0) {
  log(
    `🔍 Filters applied: priority=${priorityFilter}, category=${categoryFilter}, ` +
    `type=${typeFilter.size > 0 ? [...typeFilter].sort().join(',') : 'all'}`
  )
  log(`📊 Filtered results: ${filteredTotalIssues} issues (from ${totalIssues} total)`)
}
log("\n📊 Summary:")

// Show file statistics
log(`\n📁 Files:`)
log(`   Scanned: ${processedCount}`)
log(`   With Issues: ${filteredIssueFiles.size}`)
log(`   Clean: ${processedCount - filteredIssueFiles.size}`)

// Show priority breakdown
log(`\n🎯 Issues by Priority:`)
log(`   Blockers: ${analysis.byPriority.blocker.length}`)
log(`   Critical: ${analysis.byPriority.critical.length}`)
log(`   Major: ${analysis.byPriority.major.length}`)
log(`   Minor: ${analysis.byPriority.minor.length}`)
log(`   **Total: ${filteredTotalIssues}**`)

// Show breakdown by source
log(`\n🔍 Issues by Type:`)
log(`   Explicit TODOs: ${todos.explicit.length}`)
log(`   Deceptive Language: ${todos.deceptive.length}`)
log(`   Temporary Code: ${todos.temporary.length}`)
log(`   Incomplete Implementation: ${todos.incomplete.length}`)
log(`   Commented Out Code: ${todos.commented_code.length}`)

// Show category breakdown
log(`\n📂 Category Breakdown:`)
log(`   Temporal: ${todos.byCategory.temporal.length}`)
log(`   Incomplete: ${todos.byCategory.incomplete.length}`)
log(`   Deceptive: ${todos.byCategory.deceptive.length}`)
log(`   Technical Debt: ${todos.byCategory.technical_debt.length}`)
log(`   Explicit: ${todos.byCategory.explicit.length}`)
log(`   Temporary: ${todos.byCategory.temporary.length}`)
log(`   Commented Code: ${todos.byCategory.commented_code.length} (TOP BLOCKER)`)

if (analysis.byPriority.blocker.length > 0) {
  log("\n🚫 BLOCKER ISSUES FOUND:")
  analysis.byPriority.blocker.slice(0, 3).forEach((item, idx) => {
    log(`   ${idx + 1}. ${item.file}:${item.line} - ${item.type}`)
  })
} else if (analysis.byPriority.critical.length > 0) {
  log("\n🚨 CRITICAL ISSUES FOUND:")
  analysis.byPriority.critical.slice(0, 3).forEach((item, idx) => {
    log(`   ${idx + 1}. ${item.file}:${item.line} - ${item.type}`)
  })
}

const debugStatements = todos.temporary.filter(
  (item) =>
    item.text.includes("console.log") ||
    item.text.includes("console.error") ||
    item.text.includes("debugger") ||
    item.text.includes("alert(")
)

if (includeDebug && debugStatements.length > 0) {
  log(`\n🐛 DEBUGGING STATEMENTS: ${debugStatements.length} found`)
}

if (filteredTotalIssues === 0) {
  log("\n✅ Codebase is clean - no issues found!")
} else if (analysis.byPriority.blocker.length === 0 && analysis.byPriority.critical.length === 0) {
  log("\n✅ No blocking issues - ready for development workflow")
} else if (analysis.byPriority.blocker.length > 0) {
  log("\n🚫 Blocker issues require immediate attention")
} else {
  log("\n⚠️ Critical issues require attention before production")
}

if (generatedFiles.length > 0) {
  if (generatedFiles.length === 1) {
    log(`\n📋 Full report: ${generatedFiles[0]}`)
  } else {
    log(`\n📋 Full reports:`)
    generatedFiles.forEach(file => log(`   ${file}`))
  }
}

// === EXIT CODE LOGIC ===

// Check max-issues limit
if (maxIssues !== null && filteredTotalIssues > maxIssues) {
  if (!noConsole) {
    console.error(`❌ Error: Found ${filteredTotalIssues} issues, exceeds limit of ${maxIssues}`)
  }
  process.exit(1)
}

// Check max-blockers limit
if (maxBlockers !== null && analysis.byPriority.blocker.length > maxBlockers) {
  if (!noConsole) {
    console.error(`❌ Error: Found ${analysis.byPriority.blocker.length} blockers, exceeds limit of ${maxBlockers}`)
  }
  process.exit(1)
}

// Determine exit code based on --exit-code flag
let exitCode = 0
if (exitCodeLevel === 'never') {
  exitCode = 0
} else if (exitCodeLevel === 'all') {
  exitCode = filteredTotalIssues > 0 ? 1 : 0
} else if (exitCodeLevel === 'critical') {
  exitCode = (analysis.byPriority.blocker.length > 0 || analysis.byPriority.critical.length > 0) ? 1 : 0
} else { // 'blocker' (default)
  exitCode = analysis.byPriority.blocker.length > 0 ? 1 : 0
}

process.exit(exitCode)

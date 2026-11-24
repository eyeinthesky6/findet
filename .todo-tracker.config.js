/**
 * TODO Tracker Configuration
 *
 * This file contains all exclusion patterns and configuration for the TODO tracker.
 * DO NOT modify exclusion patterns in the core script (scripts/todo-tracker/todo-tracker.cjs).
 * All project-specific exclusions should be added here.
 *
 * See scripts/todo-tracker/docs/CONFIG_GUIDE.md for full documentation.
 */

module.exports = {
  // File exclusions
  exclude: {
    // Always excluded (cannot be overridden, even with --include)
    always: [
      'node_modules/**',
      '.git/**',
      '.next/**',
      'dist/**',
      'build/**',
      'coverage/**',
      'docs/**',
      '**/docs/**',
      'documentation/**',
      '**/documentation/**',
      'docs/todo-tracker/**',  // Script's own reports (also hardcoded in script for safety)
      '**/*.md',
      '**/*.mdx',
      '**/*.rst',
      '**/*.txt',
      '**/*.bak',
      '**/*.backup',
      '**/*.old',
      '**/*.orig',
      '**/*.save',
      '**/*.swp',
      '**/*.swo',
      '**/*~',
      '**/*.tmp',
      '**/*.temp',
      '**/*.cache',
      '**/*.archive',
      '**/*.archived',
      '**/*.wip',
      '**/*.work',
      '**/*.draft',
      '**/*.final',
      '**/*.staging',
      '**/*.dev',
      '**/*.local',
      '**/*.copy',
      '**/archive/**',
      '**/archives/**',
      '**/backup/**',
      '**/backups/**',
      '**/old/**',
      '**/legacy/**',
      '**/deprecated/**',
      '**/temp/**',
      '**/tmp/**',
      '**/.cache/**',
      '**/.vscode/**',
      '**/.idea/**',
      '**/.DS_Store',
      '**/Thumbs.db',
      '**/*.min.js',
      '**/*.min.css',
      '**/*.bundle.js',
      '**/*.bundle.css',
      '**/*.chunk.js',
      '**/*.chunk.css',
      '**/*.map',
      '**/test-results/**',
      '**/test-output/**',
      '**/.nyc_output/**',
      '**/.coverage/**',
    ],

    // Default exclusions (can be overridden with --include or config.include)
    default: [
      '.env*',
      '**/*.config.js',
      '**/*.config.mjs',
      '**/*.config.cjs',
      '**/*.config.ts',
      '**/*.config',
      'turbo.json',
      'tsconfig.*.json',
      'package.json',
      'jest.setup.js',
      'eslint.config.*',
      'prettier.config.*',
      'jest.config.*',
      'package-lock.json',
      'pnpm-lock.yaml',
      '.gitignore',
      '**/*.log',
      '**/*.lock',
      // Test files and directories: scanned for explicit TODOs, MASKED_TODO, and incomplete assertions
      // (STUB_IN_PRODUCTION and MOCK_DATA are automatically skipped in test files)
      '**/fixtures/**',
      '**/fixture/**',
      '**/mocks/**',
      '**/mock/**',
      '**/stubs/**',
      '**/stub/**',
    ],

    // Custom project-specific exclusions
    custom: [
      // Test/validation files for the todo-tracker itself
      'tools/todo-tracker/**',
    ],

    // Project-specific line-level exclusions
    // NOTE: These have been moved to .todo-tracker.exclusions.json (globalExclusions.patterns)
    // This array is kept for backward compatibility but should be empty
    // All pattern exclusions should be in .todo-tracker.exclusions.json for npm package compatibility
    projectSpecific: [
      // All project-specific exclusions moved to .todo-tracker.exclusions.json
      // This keeps the config file codebase-agnostic for npm package distribution
    ],

    // Test file exclusion (architecture-aware detection)
    // Set to false so tests/ are scanned for TODOs, MASKED_TODO, and incomplete markers
    testFiles: false,

    // Respect .gitignore patterns (default: true)
    respectGitignore: true,
  },

  // Include specific folders (overrides default exclusions)
  include: {
    folders: [
      // Add folders to include even if they match default exclusions
      // Example: 'scripts/validation/**',
      // Documentation folders/files are hard-excluded from this scanner.
      // Note: test-fixtures are excluded by default, use --test-fixtures flag to include
    ],
  },

  // Pattern detection configuration
  patterns: {
    enabled: {
      deceptive: true,
      commentedCode: true,
      incomplete: true,
      security: true,
      temporal: true,
      explicit: true,
    },
  },

  // Scan configuration
  scan: {
    extensions: [
      '.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs',
      '.py', '.pyw',
      '.go',
      '.rs',
      '.java',
      '.php',
      '.rb',
      '.kt', '.kts',
      '.swift',
      '.scala',
      '.cpp', '.cc', '.cxx', '.c++', '.hpp', '.h',
      '.cs',
      '.dart',
      '.r', '.R',
      '.sh', '.bash', '.zsh',
      '.sql',
      '.vue', '.svelte',
    ],
    maxFileSize: 10 * 1024 * 1024,
    followSymlinks: false,
  },

  // Output configuration
  output: {
    format: 'markdown',
    file: null,
    console: true,
    verbose: false,
  },
};

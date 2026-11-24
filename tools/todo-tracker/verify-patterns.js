#!/usr/bin/env node

/**
 * Pattern Verification Script
 * Manually verifies each pattern type is working correctly
 */

const { execSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const patterns = [
    { type: 'EXPLICIT_TODO', search: 'TODO', description: 'Explicit TODO comments' },
    { type: 'EXPLICIT_FIXME', search: 'FIXME', description: 'Explicit FIXME comments' },
    { type: 'EXPLICIT_HACK', search: 'HACK', description: 'Explicit HACK comments' },
    { type: 'MASKED_TODO', search: 'done.*future|complete.*but', description: 'Masked TODO patterns' },
    { type: 'TEMPORARY_CODE', search: 'console\\.log|debugger', description: 'Temporary code patterns' },
    {
        type: 'INCOMPLETE_IMPLEMENTATION',
        search: 'not implemented|stub|placeholder',
        description: 'Incomplete implementations'
    },
    { type: 'COMMENTED_OUT_CODE', search: '//.*function|//.*const|//.*if', description: 'Commented out code' }
];

console.log('🧪 Pattern Verification Test\n');
console.log('='.repeat(80));

// Create a test file with all patterns
const testFile = path.join(__dirname, 'test-fixtures', 'pattern_verification_test.ts');
const testContent = `// Pattern Verification Test File
// This file contains intentional issues for testing

// EXPLICIT_TODO: This is a test TODO
function testFunction() {
  // EXPLICIT_FIXME: This needs to be fixed
  const x = 1

  // EXPLICIT_HACK: This is a hack
  console.log('test')

  // MASKED_TODO: This is done but future work needed
  // MASKED_TODO: Work complete but enhancements pending

  // TEMPORARY_CODE: console.log('debug')
  // TEMPORARY_CODE: debugger

  // INCOMPLETE_IMPLEMENTATION: This is not implemented yet
  // INCOMPLETE_IMPLEMENTATION: This is a stub
  // INCOMPLETE_IMPLEMENTATION: placeholder implementation

  // COMMENTED_OUT_CODE:
  // function commentedFunction() {
  //   return true
  // }

  // const commentedVar = 'test'

  return x
}
`;

// Write test file
if (!fs.existsSync(path.dirname(testFile))) {
    fs.mkdirSync(path.dirname(testFile), { recursive: true });
}
fs.writeFileSync(testFile, testContent);

console.log('📝 Created test file:', testFile);
console.log('');

// Run tracker with test fixtures
console.log('🔍 Running TODO tracker with test fixtures...\n');
try {
    const output = execSync(
        'node scripts/todo-tracker/todo-tracker.cjs --test-fixtures --output="docs/todo-tracker/pattern_verification_report.md"',
        { encoding: 'utf8', cwd: path.join(__dirname, '..', '..') }
    );

    console.log(output);

    // Check report for patterns
    const reportFile = path.join(__dirname, '..', '..', 'docs', 'todo-tracker', 'pattern_verification_report.md');
    if (fs.existsSync(reportFile)) {
        const report = fs.readFileSync(reportFile, 'utf8');

        console.log('\n📊 Pattern Detection Results:');
        console.log('='.repeat(80));

        let allFound = true;
        for (const pattern of patterns) {
            const found = report.includes(pattern.type) || report.includes(pattern.search);
            const status = found ? '✅' : '❌';
            console.log(`${status} ${pattern.type}: ${found ? 'DETECTED' : 'NOT FOUND'} - ${pattern.description}`);
            if (!found) allFound = false;
        }

        console.log('');
        if (allFound) {
            console.log('✅ All patterns detected successfully!');
        } else {
            console.log('❌ Some patterns were not detected. Check the report for details.');
        }
    } else {
        console.log('❌ Report file not found');
    }
} catch (error) {
    console.error('❌ Error running tracker:', error.message);
}

// Cleanup
if (fs.existsSync(testFile)) {
    // Keep test file for manual inspection
    console.log(`\n📁 Test file kept at: ${testFile}`);
}

console.log('\n' + '='.repeat(80));

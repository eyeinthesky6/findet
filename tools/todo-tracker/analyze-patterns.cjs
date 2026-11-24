const fs = require('fs');
const path = require('path');

// Find the most recent JSON report
const reportsDir = path.join(__dirname, '../../docs/todo-tracker');
const files = fs.readdirSync(reportsDir)
  .filter(f => f.endsWith('.json'))
  .map(f => ({
    name: f,
    path: path.join(reportsDir, f),
    time: fs.statSync(path.join(reportsDir, f)).mtime
  }))
  .sort((a, b) => b.time - a.time);

if (files.length === 0) {
  console.error('No JSON reports found');
  process.exit(1);
}

const reportFile = files[0].path;
const data = JSON.parse(fs.readFileSync(reportFile, 'utf8'));

// Count by pattern type
const byType = {};
data.issues.forEach(issue => {
  if (!byType[issue.type]) {
    byType[issue.type] = {
      total: 0,
      blocker: 0,
      critical: 0,
      major: 0,
      minor: 0,
      examples: []
    };
  }
  byType[issue.type].total++;

  // Handle both numeric and string priorities
  let prio = 'minor';
  if (typeof issue.priority === 'number') {
    prio = issue.priority === 1 ? 'blocker' :
           issue.priority === 2 ? 'critical' :
           issue.priority === 3 ? 'major' : 'minor';
  } else if (typeof issue.priority === 'string') {
    prio = issue.priority.toLowerCase();
  }
  byType[issue.type][prio]++;

  if (byType[issue.type].examples.length < 2) {
    byType[issue.type].examples.push({
      file: issue.file,
      line: issue.line,
      text: issue.text.substring(0, 80).replace(/\n/g, ' ')
    });
  }
});

// Sort by total count
const sorted = Object.entries(byType)
  .sort((a, b) => b[1].total - a[1].total)
  .map(([type, stats]) => ({ type, ...stats }));

console.log('='.repeat(80));
console.log('PATTERN-WISE BREAKDOWN');
console.log('='.repeat(80));
console.log(`\nTotal Issues: ${data.summary.total}`);
console.log(`Report: ${path.basename(reportFile)}\n`);

sorted.forEach(({ type, total, blocker, critical, major, minor, examples }) => {
  console.log(`${'='.repeat(80)}`);
  console.log(`PATTERN: ${type}`);
  console.log(`${'-'.repeat(80)}`);
  console.log(`  Total Count: ${total}`);
  console.log(`  Priority Breakdown:`);
  console.log(`    Blocker:  ${blocker}`);
  console.log(`    Critical: ${critical}`);
  console.log(`    Major:    ${major}`);
  console.log(`    Minor:    ${minor}`);
  console.log(`  Examples:`);
  examples.forEach((ex, idx) => {
    console.log(`    ${idx + 1}. ${ex.file}:${ex.line}`);
    console.log(`       "${ex.text}..."`);
  });
  console.log();
});

console.log('='.repeat(80));
console.log('SUMMARY BY PATTERN TYPE');
console.log('='.repeat(80));
sorted.forEach(({ type, total }) => {
  console.log(`  ${type.padEnd(35)} ${total.toString().padStart(3)}`);
});

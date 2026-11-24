const path = require('path');
const fs = require('fs');
const file = process.argv[2] || 'scripts/checks/forensics.py';
const rootDir = process.cwd();
const relativePath = path.relative(rootDir, file).replace(/\\/g, '/');

console.log('File:', file);
console.log('Relative path:', relativePath);
console.log('File exists:', fs.existsSync(file));

const config = require(path.join(rootDir, '.todo-tracker.config.js'));
const excludeFiles = [];
const allPatterns = [...(config.exclude.always || []), ...(config.exclude.default || [])];

allPatterns.forEach(pattern => {
  try {
    const regexStr = pattern
      .replace(/\*\*/g, '.*')
      .replace(/\*/g, '[^/]*')
      .replace(/\./g, '\\.')
      .replace(/\?/g, '.');
    excludeFiles.push(new RegExp(regexStr));
  } catch (e) {
    // Skip invalid patterns
  }
});

console.log('Exclude patterns count:', excludeFiles.length);
const matches = excludeFiles.filter(p => p.test(relativePath) || p.test(file));
console.log('Matching exclude patterns:', matches.length);
if (matches.length > 0) {
  console.log('File would be EXCLUDED by patterns:');
  matches.forEach((p, i) => console.log(`  ${i + 1}. ${p}`));
} else {
  console.log('File would NOT be excluded by config patterns');
}


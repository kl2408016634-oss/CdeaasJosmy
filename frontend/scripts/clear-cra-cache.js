/* Clears webpack/babel cache so REACT_APP_* from .env is re-inlined. Run: npm run start:clean */
const fs = require('fs');
const path = require('path');

const cacheDir = path.join(__dirname, '..', 'node_modules', '.cache');
try {
  fs.rmSync(cacheDir, { recursive: true, force: true });
  console.log('[CDEaaS] Cleared', cacheDir);
} catch (err) {
  console.log('[CDEaaS] Cache clear skipped:', err && err.message ? err.message : err);
}

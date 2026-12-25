import { spawn } from 'child_process';
import { setTimeout as sleep } from 'timers/promises';
import path from 'path';

const PORT = 4183;
const HOST = '127.0.0.1';
const URLS = [
  `http://${HOST}:${PORT}/`,
  `http://${HOST}:${PORT}/data/metrics.json`,
];

async function smoke() {
  console.log('Starting vite preview...');
  const viteBin = path.join(process.cwd(), 'node_modules', 'vite', 'bin', 'vite.js');
  const preview = spawn(process.execPath, [viteBin, 'preview', '--host', HOST, '--port', String(PORT), '--strictPort', '--bypass-lock'], {
    cwd: process.cwd(),
    stdio: ['ignore', 'pipe', 'pipe'],
    shell: false,
  });

  preview.stdout.on('data', d => process.stdout.write(d));
  preview.stderr.on('data', d => process.stderr.write(d));

  // Poll for server ready with GET (up to ~15s)
  let ready = false;
  for (let i = 0; i < 30; i++) {
    await sleep(500);
    try {
      const r = await fetch(`http://${HOST}:${PORT}/`, { method: 'GET' });
      if (r.status === 200) { ready = true; break; }
    } catch {}
  }
  if (!ready) {
    console.error('Server did not become ready');
    if (preview.pid) { try { preview.kill('SIGTERM'); } catch {} }
    process.exit(1);
  }

  let passed = true;
  for (const url of URLS) {
    try {
      const res = await fetch(url);
      const statusOk = res.status === 200;
      let bodyOk = true;
      if (url.endsWith('/')) {
        const html = await res.text();
        bodyOk = html.includes('RealityRode');
      }
      console.log(`${url}: status=${res.status} bodyOk=${bodyOk}`);
      if (!statusOk || !bodyOk) passed = false;
    } catch (e) {
      console.error(`Fetch failed for ${url}:`, e.message);
      passed = false;
    }
  }

  console.log('Killing server...');
  if (preview.pid) {
    try { preview.kill('SIGTERM'); } catch {}
  }
  await sleep(500);

  if (!passed) {
    console.error('Smoke test FAILED');
    process.exit(1);
  }
  console.log('Smoke test PASSED');
}

smoke().catch(e => {
  console.error(e);
  process.exit(1);
});

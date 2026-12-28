import assert from 'node:assert/strict';
import { once } from 'node:events';
import http from 'node:http';
import test from 'node:test';
import { allowedClient, createViewer, selectNetwork } from './lan.mjs';

const privateNetwork = { address: '192.168.1.42', netmask: '255.255.255.0' };

test('selectNetwork accepts one private, non-internal IPv4 /24 interface', () => {
  assert.deepEqual(selectNetwork('192.168.1.42', {
    eth0: [
      { address: '192.168.1.42', netmask: '255.255.255.0', family: 'IPv4', internal: false },
    ],
  }), privateNetwork);
});

test('selectNetwork rejects wildcard, public, broad, unmatched, and duplicate addresses', () => {
  const iface = (address, netmask = '255.255.255.0') => ({
    address, netmask, family: 'IPv4', internal: false,
  });
  for (const [ip, interfaces] of [
    ['0.0.0.0', { eth0: [iface('192.168.1.42')] }],
    ['8.8.8.8', { eth0: [iface('8.8.8.8')] }],
    ['192.168.1.42', { eth0: [iface('192.168.1.42', '255.255.0.0')] }],
    ['192.168.1.99', { eth0: [iface('192.168.1.42')] }],
    ['192.168.1.42', { eth0: [iface('192.168.1.42')], eth1: [iface('192.168.1.42')] }],
  ]) assert.throws(() => selectNetwork(ip, interfaces));
});

test('allowedClient requires a same-subnet IPv4 peer and exact host and optional origin', () => {
  const headers = { host: '192.168.1.42:5174' };
  assert.equal(allowedClient(privateNetwork, '192.168.1.20', headers), true);
  assert.equal(allowedClient(privateNetwork, '192.168.2.20', headers), false);
  assert.equal(allowedClient(privateNetwork, 'not-an-ip', headers), false);
  assert.equal(allowedClient(privateNetwork, '192.168.1.20', { host: '192.168.1.42:5174.evil' }), false);
  assert.equal(allowedClient(privateNetwork, '192.168.1.20', {
    ...headers, origin: 'http://192.168.1.42:5174.evil',
  }), false);
});

test('viewer serves assets and dashboard routes, and forwards only named datasets', async (t) => {
  const forwarded = [];
  const viewer = createViewer(
    { address: '127.0.0.1', netmask: '255.0.0.0' },
    new Map([
      ['/index.html', '<h1>viewer</h1>'],
      ['/assets/test.js', 'export default 1;'],
    ]),
    async (url, options) => {
      forwarded.push({ url: String(url), options });
      if (url.endsWith('/agents.json')) return new Response('not JSON');
      if (url.endsWith('/traces.json')) throw new Error('Desktop unavailable');
      return new Response('{"ok":true}', {
        headers: { 'content-type': 'application/json' },
      });
    },
  );
  t.after(() => viewer.close());
  viewer.listen(0, '127.0.0.1');
  await once(viewer, 'listening');
  const { port } = viewer.address();
  const request = (path, { method = 'GET', host = '127.0.0.1:5174', origin } = {}) =>
    new Promise((resolve, reject) => {
      const req = http.request({ host: '127.0.0.1', port, path, method, headers: {
        host, ...(origin === undefined ? {} : { origin }),
      } }, (res) => {
        const chunks = [];
        res.on('data', (chunk) => chunks.push(chunk));
        res.on('end', () => resolve({ status: res.statusCode, body: Buffer.concat(chunks).toString() }));
      });
      req.on('error', reject);
      req.end();
    });

  assert.equal((await request('/')).status, 200);
  assert.equal((await request('/o/default/economics')).status, 200);
  assert.equal((await request('/o/default/traces/run-example.v2-1')).status, 200);
  assert.equal((await request('/o/default/traces/run%20example')).status, 200);
  assert.equal((await request('/assets/test.js')).status, 200);
  assert.equal((await request('/data/orgs/default/metrics.json?t=1')).status, 200);
  assert.equal(forwarded.length, 1);
  assert.equal(forwarded[0].url, 'http://127.0.0.1:5173/data/orgs/default/metrics.json');
  assert.equal(forwarded[0].options.headers, undefined);
  assert.equal(forwarded[0].options.method, undefined);
  assert.equal(forwarded[0].options.redirect, 'error');

  for (const path of [
    '/api/orgs/default/author/providers',
    '/api/orgs/default/notes',
    '/api/author/doc',
    '/data/metrics.json',
    '/data/orgs/default/../other/metrics.json',
    '/data/orgs/default/%2e%2e/other/metrics.json',
    '/data/orgs/other/metrics.json',
    '/data/orgs/default/author.json',
    '/data/orgs/default/notes.json',
    '/@vite/client',
    '/arbitrary.txt',
  ]) assert.equal((await request(path)).status, 404, path);
  assert.equal((await request('/assets/test.js', { method: 'POST' })).status, 405);
  assert.equal((await request('/', { host: '127.0.0.1:5174.evil' })).status, 403);
  assert.equal((await request('/', { origin: 'http://127.0.0.1:5174.evil' })).status, 403);
  assert.equal(forwarded.length, 1);
  assert.equal((await request('/data/orgs/default/agents.json')).status, 503);
  assert.equal((await request('/data/orgs/default/traces.json')).status, 503);
});

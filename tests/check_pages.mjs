// Validate the actual deploy directory without a server or a browser.
import assert from 'node:assert/strict'
import { readFileSync, statSync } from 'node:fs'

const base = '/repacss-digital-twin/'
const site = new URL('../build/pages/', import.meta.url)
const html = readFileSync(new URL('index.html', site), 'utf8')
assert.match(html, /<html\s[^>]*\bdata-replay\b/)
const entries = Array.from(html.matchAll(/(?:src|href)="([^"]+)"/g), m => m[1])
  .filter(path => !path.startsWith('data:'))
assert.ok(entries.some(path => path.endsWith('.js')))
assert.ok(entries.some(path => path.endsWith('.css')))

function asset(path) {
  assert.ok(path.startsWith(base+'assets/'), 'Wrong project base for '+path)
  const file = new URL(path.slice(base.length), site)
  assert.ok(file.href.startsWith(site.href) && statSync(file).size > 0, 'Missing '+path)
  return file
}

const code = entries.map(path => readFileSync(asset(path), 'utf8')).join('\n')
assert.ok(code.includes('data-replay'))
const urls = new Set(Array.from(code.matchAll(/["'`](\/[\w./-]*assets\/[\w.-]*)["'`]/g), m => m[1]))
assert.ok(urls.has(base+'assets/'), 'Missing runtime asset base')
for (const url of urls) if (!url.endsWith('/')) asset(url)
assert.deepEqual([...urls].filter(url => url.endsWith('/')), [base+'assets/'])
for (const ext of ['.js', '.wasm']) {
  assert.ok([...urls].some(url => url.includes('basis_transcoder-') && url.endsWith(ext)), 'Missing Basis '+ext)
}
for (const name of ['hall.opt.glb', 'facility.jsonl']) {
  assert.ok(code.includes(name))
  assert.deepEqual(readFileSync(asset(base+'assets/'+name)), readFileSync(new URL('../artifacts/'+name, import.meta.url)))
}
console.log('Pages replay verified at '+base+' with the hall, facility recording and Basis decoder.')

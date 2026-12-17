import { createHash } from 'node:crypto'
import { copyFileSync, mkdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const api = process.env.TWIN_API || 'http://127.0.0.1:8000'
const proxy = {
  '/ws': { target: api, ws: true },
  '/cmd': api,
  '/health': api,
}
const contract = readFileSync(resolve('../contract/parts.json'))
const assets = ['gripper.opt.glb', 'replay.jsonl']
const licenses = ['react', 'react-dom', 'scheduler', 'three', 'three-mesh-bvh',
  'meshoptimizer', 'ktx-parse', '@dimforge/rapier3d-compat']

export default defineConfig({
  plugins: [react(), {
    name: 'twin-assets',
    buildStart() {
      mkdirSync('public/assets', { recursive: true })
      for (const name of assets) copyFileSync('../artifacts/' + name, 'public/assets/' + name)
    },
    generateBundle() {
      for (const name of assets) {
        this.emitFile({ type: 'asset', fileName: 'assets/' + name, source: readFileSync('public/assets/' + name) })
      }
      for (const dep of licenses) {
        const license = dep === 'meshoptimizer' ? 'LICENSE.md' : 'LICENSE'
        this.emitFile({ type: 'asset', fileName: 'licenses/' + dep + '.txt',
          source: readFileSync('node_modules/' + dep + '/' + license) })
      }
      this.emitFile({ type: 'asset', fileName: 'LICENSES.md', source: readFileSync('../LICENSES.md') })
    },
  }],
  define: { __CONTRACT_SHA__: JSON.stringify(createHash('sha256').update(contract).digest('hex')) },
  build: { copyPublicDir: false },
  server: { proxy },
  preview: { proxy },
})

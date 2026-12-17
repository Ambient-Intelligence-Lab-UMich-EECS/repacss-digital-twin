// Use the web lockfile for the tools and the client.
import { createHash } from 'node:crypto'
import { execFileSync, spawnSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'

const root = fileURLToPath(new URL('../', import.meta.url))
const require = createRequire(new URL('../web/package.json', import.meta.url))
const { Document, NodeIO, Logger } = require('@gltf-transform/core')
const { ALL_EXTENSIONS, EXTMeshoptCompression, KHRTextureBasisu } = require('@gltf-transform/extensions')
const { dedup, weld, simplify, reorder, getBounds } = require('@gltf-transform/functions')
const { MeshoptEncoder, MeshoptDecoder, MeshoptSimplifier } = await import(require.resolve('meshoptimizer'))
const bytes = readFileSync(resolve(root, 'contract/parts.json'))
const signature = createHash('sha256').update(bytes).digest('hex')
const spec = JSON.parse(bytes)
const output = resolve(root, 'build/optimize')
const io = new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({
  'meshopt.encoder': MeshoptEncoder,
  'meshopt.decoder': MeshoptDecoder,
})
await Promise.all([MeshoptEncoder.ready, MeshoptDecoder.ready, MeshoptSimplifier.ready])
const yUp = ([x, y, z]) => [x, z, -y]

// A standalone preview for a checkout that has no CAD installation or saved GLB.
// Use the exact contract solids and pivots. Only the Blender path adds AO and details.
async function preview() {
  const { BoxGeometry, CylinderGeometry } = await import('../web/node_modules/three/build/three.module.js')
  const doc = new Document()
  const scene = doc.createScene('Gripper')
  doc.getRoot().setDefaultScene(scene)
  const buffer = doc.createBuffer()
  const attribute = (type, array) => doc.createAccessor().setType(type).setArray(array).setBuffer(buffer)
  const finishes = {}
  for (const [name, [r, g, b, metallic, roughness]] of Object.entries(spec.materials)) {
    finishes[name] = doc.createMaterial(name).setBaseColorFactor([r, g, b, 1])
      .setMetallicFactor(metallic).setRoughnessFactor(roughness)
  }
  for (const { id, glb, origin, solids, mass, com, inertia, material } of spec.parts) {
    const mesh = doc.createMesh(id + '_surface')
    for (const solid of solids) {
      const geometry = solid.kind === 'box'
        ? new BoxGeometry(solid.size[0], solid.size[2], solid.size[1])
        : new CylinderGeometry(solid.radius, solid.radius, solid.height, 48)
      geometry.translate(...yUp(solid.center))
      mesh.addPrimitive(doc.createPrimitive().setMaterial(finishes[solid.material])
        .setAttribute('POSITION', attribute('VEC3', geometry.attributes.position.array))
        .setAttribute('NORMAL', attribute('VEC3', geometry.attributes.normal.array))
        .setIndices(attribute('SCALAR', geometry.index.array)))
    }
    scene.addChild(doc.createNode(glb).setMesh(mesh).setTranslation(yUp(origin))
      .setExtras({ id, mass, com, inertia, material, contract_sha256: signature, source: 'contract preview' }))
  }
  return doc
}

function inspect(doc) {
  const nodes = doc.getRoot().listNodes()
  if (nodes.length !== spec.parts.length) throw Error('Unexpected GLB node count')
  const result = {}
  for (const part of spec.parts) {
    const node = nodes.find(n => n.getName() === part.glb)
    const extras = node?.getExtras()
    if (!node?.getMesh() || extras.id !== part.id || extras.contract_sha256 !== signature ||
        !yUp(part.origin).every((v, i) => Math.abs(node.getWorldTranslation()[i] - v) < 1e-6)) {
      throw Error('Invalid or stale GLB node: ' + part.id)
    }
    result[part.id] = { ...getBounds(node), origin: node.getWorldTranslation(), extras }
  }
  return result
}

function textures(doc) {
  const images = doc.getRoot().listTextures()
  const probe = spawnSync('toktx', ['--version'])
  if (probe.error?.code === 'ENOENT') return 'toktx is absent. Keep PNG/WebP images.'
  if (probe.error) throw probe.error
  if (!images.length) return 'No images in this asset.'
  // The Blender asset uses a linear PNG occlusion atlas.
  for (const [index, image] of images.entries()) {
    if (image.getMimeType() !== 'image/png') throw Error('Expected the Blender AO PNG')
    const input = resolve(output, 'ao-' + index + '.png')
    const dest = resolve(output, 'ao-' + index + '.ktx2')
    writeFileSync(input, image.getImage())
    execFileSync('toktx', ['--t2', '--encode', 'uastc', '--genmipmap', '--assign_oetf', 'linear',
      '--assign_primaries', 'none', dest, input], { stdio: 'inherit' })
    image.setImage(readFileSync(dest)).setMimeType('image/ktx2')
  }
  doc.createExtension(KHRTextureBasisu).setRequired(true)
  return 'KTX2 UASTC'
}

async function optimize(usePreview) {
  mkdirSync(output, { recursive: true })
  const raw = usePreview ? await io.writeBinary(await preview()) : readFileSync(resolve(root, 'build/asset/gripper.glb'))
  const doc = await io.readBinary(raw)
  inspect(doc)
  doc.setLogger(new Logger(Logger.Verbosity.WARN))
  await doc.transform(dedup(), weld(), simplify({
    simplifier: MeshoptSimplifier, ratio: 0.85, error: 0.0005, lockBorder: true,
  }), reorder({ encoder: MeshoptEncoder, target: 'size' }))
  // Keep float positions. Quantizing them with the meshopt() preset rebases joint pivots.
  doc.createExtension(EXTMeshoptCompression).setRequired(true)
  const texture = textures(doc)
  const encoded = await io.writeBinary(doc)
  const decoded = inspect(await io.readBinary(encoded))
  if (encoded.length >= 5_000_000) throw Error('GLB exceeds the 5 MB budget')
  for (const folder of ['artifacts', 'web/public/assets']) {
    mkdirSync(resolve(root, folder), { recursive: true })
    writeFileSync(resolve(root, folder, 'gripper.opt.glb'), encoded)
  }
  const report = { source: decoded.base.extras.source, bytes_before: raw.length, bytes_after: encoded.length,
    meshopt: true, texture, contract_sha256: signature }
  writeFileSync(resolve(output, 'report.json'), JSON.stringify(report, null, 2) + '\n')
  console.log(report)
}

if (process.argv[2] === '--inspect') {
  console.log(JSON.stringify(inspect(await io.read(process.argv[3]))))
} else {
  await optimize(process.argv[2] === '--preview')
}

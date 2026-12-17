// Build the production hall from Blender, or an explicit portable preview from the same parts.
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'
import { textures, verifyTextures } from './textures.mjs'

const root = fileURLToPath(new URL('../', import.meta.url))
const require = createRequire(new URL('../web/package.json', import.meta.url))
const { Document, NodeIO, Logger } = require('@gltf-transform/core')
const { ALL_EXTENSIONS, EXTMeshoptCompression, EXTMeshGPUInstancing } = require('@gltf-transform/extensions')
const { dedup, weld, reorder } = require('@gltf-transform/functions')
const { MeshoptEncoder, MeshoptDecoder } = await import(require.resolve('meshoptimizer'))
const sharp = require('sharp')
const layout = readFileSync(resolve(root, 'scene/layout.json'))
const signature = createHash('sha256').update(layout).digest('hex')
const file = 'hall.opt.glb'
const budget = 5_000_000
const io = new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({
  'meshopt.encoder': MeshoptEncoder, 'meshopt.decoder': MeshoptDecoder,
})
await Promise.all([MeshoptEncoder.ready, MeshoptDecoder.ready])
const up = ([x, y, z]) => [x, z, -y]
function attribute(doc, type, array) {
  return doc.createAccessor().setType(type).setBuffer(doc.getRoot().listBuffers()[0]).setArray(array)
}

async function preview() {
  const { BufferGeometry, Float32BufferAttribute } = await import('../web/node_modules/three/build/three.module.js')
  const kit = JSON.parse(execFileSync(process.env.PYTHON || resolve(root, '.venv/bin/python'),
    ['-m', 'scene.mesh'], { cwd: root, maxBuffer: 32 * 1024 * 1024 }))
  const doc = new Document()
  const scene = doc.createScene('Hall')
  doc.getRoot().setDefaultScene(scene)
  doc.createBuffer()
  const materials = {}
  for (const [name, [r, g, b, metal, rough, light, alpha]] of Object.entries(kit.materials)) {
    materials[name] = doc.createMaterial(name).setBaseColorFactor([r, g, b, alpha])
      .setMetallicFactor(metal).setRoughnessFactor(rough).setDoubleSided(name === 'mesh')
      .setAlphaMode(alpha < 1 ? 'BLEND' : 'OPAQUE')
      .setEmissiveFactor([r, g, b].map(v => Math.min(1, v*light)))
  }
  const meshes = {}
  for (const [name, groups] of Object.entries(kit.prototypes)) {
    const mesh = meshes[name] = doc.createMesh(name)
    for (const [mat, [points, triangles]] of Object.entries(groups)) {
      const geometry = new BufferGeometry()
      const coords = points.map(up)
      geometry.setAttribute('position', new Float32BufferAttribute(triangles.flat().flatMap(i => coords[i]), 3))
      geometry.computeVertexNormals()
      mesh.addPrimitive(doc.createPrimitive().setMaterial(materials[mat])
        .setAttribute('POSITION', attribute(doc, 'VEC3', geometry.attributes.position.array))
        .setAttribute('NORMAL', attribute(doc, 'VEC3', geometry.attributes.normal.array)))
    }
  }
  for (const { at, flip, ...meta } of kit.instances) {
    scene.addChild(doc.createNode(meta.id).setTranslation(up(at)).setRotation(flip ? [0, 1, 0, 0] : [0, 0, 0, 1])
      .setMesh(meshes[meta.part]).setExtras({ ...meta, layout_sha256: kit.layout_sha256 }))
  }
  return doc
}

// Supply a deterministic, tileable fine grain on both paths. Keep Blender's AO UVs.
async function concrete(doc) {
  const floor = doc.getRoot().listNodes().find(n => n.getExtras().part === 'floor')
  const prim = floor.getMesh().listPrimitives()[0]
  const material = prim.getMaterial()
  const position = prim.getAttribute('POSITION')
  const uv = new Float32Array(position.getCount()*2)
  const index = prim.getAttribute('TEXCOORD_0') ? 1 : 0
  for (let i = 0; i < position.getCount(); i++) {
    const [x, , z] = position.getElement(i, [])
    uv.set([x * .5, z * .5], i*2)
  }
  prim.setAttribute('TEXCOORD_' + index, attribute(doc, 'VEC2', uv))
  for (const normal of [false, true]) {
    let seed = 37
    const noise = () => (seed = seed * 16807 % 2147483647) / 2147483647
    const data = Buffer.alloc(256*256*3)
    for (let i = 0; i < data.length; i += 3) {
      const x = i/3 % 256 * Math.PI/128
      const y = Math.floor(i/768) * Math.PI/128
      const v = 220 + noise()*20 + 4*Math.sin(2*x+Math.sin(y))*Math.cos(3*y-x)
        + 3*Math.sin(7*x-8*y)*Math.sin(11*y+2*x)
      data.set(normal ? [125+noise()*6, 125+noise()*6, 255] : [v, v, v], i)
    }
    const png = await sharp(data, { raw: { width: 256, height: 256, channels: 3 } }).png().toBuffer()
    const image = doc.createTexture(normal ? 'Concrete normal' : 'Concrete aggregate')
      .setImage(png).setMimeType('image/png')
    if (normal) material.setNormalTexture(image).getNormalTextureInfo().setTexCoord(index)
    else material.setBaseColorTexture(image).getBaseColorTextureInfo().setTexCoord(index)
  }
}

function batch(doc) {
  // Keep each movable door as a node. Retain the mapping from instance index to equipment ID.
  const ext = doc.createExtension(EXTMeshGPUInstancing).setRequired(true)
  const groups = new Map()
  for (const node of doc.getRoot().listNodes()) {
    if (!node.getMesh()) continue
    const { layer, layout_sha256, part } = node.getExtras()
    if (layout_sha256 !== signature || !part) throw Error('Stale Blender scene')
    if (['hinged', 'sliding', 'wall'].includes(layer)) continue
    if (!groups.has(node.getMesh())) groups.set(node.getMesh(), [])
    groups.get(node.getMesh()).push(node)
  }
  for (const [mesh, nodes] of groups) {
    if (nodes.length < 2) continue
    const { layer, part } = nodes[0].getExtras()
    const instances = ext.createInstancedMesh()
    for (const [key, type, getter] of [
      ['TRANSLATION', 'VEC3', 'getWorldTranslation'], ['ROTATION', 'VEC4', 'getWorldRotation'],
      ['SCALE', 'VEC3', 'getWorldScale'],
    ]) {
      instances.setAttribute(key, attribute(doc, type, Float32Array.from(nodes.flatMap(n => n[getter]()))))
    }
    const metadata = nodes.map(n => n.getExtras())
    const ids = metadata.map(m => m.id)
    const extras = { ids, layer, part }
    if (metadata.some(m => m.parent)) extras.parents = metadata.map(m => m.parent)
    if (metadata.some(m => m.u)) extras.units = metadata.map(m => m.u)
    doc.getRoot().getDefaultScene().addChild(doc.createNode('Batch-' + part).setMesh(mesh)
      .setExtras(extras).setExtension('EXT_mesh_gpu_instancing', instances))
    for (const node of nodes) node.dispose()
  }
}

// Check the decoded instance attributes independently of the Python assembly.
// A batch node has no transform of its own. Quaternion signs are equivalent.
function verifyElevations(nodes, plan) {
  const expected = new Map()
  for (const row of plan.rows) {
    const sign = row.facing === '+X' ? 1 : -1
    const rotation = sign > 0 ? [0, 0, 0, 1] : [0, 1, 0, 0]
    for (const p of row.positions) {
      expected.set(p.id, { translation: up(p.at), rotation, part: p.kind })
      const [x, y, z] = p.at
      for (const item of p.elevation || []) {
        const at = [x + sign*(plan.rack.depth/2 - .048), y, z + .065 + (item.u-1)*.04445]
        expected.set(item.id, { translation: up(at), rotation, part: item.kind, parent: p.id, u: item.u })
      }
    }
  }
  const near = (v, w) => v.length === w.length && v.every((x, i) => Math.abs(x-w[i]) < 1e-5)
  for (const node of nodes) {
    const meta = node.getExtras()
    const batch = node.getExtension('EXT_mesh_gpu_instancing')
    if (batch) {
      if (!Array.isArray(meta.ids) || ['TRANSLATION', 'ROTATION', 'SCALE'].some(
        name => batch.getAttribute(name)?.getCount() !== meta.ids.length)) throw Error('Instance count mismatch')
      if (!near(node.getWorldMatrix(), [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1])) throw Error('Moved batch')
    }
    for (const [i, id] of (batch ? meta.ids : [meta.id]).entries()) {
      const item = expected.get(id)
      if (!item) continue
      const at = batch ? batch.getAttribute('TRANSLATION').getElement(i, []) : node.getWorldTranslation()
      const q = batch ? batch.getAttribute('ROTATION').getElement(i, []) : node.getWorldRotation()
      const scale = batch ? batch.getAttribute('SCALE').getElement(i, []) : node.getWorldScale()
      const parent = batch ? meta.parents?.[i] : meta.parent
      const u = batch ? meta.units?.[i] : meta.u
      if (!node.getMesh() || meta.part !== item.part || parent !== item.parent || u !== item.u ||
          !near(at, item.translation) || !near(scale, [1, 1, 1]) ||
          !(near(q, item.rotation) || near(q, item.rotation.map(v => -v)))) {
        throw Error('Invalid rack or elevation transform for ' + id)
      }
      expected.delete(id)
    }
  }
  if (expected.size) throw Error('Missing placement ' + expected.keys().next().value)
}

export function inspect(doc) {
  const nodes = doc.getRoot().listNodes()
  const scene = doc.getRoot().getDefaultScene().getExtras()
  const ids = nodes.flatMap(n => n.getExtras().ids || [n.getExtras().id])
  const groups = nodes.filter(n => n.getExtension('EXT_mesh_gpu_instancing'))
  if (scene.layout_sha256 !== signature || !groups.length || ids.some(id => !id)
      || ids.length !== new Set(ids).size) throw Error('Invalid layout or instance IDs')
  verifyElevations(nodes, JSON.parse(layout))
  return { ...scene, batches: groups.length, placements: ids.length, textures: verifyTextures(doc) }
}

function checkSize(bytes) {
  if (!bytes || bytes >= budget) throw Error('Hall must be below 5 MB')
}

async function build(usePreview) {
  const raw = usePreview ? await io.writeBinary(await preview()) : readFileSync(resolve(root, 'build/asset/hall.glb'))
  const doc = await io.readBinary(raw)
  doc.setLogger(new Logger(Logger.Verbosity.WARN))
  const source = usePreview ? 'Parametric preview' : 'FreeCAD + Blender'
  doc.getRoot().getDefaultScene().setExtras({ source, layout_sha256: signature })
  if (!usePreview && !doc.getRoot().listMaterials().some(m => m.getOcclusionTexture())) throw Error('Missing AO')
  await concrete(doc)
  // CPU and login nodes share geometry but need distinct part names when batched.
  await doc.transform(dedup({ keepUniqueNames: true }), weld(), reorder({ encoder: MeshoptEncoder, target: 'size' }))
  batch(doc)
  doc.createExtension(EXTMeshoptCompression).setRequired(true)
  await textures(doc)
  const encoded = await io.writeBinary(doc)
  checkSize(encoded.length)
  const report = { ...inspect(await io.readBinary(encoded)), meshopt: true, bytes_before: raw.length,
    bytes_after: encoded.length, budget }
  for (const folder of ['artifacts', 'web/public/assets']) {
    mkdirSync(resolve(root, folder), { recursive: true })
    writeFileSync(resolve(root, folder, file), encoded)
  }
  mkdirSync(resolve(root, 'build/optimize'), { recursive: true })
  writeFileSync(resolve(root, 'build/optimize/hall.json'), JSON.stringify(report, null, 2) + '\n')
  console.log(report)
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  if (process.argv[2] === '--inspect') {
    const data = readFileSync(process.argv[3])
    checkSize(data.length)
    console.log(JSON.stringify(inspect(await io.readBinary(data))))
  } else await build(process.argv[2] === '--preview')
}

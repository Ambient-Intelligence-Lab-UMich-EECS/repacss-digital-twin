// Resolve both encoders from the one locked web dependency tree.
import { createRequire } from 'node:module'
import { encodeToKTX2 } from '../web/node_modules/ktx2-encoder/dist/node/index.js'

const require = createRequire(new URL('../web/package.json', import.meta.url))
const sharp = require('sharp')
const { listTextureSlots } = require('@gltf-transform/functions')
const { KHRTextureBasisu } = require('@gltf-transform/extensions')
const { read, KHR_DF_MODEL_UASTC, KHR_DF_MODEL_ETC1S } = require('ktx-parse')

async function imageDecoder(buffer) {
  const { data, info } = await sharp(buffer).toColourspace('srgb').ensureAlpha().raw()
    .toBuffer({ resolveWithObject: true })
  return { data, width: info.width, height: info.height }
}

export function verifyTextures(doc) {
  const images = doc.getRoot().listTextures()
  if (!images.length) throw Error('No texture in production asset')
  return images.map(image => {
    const slots = listTextureSlots(image)
    const srgb = slots.some(s => /baseColorTexture|emissiveTexture/i.test(s))
    const container = read(image.getImage())
    const descriptor = container.dataFormatDescriptor[0]
    if (!slots.length || image.getMimeType() !== 'image/ktx2' ||
        descriptor.colorModel !== (srgb ? KHR_DF_MODEL_ETC1S : KHR_DF_MODEL_UASTC) ||
        descriptor.transferFunction !== (srgb ? 2 : 1) || !container.levels[0]?.levelData.length) {
      throw Error('Invalid KTX2 texture for ' + slots)
    }
    return { slots, codec: srgb ? 'ETC1S' : 'UASTC', levels: container.levels.length }
  })
}

export async function textures(doc) {
  for (const image of doc.getRoot().listTextures()) {
    const slots = listTextureSlots(image)
    const srgb = slots.some(s => /baseColorTexture|emissiveTexture/i.test(s))
    const normal = slots.includes('normalTexture')
    if (srgb && normal) throw Error('Separate normal and colour textures before encoding')
    const result = await encodeToKTX2(image.getImage(), {
      imageDecoder, isUASTC: !srgb, isNormalMap: normal, isPerceptual: srgb,
      isSetKTX2SRGBTransferFunc: srgb, generateMipmap: true, needSupercompression: !srgb,
      qualityLevel: 210,
    })
    image.setImage(result).setMimeType('image/ktx2')
  }
  doc.createExtension(KHRTextureBasisu).setRequired(true)
  return verifyTextures(doc)
}

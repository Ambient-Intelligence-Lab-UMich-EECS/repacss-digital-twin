// Static hosts can redirect individual files without changing the JS bundle.
const json = globalThis.document?.getElementById?.('asset-map')?.textContent
const urls: Record<string, string> = json ? JSON.parse(json) : {}

export const hallFile = import.meta.env?.VITE_HALL_FILE ?? 'hall.opt.glb'
export const facilityFile = import.meta.env?.VITE_FACILITY_FILE ?? 'facility.jsonl'

export function assetUrl(file: string) {
  // Accept the same short keys as make_artifact.py in the normal app too.
  const key = file.replace(/\.(?:opt\.)?(?:glb|jsonl)$/, '')
  return urls[file] ?? urls[key] ?? (import.meta.env?.BASE_URL ?? './') + 'assets/' + file
}

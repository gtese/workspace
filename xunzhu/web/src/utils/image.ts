/** 上传前压缩：长边 ≤2000px、JPEG q0.85（保留原图用于确认卡对照的另存由页面负责） */

export const MAX_IMAGE_EDGE = 2000
export const JPEG_QUALITY = 0.85

export function formatBytes(bytes?: number): string {
  const n = Number(bytes || 0)
  if (!Number.isFinite(n) || n <= 0) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => reject(new Error('图片解码失败，请换一张或改用 JPG/PNG 格式'))
    img.src = url
  })
}

function renameToJpg(name: string): string {
  const base = (name || 'photo').replace(/\.[^.]+$/, '')
  return `${base || 'photo'}.jpg`
}

export async function compressImage(
  file: File,
  maxEdge = MAX_IMAGE_EDGE,
  quality = JPEG_QUALITY
): Promise<File> {
  if (!file || !file.type.startsWith('image/')) {
    throw new Error('仅支持图片文件')
  }
  // GIF 有动画，直接保留原文件不重编码
  if (file.type === 'image/gif') return file

  const objectUrl = URL.createObjectURL(file)
  try {
    const img = await loadImage(objectUrl)
    const width = img.naturalWidth || img.width
    const height = img.naturalHeight || img.height
    if (!width || !height) throw new Error('图片尺寸异常')

    const scale = Math.min(1, maxEdge / Math.max(width, height))
    const targetW = Math.max(1, Math.round(width * scale))
    const targetH = Math.max(1, Math.round(height * scale))

    const canvas = document.createElement('canvas')
    canvas.width = targetW
    canvas.height = targetH
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('当前浏览器不支持图片压缩')
    ctx.fillStyle = '#ffffff'
    ctx.fillRect(0, 0, targetW, targetH)
    ctx.drawImage(img, 0, 0, targetW, targetH)

    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, 'image/jpeg', quality)
    )
    if (!blob) throw new Error('图片压缩失败')
    return new File([blob], renameToJpg(file.name), {
      type: 'image/jpeg',
      lastModified: Date.now()
    })
  } finally {
    URL.revokeObjectURL(objectUrl)
  }
}

/** 读取为 ObjectURL（页面卸载时自行 revoke） */
export function previewUrl(file: File): string {
  return URL.createObjectURL(file)
}

const SHA_CHUNK = 4 * 1024 * 1024

/** 用 FileReader 读取分片：兼容老 WebView / jsdom 中没有 Blob.arrayBuffer 的环境。 */
function readChunk(blob: Blob): Promise<Uint8Array> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer))
    reader.onerror = () => reject(reader.error || new Error('读取文件分片失败'))
    reader.readAsArrayBuffer(blob)
  })
}

function toHex(bytes: Uint8Array): string {
  return Array.from(bytes)
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('')
}

async function sha256WithWasm(file: File): Promise<string> {
  const { createSHA256 } = await import('hash-wasm')
  const hasher = await createSHA256()
  hasher.init()
  for (let offset = 0; offset < file.size; offset += SHA_CHUNK) {
    hasher.update(await readChunk(file.slice(offset, offset + SHA_CHUNK)))
  }
  return hasher.digest('hex')
}

/** 纯 JS 回退：Feishu WebView / CSP 禁用 WebAssembly 时仍能算 1GB 文件的 SHA-256。 */
async function sha256WithJs(file: File): Promise<string> {
  const { sha256 } = await import('@noble/hashes/sha2.js')
  const hasher = sha256.create()
  for (let offset = 0; offset < file.size; offset += SHA_CHUNK) {
    hasher.update(await readChunk(file.slice(offset, offset + SHA_CHUNK)))
  }
  return toHex(hasher.digest())
}

export async function fileSha256(file: File): Promise<string> {
  // 1GB 教材不能整文件读入内存：分片增量计算
  try {
    return await sha256WithWasm(file)
  } catch (wasmError) {
    console.warn('[xunzhu] WebAssembly 校验不可用，改用纯 JS 计算', wasmError)
  }
  try {
    return await sha256WithJs(file)
  } catch (jsError) {
    console.error('[xunzhu] 文件校验失败', jsError)
    throw new Error('计算文件校验值失败：浏览器限制了 WebAssembly，请刷新页面或更换浏览器后重试')
  }
}

/** 从文件名猜测教材信息（避免管理员重复填写） */
export function guessTextbookMeta(filename: string): {
  title?: string
  subject?: string
  grade?: string
  edition?: string
  volume?: string
} {
  const name = (filename || '').replace(/\.pdf$/i, '')
  const meta: any = { title: name }
  if (/数学/.test(name)) meta.subject = '数学'
  else if (/物理/.test(name)) meta.subject = '物理'
  else if (/化学/.test(name)) meta.subject = '化学'
  const grade = name.match(/(高一|高二|高三|初一|初二|初三|七年级|八年级|九年级)/)
  if (grade) meta.grade = grade[1]
  if (/人教/.test(name)) meta.edition = '人教版'
  else if (/苏教/.test(name)) meta.edition = '苏教版'
  else if (/北师/.test(name)) meta.edition = '北师大版'
  if (/必修一|必修1/.test(name)) meta.volume = '必修一'
  else if (/必修二|必修2/.test(name)) meta.volume = '必修二'
  else if (/上册/.test(name)) meta.volume = '上册'
  else if (/下册/.test(name)) meta.volume = '下册'
  return meta
}

/** 本会话内保留上传原图的预览 URL，供确认卡「原图对照」使用（刷新后回退到后端 image_urls） */

const originals = new Map<string, string[]>()

export function putExerciseOriginals(id: number | string, urls: string[]): void {
  const key = String(id)
  const old = originals.get(key)
  if (old) old.forEach((url) => URL.revokeObjectURL(url))
  originals.set(key, urls)
}

export function getExerciseOriginals(id: number | string): string[] {
  return originals.get(String(id)) || []
}

export function clearExerciseOriginals(id: number | string): void {
  const key = String(id)
  const old = originals.get(key)
  if (old) old.forEach((url) => URL.revokeObjectURL(url))
  originals.delete(key)
}

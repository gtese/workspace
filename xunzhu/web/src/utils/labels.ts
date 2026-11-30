/** 后端枚举 → 中文文案 */
export const EXERCISE_STATUS: Record<string, string> = {
  uploaded: '已上传',
  ocr_ready: '待确认',
  confirmed: '已确认',
  analyzing: '讲解生成中',
  done: '已完成',
  failed: '生成失败',
  deleted: '已删除'
}

export const TEXTBOOK_STATUS: Record<string, string> = {
  pending: '待解析',
  parsing: '解析中',
  ready: '可用',
  failed: '解析失败',
  deleted: '已下线'
}

export const JOB_STATUS: Record<string, string> = {
  queued: '排队中',
  running: '处理中',
  done: '已完成',
  failed: '失败'
}

export const STAGE_LABELS: Record<string, string> = {
  ocr: '识别题目',
  retrieval: '检索教材',
  generating: '生成讲解',
  upload: '接收文件'
}

export function labelOf(map: Record<string, string>, key?: string): string {
  if (!key) return '—'
  return map[key] || key
}

export function exerciseStatusType(status?: string): 'primary' | 'success' | 'warning' | 'danger' | 'default' {
  switch (status) {
    case 'done':
      return 'success'
    case 'failed':
      return 'danger'
    case 'analyzing':
      return 'primary'
    case 'ocr_ready':
    case 'uploaded':
      return 'warning'
    default:
      return 'default'
  }
}

export function textbookStatusType(status?: string): 'primary' | 'success' | 'warning' | 'danger' | 'default' {
  switch (status) {
    case 'ready':
      return 'success'
    case 'parsing':
      return 'primary'
    case 'failed':
      return 'danger'
    case 'pending':
      return 'warning'
    default:
      return 'default'
  }
}

export function reviewResultLabel(result: string): string {
  return (
    { again: '忘记', hard: '困难', good: '掌握', easy: '简单' } as Record<string, string>
  )[result] || result
}

/** 与 docs/09 §5 对齐的宽松类型（后端字段多，前端只约束用到的部分） */

export interface TokenPair {
  access_token: string
  refresh_token: string
  token_type?: string
  expires_in?: number
}

export interface User {
  id: number | string
  name?: string
  username?: string | null
  nickname?: string
  role?: 'student' | 'parent' | 'admin' | string
  grade?: string
  edition?: string
  status?: string
  feishu_open_id?: string
  relation?: string
  [key: string]: any
}

export interface Citation {
  chunk_id?: number | string
  textbook_id?: number | string
  textbook_title?: string
  subject?: string
  quote?: string
  page_no?: number | string
  heading_path?: string[] | string
  [key: string]: any
}

export interface Question {
  no: number
  stem: string
  student_answer?: string
  bbox?: any
  confidence?: number
  [key: string]: any
}

export interface Step {
  no?: number
  title?: string
  content_md?: string
  citation?: any
  [key: string]: any
}

export interface Attempt {
  id: number | string
  exercise_id?: number | string
  q_no?: number
  stem?: string
  student_ans?: string
  correct_ans?: string
  is_correct?: boolean
  analysis_md?: string
  steps?: Step[]
  citations?: Citation[]
  audio_url?: string | null
  kp_tags?: string[]
  [key: string]: any
}

export interface Exercise {
  id: number | string
  status?: string
  image_urls?: string[]
  ocr_text?: string
  questions?: Question[]
  attempts?: Attempt[]
  created_at?: string
  [key: string]: any
}

export interface Textbook {
  id: number | string
  title?: string
  subject?: string
  grade?: string
  edition?: string
  volume?: string
  status?: string
  page_count?: number
  pages_done?: number
  pages_total?: number
  chunks?: number
  [key: string]: any
}

export interface Job {
  id: string
  kind?: string
  ref_id?: number | string
  status?: 'queued' | 'running' | 'done' | 'failed' | string
  progress?: number
  total?: number
  error?: string
  result?: any
}

export interface Mistake {
  id: number | string
  attempt_id?: number | string
  kp_id?: number | string
  kp_name?: string
  subject?: string
  stem?: string
  analysis_md?: string
  mastered?: boolean
  due_at?: string
  next_review_at?: string
  review_count?: number
  created_at?: string
  citations?: Citation[]
  [key: string]: any
}

export interface Invite {
  id?: number | string
  code?: string
  used?: boolean
  used_by?: number | string
  expires_at?: string
  created_at?: string
  student_id?: number | string
  [key: string]: any
}

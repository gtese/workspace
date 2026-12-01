<template>
  <div class="page admin-textbooks">
    <van-nav-bar title="教材管理" left-arrow fixed placeholder @click-left="router.back()">
      <template #right>
        <span class="nav-action" @click="openUpload">上传</span>
      </template>
    </van-nav-bar>

    <header class="tb-head">
      <div>
        <h1 class="page-title">教材</h1>
        <p class="page-sub">PDF 分片上传（8MB，单册 ≤1GB）· 断点续传 · 解析进度</p>
      </div>
    </header>

    <div v-if="actionError" class="inline-warn">
      <van-icon name="warning-o" />
      <span class="grow">{{ actionError }}</span>
      <button type="button" class="text-btn" @click="actionError = ''">关闭</button>
    </div>

    <StateView
      :state="listState"
      :description="listState === 'error' || listState === 'offline' ? listError : '还没有教材，先上传一本 PDF'"
      action-text="上传教材"
      :skeleton-rows="5"
      @retry="loadList()"
      @action="openUpload"
    >
      <template #loading>
        <div class="card"><van-skeleton title :row="4" animate /></div>
        <div class="card"><van-skeleton :row="3" animate /></div>
      </template>

      <template v-if="listState === 'ready'">
        <article v-for="book in textbooks" :key="book.id" class="card book-card">
          <div class="row-between">
            <div class="book-title">{{ book.title || `教材 #${book.id}` }}</div>
            <van-tag :type="textbookStatusType(book.status)" plain>
              {{ labelOf(TEXTBOOK_STATUS, book.status) }}
            </van-tag>
          </div>
          <div class="book-meta small muted">
            {{ [book.subject, book.grade, book.edition, book.volume].filter(Boolean).join(' · ') || '未填写学科/年级' }}
          </div>

          <div v-if="book.status === 'parsing' || book.pages_total" class="book-progress">
            <div class="row-between small">
              <span>解析进度</span>
              <span class="muted">{{ book.pages_done ?? 0 }} / {{ book.pages_total ?? book.page_count ?? '—' }} 页</span>
            </div>
            <van-progress
              :percentage="bookPercent(book)"
              :show-pivot="false"
              stroke-width="5"
              color="#2f6fed"
              track-color="var(--xz-fill)"
            />
          </div>

          <div class="book-stats small muted">
            <span>页数 {{ book.page_count ?? '—' }}</span>
            <span>切片 {{ book.chunks ?? '—' }}</span>
            <span v-if="parseCost(book) !== null">成本 ¥{{ parseCost(book) }}</span>
          </div>

          <div v-if="book.status === 'failed' && parseError(book)" class="book-error small">
            {{ parseError(book) }}
          </div>

          <div class="book-actions">
            <van-button
              v-if="book.status === 'failed' || book.status === 'pending'"
              size="mini"
              round
              type="primary"
              plain
              @click="startParse(book)"
            >
              开始解析
            </van-button>
            <van-button v-else size="mini" round plain @click="startParse(book)">重跑解析</van-button>
            <van-button size="mini" round plain @click="openPageRetry(book)">单页重试</van-button>
            <van-button size="mini" round plain type="danger" @click="removeBook(book)">下线</van-button>
          </div>
        </article>
      </template>
    </StateView>

    <!-- 上传弹层 -->
    <van-popup
      v-model:show="showUpload"
      position="bottom"
      round
      :style="{ height: '88%' }"
      :close-on-click-overlay="!uploadBusy"
      teleport="body"
      @closed="onUploadClosed"
    >
      <div class="upload-sheet">
        <div class="upload-head">
          <div>
            <div class="upload-title">上传教材 PDF</div>
            <div class="small muted">单册上限 1GB，分片 8MB，失败可续传</div>
          </div>
          <van-icon name="cross" size="20" @click="closeUpload" />
        </div>

        <div class="upload-body">
          <section class="card">
            <button type="button" class="file-pick" :disabled="uploadBusy" @click="pickFile">
              <van-icon name="description" size="26" />
              <span v-if="selectedFile" class="file-picked ellipsis">{{ selectedFile.name }}</span>
              <span v-else>选择 PDF 文件</span>
            </button>
            <p v-if="selectedFile" class="small muted file-size">
              {{ formatBytes(selectedFile.size) }}
              <span v-if="resumeInfo"> · 检测到未完成上传（{{ resumeInfo.uploadedParts.length }}/{{ resumeInfo.indices.length }} 片），继续上传会接着传</span>
            </p>
            <p v-if="hashLoading" class="small muted"><van-loading size="14" /> 正在计算文件校验值…</p>
            <input ref="fileInput" type="file" accept="application/pdf,.pdf" class="hidden-input" @change="onFileChange" />
          </section>

          <section class="card">
            <van-field v-model="form.title" label="标题" placeholder="如：高一物理必修一" maxlength="80" />
            <van-field v-model="form.subject" label="学科" placeholder="数学 / 物理 / 化学" maxlength="20" />
            <van-field v-model="form.grade" label="年级" placeholder="如：高一" maxlength="20" />
            <van-field v-model="form.edition" label="版本" placeholder="如：人教版（选填）" maxlength="20" />
            <van-field v-model="form.volume" label="册次" placeholder="如：必修一（选填）" maxlength="20" />
          </section>

          <section v-if="phase !== 'idle'" class="card">
            <div class="row-between small">
              <span>{{ phaseLabel }}</span>
              <span class="muted">{{ progressPercent }}%</span>
            </div>
            <van-progress
              :percentage="progressPercent"
              :show-pivot="false"
              stroke-width="6"
              color="#2f6fed"
              track-color="var(--xz-fill)"
              class="upload-progress"
            />
            <p v-if="phase === 'uploading'" class="small muted">
              已上传 {{ uploadedParts.length }} / {{ partIndices.length }} 片
            </p>
            <p v-if="phase === 'parsing'" class="small muted">
              {{ jobStatus ? labelOf(JOB_STATUS, jobStatus) : '解析中' }}
              <span v-if="jobTotal"> · {{ jobProgress }} / {{ jobTotal }} 页</span>
            </p>
            <p v-if="phase === 'done'" class="small success-text">
              <van-icon name="passed" /> 上传完成，解析任务已入队
            </p>
          </section>

          <div v-if="uploadError" class="inline-error">
            <van-icon name="warning-o" />
            <span class="grow">{{ uploadError }}</span>
            <button
              v-if="phase === 'error' && canResume"
              type="button"
              class="text-btn"
              @click="resumeUpload"
            >
              继续上传
            </button>
          </div>

          <div class="upload-actions">
            <van-button
              v-if="phase !== 'done'"
              block
              round
              type="primary"
              :loading="uploadBusy"
              :disabled="!selectedFile || !formValid || uploadBusy"
              @click="startUpload"
            >
              {{ resumeInfo ? '继续上传' : '开始上传' }}
            </van-button>
            <van-button v-else block round type="primary" @click="closeUpload">完成</van-button>
          </div>
        </div>
      </div>
    </van-popup>

    <!-- 单页重试弹层 -->
    <van-popup v-model:show="showPageRetry" position="bottom" round teleport="body">
      <div class="page-retry-sheet">
        <div class="upload-title">单页重试</div>
        <p class="small muted">重新解析指定页，已成功的页不会重复处理。</p>
        <van-field
          v-model="pageNoInput"
          type="digit"
          label="页码"
          placeholder="请输入要重试的页码"
          class="page-no-field"
        />
        <p v-if="pageRetryError" class="small error-text">{{ pageRetryError }}</p>
        <div class="row page-retry-actions">
          <van-button block round plain @click="showPageRetry = false">取消</van-button>
          <van-button
            block
            round
            type="primary"
            :loading="pageRetryLoading"
            :disabled="!pageNoInput"
            @click="submitPageRetry"
          >
            重试
          </van-button>
        </div>
      </div>
    </van-popup>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { showDialog } from 'vant'
import StateView from '@/components/StateView.vue'
import { jobApi, textbookApi } from '@/api'
import { errorText } from '@/api/client'
import { useOnline } from '@/composables/useOnline'
import type { Job, Textbook } from '@/api/types'
import { JOB_STATUS, TEXTBOOK_STATUS, labelOf, textbookStatusType } from '@/utils/labels'
import { asArray } from '@/utils/shape'
import { fileSha256, formatBytes, guessTextbookMeta } from '@/utils/image'

type Phase = 'idle' | 'hashing' | 'initing' | 'uploading' | 'completing' | 'parsing' | 'done' | 'error'

interface ResumeRecord {
  uploadId: string
  partSize: number
  indices: number[]
  uploadedParts: number[]
  filename: string
  size: number
  form: typeof emptyForm
}

const emptyForm = {
  title: '',
  subject: '',
  grade: '',
  edition: '',
  volume: ''
}

const router = useRouter()
const online = useOnline()

const textbooks = ref<Textbook[]>([])
const listLoading = ref(true)
const listError = ref('')
const actionError = ref('')

const showUpload = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)
const selectedFile = ref<File | null>(null)
const fileSha = ref('')
const hashLoading = ref(false)
const form = ref({ ...emptyForm })
const phase = ref<Phase>('idle')
const uploadError = ref('')
const uploadedParts = ref<number[]>([])
const partIndices = ref<number[]>([])
const MAX_TEXTBOOK_BYTES = 1024 * 1024 * 1024
const partSize = ref(8 * 1024 * 1024)
const chunkPercent = ref(0)
const uploadId = ref('')
const resumeInfo = ref<ResumeRecord | null>(null)
const jobId = ref('')
const jobStatus = ref('')
const jobProgress = ref(0)
const jobTotal = ref(0)

const showPageRetry = ref(false)
const pageRetryBook = ref<Textbook | null>(null)
const pageNoInput = ref('')
const pageRetryLoading = ref(false)
const pageRetryError = ref('')

let listPollTimer: number | null = null
let jobPollTimer: number | null = null
let chunkAbort = false

const uploadBusy = computed(() =>
  ['hashing', 'initing', 'uploading', 'completing', 'parsing'].includes(phase.value)
)
const canResume = computed(() => !!resumeInfo.value && !!selectedFile.value)
const formValid = computed(
  () =>
    !!selectedFile.value &&
    !!form.value.title.trim() &&
    !!form.value.subject.trim() &&
    !!form.value.grade.trim()
)

const listState = computed(() => {
  if (listLoading.value) return 'loading'
  if (listError.value) return online.value ? 'error' : 'offline'
  if (textbooks.value.length === 0) return 'empty'
  return 'ready'
})

const phaseLabel = computed(() => {
  switch (phase.value) {
    case 'hashing':
      return '计算校验值'
    case 'initing':
      return '初始化上传'
    case 'uploading':
      return '上传分片'
    case 'completing':
      return '合并分片'
    case 'parsing':
      return '解析中'
    case 'done':
      return '完成'
    case 'error':
      return '上传失败'
    default:
      return ''
  }
})

const progressPercent = computed(() => {
  if (phase.value === 'done') return 100
  if (phase.value === 'parsing') {
    if (jobTotal.value > 0) return Math.max(1, Math.min(99, Math.round((jobProgress.value / jobTotal.value) * 100)))
    return 60
  }
  if (phase.value === 'completing') return 99
  if (phase.value === 'uploading') {
    const total = partIndices.value.length || 1
    const done = uploadedParts.value.length + chunkPercent.value / 100
    return Math.min(98, Math.round((done / total) * 100))
  }
  if (phase.value === 'initing') return 2
  if (phase.value === 'hashing') return 1
  return 0
})

function parseError(book: Textbook): string {
  const stats = (book as any).parse_stats || {}
  return String(stats.fatal_error || stats.chunks_error || (book as any).error || '')
}

function parseCost(book: Textbook): string | null {
  const stats = (book as any).parse_stats
  const value = stats?.cost_cny ?? (book as any).parse_cost_cny
  if (value === undefined || value === null) return null
  return Number(value).toFixed(2)
}

function bookPercent(book: Textbook): number {
  const total = Number(book.pages_total || book.page_count || 0)
  const done = Number(book.pages_done || 0)
  if (!total) return book.status === 'ready' ? 100 : 0
  return Math.min(100, Math.round((done / total) * 100))
}

function resumeKey(sha: string): string {
  return `xz.upload.${sha}`
}

function readResume(sha: string): ResumeRecord | null {
  try {
    const raw = localStorage.getItem(resumeKey(sha))
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (
      !parsed?.uploadId ||
      !Array.isArray(parsed.uploadedParts) ||
      !Array.isArray(parsed.indices)
    ) {
      return null
    }
    return parsed
  } catch {
    return null
  }
}

function saveResume(): void {
  if (!fileSha.value || !uploadId.value) return
  try {
    localStorage.setItem(
      resumeKey(fileSha.value),
      JSON.stringify({
        uploadId: uploadId.value,
        partSize: partSize.value,
        indices: partIndices.value,
        uploadedParts: uploadedParts.value,
        filename: selectedFile.value?.name || '',
        size: selectedFile.value?.size || 0,
        form: form.value
      })
    )
  } catch {
    // 存储不可用时仅影响续传
  }
}

function clearResume(): void {
  if (!fileSha.value) return
  try {
    localStorage.removeItem(resumeKey(fileSha.value))
  } catch {
    // ignore
  }
  resumeInfo.value = null
}

async function loadList(silent = false): Promise<void> {
  if (!silent) listLoading.value = true
  listError.value = ''
  try {
    const data = await textbookApi.list()
    const list = asArray<Textbook>(data, ['items', 'textbooks', 'data'])
    textbooks.value = list
    // 列表接口不返回页级进度/切片数；逐本补充详情（管理端教材量小）
    const targets = list.slice(0, 30)
    if (targets.length) {
      const details = await Promise.all(
        targets.map((book) => textbookApi.get(book.id).catch(() => null))
      )
      const detailMap = new Map<string, any>(
        details.filter(Boolean).map((detail: any) => [String(detail.id), detail])
      )
      textbooks.value = list.map((book) => {
        const detail = detailMap.get(String(book.id))
        return detail ? { ...book, ...detail } : book
      })
    }
    scheduleListPoll()
  } catch (err) {
    listError.value = errorText(err)
  } finally {
    listLoading.value = false
  }
}

function scheduleListPoll(): void {
  if (listPollTimer !== null) {
    window.clearTimeout(listPollTimer)
    listPollTimer = null
  }
  const hasParsing = textbooks.value.some(
    (book) => book.status === 'parsing' || book.status === 'pending'
  )
  if (!hasParsing) return
  listPollTimer = window.setTimeout(() => {
    listPollTimer = null
    loadList(true)
  }, 5000)
}

function openUpload(): void {
  if (!showUpload.value) {
    phase.value = 'idle'
    uploadError.value = ''
    selectedFile.value = null
    fileSha.value = ''
    resumeInfo.value = null
    uploadedParts.value = []
    partIndices.value = []
    jobId.value = ''
    jobStatus.value = ''
    jobProgress.value = 0
    jobTotal.value = 0
    form.value = { ...emptyForm }
    showUpload.value = true
  }
}

function pickFile(): void {
  if (uploadBusy.value) return
  fileInput.value?.click()
}

async function onFileChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!/\.pdf$/i.test(file.name) && file.type !== 'application/pdf') {
    uploadError.value = '请选择 PDF 文件'
    return
  }
  if (file.size === 0) {
    uploadError.value = '文件为空，请重新导出 PDF'
    return
  }
  if (file.size > MAX_TEXTBOOK_BYTES) {
    uploadError.value = '单册教材不能超过 1GB'
    return
  }
  selectedFile.value = file
  uploadError.value = ''
  phase.value = 'idle'
  const meta = guessTextbookMeta(file.name)
  form.value = {
    title: form.value.title || meta.title || file.name.replace(/\.pdf$/i, ''),
    subject: form.value.subject || meta.subject || '',
    grade: form.value.grade || meta.grade || '',
    edition: form.value.edition || meta.edition || '',
    volume: form.value.volume || meta.volume || ''
  }
  hashLoading.value = true
  try {
    fileSha.value = await fileSha256(file)
    const saved = readResume(fileSha.value)
    if (saved && saved.size === file.size) {
      resumeInfo.value = saved
      form.value = { ...saved.form, ...form.value, title: saved.form.title || form.value.title }
    } else {
      resumeInfo.value = null
    }
  } catch (err) {
    uploadError.value = errorText(err)
  } finally {
    hashLoading.value = false
  }
}

function resolvePartPlan(
  init: any,
  size: number
): { partSize: number; indices: number[] } {
  let sizePerPart = Number(init?.part_size) || 8 * 1024 * 1024
  // 容错：后端若以 MB 返回 8
  if (sizePerPart > 0 && sizePerPart < 1024) sizePerPart = sizePerPart * 1024 * 1024
  let indices: number[] = []
  const parts = init?.parts
  if (Array.isArray(parts) && parts.length) {
    if (parts.every((p: any) => typeof p === 'number')) {
      indices = parts.map((p: number) => Number(p))
    } else if (parts.every((p: any) => p && typeof p === 'object')) {
      indices = parts
        .map((p: any) => Number(p.part ?? p.index ?? p.part_no ?? p.part_number ?? p.no))
        .filter((n: number) => Number.isFinite(n))
    }
  }
  if (!indices.length) {
    const count =
      typeof parts === 'number' && parts > 0
        ? parts
        : Math.max(1, Math.ceil(size / sizePerPart))
    // 后端分片序号从 1 开始（textbooks.py: part < 1 or part > parts）
    indices = Array.from({ length: count }, (_, i) => i + 1)
  }
  indices = Array.from(new Set(indices)).sort((a, b) => a - b)
  return { partSize: sizePerPart, indices }
}

async function startUpload(): Promise<void> {
  if (uploadBusy.value || !selectedFile.value) return
  if (!fileSha.value) {
    uploadError.value = '文件校验值未就绪，请重新选择文件'
    return
  }
  uploadError.value = ''
  try {
    const saved = readResume(fileSha.value)
    if (saved && saved.size === selectedFile.value.size && saved.form) {
      resumeInfo.value = saved
    }
    if (resumeInfo.value) {
      uploadId.value = resumeInfo.value.uploadId
      partSize.value = resumeInfo.value.partSize
      partIndices.value = resumeInfo.value.indices
      uploadedParts.value = [...resumeInfo.value.uploadedParts]
    } else {
      phase.value = 'initing'
      const init = await textbookApi.uploadInit({
        filename: selectedFile.value.name,
        size: selectedFile.value.size,
        sha256: fileSha.value,
        subject: form.value.subject.trim(),
        grade: form.value.grade.trim(),
        edition: form.value.edition.trim() || undefined,
        volume: form.value.volume.trim() || undefined,
        title: form.value.title.trim()
      })
      if (!init?.upload_id) throw new Error('后端未返回 upload_id')
      uploadId.value = init.upload_id
      const plan = resolvePartPlan(init, selectedFile.value.size)
      partSize.value = plan.partSize
      partIndices.value = plan.indices
      uploadedParts.value = []
      saveResume()
    }
    await uploadChunks()
  } catch (err) {
    phase.value = 'error'
    uploadError.value = errorText(err)
  }
}

function resumeUpload(): void {
  startUpload()
}

async function uploadChunks(): Promise<void> {
  if (!selectedFile.value) return
  phase.value = 'uploading'
  chunkAbort = false
  const file = selectedFile.value
  try {
    for (const index of partIndices.value) {
      if (uploadedParts.value.includes(index)) continue
      const start = (index - 1) * partSize.value
      const end = Math.min(file.size, start + partSize.value)
      const chunk = file.slice(start, end)
      chunkPercent.value = 0
      let ok = false
      let lastError: any = null
      for (let attempt = 0; attempt < 3 && !ok; attempt++) {
        try {
          await textbookApi.uploadPart(uploadId.value, index, chunk, (p) => {
            chunkPercent.value = p
          })
          ok = true
        } catch (err) {
          lastError = err
          await new Promise((resolve) => window.setTimeout(resolve, 400 * (attempt + 1)))
        }
      }
      if (!ok) throw lastError || new Error('分片上传失败')
      uploadedParts.value = [...uploadedParts.value, index].sort((a, b) => a - b)
      chunkPercent.value = 0
      saveResume()
    }
    phase.value = 'completing'
    const result = await textbookApi.uploadComplete(
      uploadId.value,
      partIndices.value.length,
      fileSha.value
    )
    clearResume()
    await loadList(true)
    if (result?.job_id) {
      jobId.value = result.job_id
      phase.value = 'parsing'
      pollJob(result.job_id)
    } else {
      phase.value = 'done'
    }
  } catch (err) {
    phase.value = 'error'
    uploadError.value = errorText(err)
    if (fileSha.value) saveResume()
  }
}

function pollJob(id: string): void {
  if (jobPollTimer !== null) {
    window.clearTimeout(jobPollTimer)
    jobPollTimer = null
  }
  const started = Date.now()
  const tick = async (): Promise<void> => {
    try {
      const job: Job = await jobApi.get(id)
      jobStatus.value = job.status || ''
      jobProgress.value = Number(job.progress || 0)
      jobTotal.value = Number(job.total || 0)
      if (job.status === 'done') {
        phase.value = 'done'
        await loadList(true)
        return
      }
      if (job.status === 'failed') {
        phase.value = 'error'
        uploadError.value = job.error || '解析失败，可在教材列表重试'
        return
      }
    } catch {
      if (Date.now() - started > 15 * 60 * 1000) {
        phase.value = 'error'
        uploadError.value = '解析任务查询超时，请稍后在列表查看结果'
        return
      }
    }
    if (jobPollTimer !== null) window.clearTimeout(jobPollTimer)
    jobPollTimer = window.setTimeout(tick, 2000)
  }
  tick()
}

async function closeUpload(): Promise<void> {
  if (uploadBusy.value) {
    try {
      await showDialog({
        title: '上传进行中',
        message: '关闭后分片进度会保留，下次可继续上传。是否关闭？',
        showCancelButton: true,
        confirmButtonText: '关闭'
      })
    } catch {
      return
    }
  }
  showUpload.value = false
}

function onUploadClosed(): void {
  if (jobPollTimer !== null) {
    window.clearTimeout(jobPollTimer)
    jobPollTimer = null
  }
  if (phase.value !== 'uploading') {
    phase.value = 'idle'
  }
  selectedFile.value = null
  resumeInfo.value = null
  hashLoading.value = false
}

async function startParse(book: Textbook): Promise<void> {
  actionError.value = ''
  try {
    await textbookApi.parse(book.id)
    await loadList(true)
  } catch (err) {
    actionError.value = errorText(err)
  }
}

function openPageRetry(book: Textbook): void {
  pageRetryBook.value = book
  pageNoInput.value = ''
  pageRetryError.value = ''
  showPageRetry.value = true
}

async function submitPageRetry(): Promise<void> {
  if (!pageRetryBook.value) return
  const pageNo = Number(pageNoInput.value)
  if (!Number.isInteger(pageNo) || pageNo <= 0) {
    pageRetryError.value = '请输入正确的页码'
    return
  }
  pageRetryLoading.value = true
  pageRetryError.value = ''
  try {
    await textbookApi.retryPage(pageRetryBook.value.id, pageNo)
    showPageRetry.value = false
    await loadList(true)
  } catch (err) {
    pageRetryError.value = errorText(err)
  } finally {
    pageRetryLoading.value = false
  }
}

async function removeBook(book: Textbook): Promise<void> {
  try {
    await showDialog({
      title: '下线教材',
      message: `下线「${book.title || '#' + book.id}」后学生不可再检索，历史引用保留。是否继续？`,
      showCancelButton: true,
      confirmButtonText: '下线'
    })
  } catch {
    return
  }
  actionError.value = ''
  try {
    await textbookApi.remove(book.id)
    await loadList(true)
  } catch (err) {
    actionError.value = errorText(err)
  }
}

onMounted(() => {
  loadList()
})

onUnmounted(() => {
  chunkAbort = true
  if (listPollTimer !== null) window.clearTimeout(listPollTimer)
  if (jobPollTimer !== null) window.clearTimeout(jobPollTimer)
})
</script>

<style scoped>
.admin-textbooks {
  padding-top: 8px;
}
.nav-action {
  color: var(--xz-primary);
  font-size: 14px;
}
.tb-head {
  margin: 6px 0 16px;
}
.book-card {
  padding: 14px 16px;
}
.book-title {
  font-size: 15px;
  font-weight: 600;
}
.book-meta {
  margin-top: 3px;
}
.book-progress {
  margin: 10px 0 4px;
}
.book-stats {
  display: flex;
  gap: 14px;
  margin-top: 8px;
}
.book-error {
  color: var(--xz-danger);
  margin-top: 6px;
}
.book-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 12px;
}
.upload-sheet {
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--xz-bg);
}
.upload-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  padding: 18px 16px 10px;
  background: var(--xz-card);
  border-bottom: 1px solid var(--xz-border);
}
.upload-title {
  font-size: 17px;
  font-weight: 600;
}
.upload-body {
  flex: 1;
  overflow-y: auto;
  padding: 14px 16px calc(20px + env(safe-area-inset-bottom));
}
.file-pick {
  width: 100%;
  padding: 18px 12px;
  border: 1px dashed var(--xz-border);
  border-radius: 10px;
  background: var(--xz-fill);
  color: var(--xz-text-2);
  font-size: 14px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}
.file-picked {
  max-width: 100%;
  color: var(--xz-text);
}
.file-size {
  margin: 8px 2px 0;
}
.hidden-input {
  display: none;
}
.upload-progress {
  margin-top: 8px;
}
.success-text {
  color: var(--xz-success);
  margin: 8px 0 0;
}
.inline-error {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 9px 12px;
  border-radius: 10px;
  background: #fff1f1;
  color: #c0392b;
  font-size: 12px;
  margin-bottom: 12px;
}
html.van-theme-dark .inline-error {
  background: #3b1e20;
  color: #ff9a9d;
}
.upload-actions {
  margin-top: 8px;
}
.inline-warn {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  margin-bottom: 12px;
  border-radius: 10px;
  background: #fff4e6;
  color: #ad6200;
  font-size: 12px;
}
html.van-theme-dark .inline-warn {
  background: #3a2c12;
  color: #f0b429;
}
.text-btn {
  border: none;
  background: none;
  color: inherit;
  font-size: 12px;
  text-decoration: underline;
  flex: none;
}
.page-retry-sheet {
  padding: 20px 18px calc(20px + env(safe-area-inset-bottom));
}
.page-no-field {
  margin: 12px 0 4px;
  background: var(--xz-fill);
  border-radius: 8px;
  padding: 8px 12px;
}
.page-retry-actions {
  margin-top: 16px;
}
.error-text {
  color: var(--xz-danger);
}
</style>

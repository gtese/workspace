<template>
  <div class="page page--with-actions confirm-page">
    <van-nav-bar title="确认识别结果" left-arrow fixed placeholder @click-left="back" />

    <header class="confirm-head">
      <div class="row-between">
        <h1 class="page-title">核对识别结果</h1>
        <van-tag v-if="exercise?.status" plain type="primary">
          {{ labelOf(EXERCISE_STATUS, exercise.status) }}
        </van-tag>
      </div>
      <p class="page-sub">
        手写识别可能有误，请逐题核对题干与作答；确认后才会生成讲解。
      </p>
    </header>

    <StateView
      :state="state"
      :description="state === 'error' || state === 'offline' ? error : '识别未返回题目'"
      action-text="重新加载"
      :skeleton-rows="6"
      @retry="load(false)"
      @action="addQuestion"
    >
      <template #loading>
        <div class="card">
          <div class="row"><van-loading size="18" /><span class="muted">正在识别作业…</span></div>
          <van-skeleton :row="5" animate class="confirm-skeleton" />
        </div>
      </template>

      <template #empty>
        <div class="card">
          <van-empty description="没有识别出题目，可重新识别或手动添加">
            <van-button type="primary" size="small" round :loading="reocrLoading" @click="reocr">
              重新识别
            </van-button>
            <van-button plain size="small" round class="empty-add" @click="addQuestion">
              手动添加题目
            </van-button>
          </van-empty>
        </div>
      </template>

      <template v-if="state === 'ready'">
        <div v-if="notice" class="inline-warn">
          <van-icon name="info-o" /> {{ notice }}
        </div>

        <section v-if="originalImages.length" class="card original-card">
          <div class="row-between">
            <span class="section-title">原图对照</span>
            <button type="button" class="image-refresh" @click="refreshImages">
              <van-icon name="replay" /> 刷新链接
            </button>
          </div>
          <div class="original-strip">
            <button
              v-for="(url, index) in originalImages"
              :key="url + index"
              type="button"
              class="original-thumb"
              @click="previewOriginal(index)"
            >
              <img
                v-if="!imageFailed(url)"
                :src="url"
                :alt="`原图 ${index + 1}`"
                @error="onImageError(url)"
              />
              <span v-else class="image-fallback">
                <van-icon name="warning-o" />
                <span>链接已过期<br />点右上角刷新</span>
              </span>
            </button>
          </div>
          <p class="small muted image-hint">
            图片为短期签名链接（约 5 分钟）；过期后显示占位，刷新即可获取新链接。
          </p>
        </section>

        <section
          v-for="(q, index) in questions"
          :key="q.no + '-' + index"
          class="card q-card"
          :class="{ 'q-card--low': isLow(q.confidence) }"
        >
          <div class="q-head">
            <div class="row">
              <span class="q-no">第 {{ q.no }} 题</span>
              <span class="pill" :class="confidenceClass(q.confidence)">
                {{ confidenceText(q.confidence) }}
              </span>
            </div>
            <button
              v-if="questions.length > 1"
              type="button"
              class="q-remove"
              @click="removeQuestion(index)"
            >
              删除
            </button>
          </div>

          <div class="field-label">题干</div>
          <van-field
            v-model="q.stem"
            type="textarea"
            autosize
            rows="2"
            maxlength="2000"
            placeholder="请核对或修改题干"
            class="q-field"
          />

          <div class="field-label">你的作答</div>
          <van-field
            v-model="q.student_answer"
            type="textarea"
            autosize
            rows="1"
            maxlength="1000"
            placeholder="选填：识别到的手写答案"
            class="q-field"
          />

          <p v-if="isLow(q.confidence)" class="q-low-tip">
            <van-icon name="warning-o" /> 置信度低于 0.7，请重点核对这一题
          </p>
        </section>

        <button type="button" class="add-question" @click="addQuestion">
          <van-icon name="plus" /> 添加一题
        </button>

        <van-collapse v-if="ocrText" v-model="showOcr" class="card ocr-card">
          <van-collapse-item title="查看原始识别文本" name="ocr">
            <pre class="ocr-text">{{ ocrText }}</pre>
          </van-collapse-item>
        </van-collapse>

        <div v-if="confirmError" class="inline-error">
          <van-icon name="warning-o" />
          <span class="grow">{{ confirmError }}</span>
          <button type="button" class="text-btn" @click="confirm">重试</button>
        </div>
      </template>
    </StateView>

    <div v-if="state === 'ready'" class="fixed-actions">
      <van-button block round plain :loading="reocrLoading" :disabled="confirming" @click="reocr">
        重新识别
      </van-button>
      <van-button
        block
        round
        type="primary"
        :loading="confirming"
        :disabled="reocrLoading || !hasStem"
        class="confirm-btn"
        @click="confirm"
      >
        确认并生成讲解
      </van-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { showDialog, showImagePreview } from 'vant'
import StateView from '@/components/StateView.vue'
import { exerciseApi } from '@/api'
import { ApiError, errorText } from '@/api/client'
import { useOnline } from '@/composables/useOnline'
import { getExerciseOriginals } from '@/stores/uploadCache'
import { EXERCISE_STATUS, labelOf } from '@/utils/labels'
import type { Exercise, Question } from '@/api/types'

const route = useRoute()
const router = useRouter()
const online = useOnline()

const exerciseId = computed(() => String(route.params.id || ''))
const loading = ref(true)
const error = ref('')
const notice = ref('')
const exercise = ref<Exercise | null>(null)
const questions = ref<Question[]>([])
const originalImages = ref<string[]>([])
const ocrText = ref('')
const failedImages = ref<Record<string, boolean>>({})
const confirmError = ref('')
const confirming = ref(false)
const reocrLoading = ref(false)
const showOcr = ref<string[]>([])

const state = computed(() => {
  if (loading.value) return 'loading'
  if (error.value) return online.value ? 'error' : 'offline'
  if (questions.value.length === 0) return 'empty'
  return 'ready'
})

const hasStem = computed(() => questions.value.some((q) => (q.stem || '').trim().length > 0))

function toConfidence(value: any): number | undefined {
  if (value === undefined || value === null || value === '') return undefined
  const n = Number(value)
  return Number.isFinite(n) ? n : undefined
}

function normalizeQuestions(raw: any): Question[] {
  if (!Array.isArray(raw)) return []
  return raw.map((q: any, index: number) => ({
    ...q,
    no: q.no ?? index + 1,
    stem: String(q.stem ?? q.content ?? ''),
    student_answer: String(q.student_answer ?? q.answer ?? ''),
    confidence: toConfidence(q.confidence ?? q.score)
  }))
}

function normalizeImages(raw: any): string[] {
  if (!Array.isArray(raw)) return []
  return raw
    .map((item) => (typeof item === 'string' ? item : item?.url || item?.image_url || ''))
    .filter(Boolean)
}

async function load(forceOcr: boolean): Promise<void> {
  loading.value = true
  error.value = ''
  notice.value = ''
  confirmError.value = ''
  try {
    const ex = await exerciseApi.get(exerciseId.value)
    exercise.value = ex
    const cached = getExerciseOriginals(exerciseId.value)
    originalImages.value = cached.length ? cached : normalizeImages((ex as any).image_urls)
    ocrText.value = String((ex as any).ocr_text || '')
    let list = normalizeQuestions((ex as any).questions)
    const needOcr = forceOcr || list.length === 0
    if (needOcr) {
      reocrLoading.value = true
      try {
        const ocr = await exerciseApi.ocr(exerciseId.value)
        const ocrQuestions = normalizeQuestions((ocr as any).questions)
        if (ocrQuestions.length) list = ocrQuestions
        if ((ocr as any).ocr_text) ocrText.value = String((ocr as any).ocr_text)
        if (exercise.value && exercise.value.status === 'uploaded') {
          exercise.value = { ...exercise.value, status: 'ocr_ready' }
        }
      } catch (err) {
        if (list.length === 0) throw err
        notice.value = `自动重新识别失败：${errorText(err)}；已展示上次识别结果。`
      } finally {
        reocrLoading.value = false
      }
    }
    questions.value = list
    if (list.length === 0) {
      // empty 态由 StateView 处理
    }
  } catch (err) {
    error.value = errorText(err)
  } finally {
    loading.value = false
  }
}

function addQuestion(): void {
  const maxNo = questions.value.reduce((max, q) => Math.max(max, Number(q.no) || 0), 0)
  questions.value.push({
    no: maxNo + 1,
    stem: '',
    student_answer: '',
    confidence: undefined
  })
  if (state.value === 'empty') {
    // questions 已非空，state 自动变为 ready
  }
}

function removeQuestion(index: number): void {
  questions.value.splice(index, 1)
}

function confidenceText(value?: number): string {
  if (value === undefined || value === null) return '待核对'
  return `置信度 ${Math.round(value * 100)}%`
}

function isLow(value?: number): boolean {
  return typeof value === 'number' && value < 0.7
}

function confidenceClass(value?: number): string {
  if (value === undefined || value === null) return ''
  return value < 0.7 ? 'pill--warn' : 'pill--success'
}

function imageFailed(url: string): boolean {
  return !!failedImages.value[url]
}

function onImageError(url: string): void {
  failedImages.value = { ...failedImages.value, [url]: true }
}

function previewOriginal(index: number): void {
  const valid = originalImages.value.filter((url) => !imageFailed(url))
  if (!valid.length) {
    refreshImages()
    return
  }
  const current = originalImages.value[index]
  const start = valid.indexOf(current)
  showImagePreview({
    images: valid,
    startPosition: start >= 0 ? start : 0,
    closeable: true
  })
}

async function refreshImages(): Promise<void> {
  try {
    const ex = await exerciseApi.get(exerciseId.value)
    exercise.value = ex
    const cached = getExerciseOriginals(exerciseId.value)
    originalImages.value = cached.length ? cached : normalizeImages((ex as any).image_urls)
    failedImages.value = {}
  } catch (err) {
    notice.value = `图片链接刷新失败：${errorText(err)}`
  }
}

async function reocr(): Promise<void> {
  if (reocrLoading.value || confirming.value) return
  try {
    await showDialog({
      title: '重新识别',
      message: '重新识别会覆盖当前已修改的题干，是否继续？',
      showCancelButton: true,
      confirmButtonText: '继续识别'
    })
  } catch {
    return
  }
  await load(true)
}

async function confirm(): Promise<void> {
  if (confirming.value) return
  const cleaned = questions.value
    .filter((q) => (q.stem || '').trim().length > 0)
    .map((q, index) => ({
      no: index + 1,
      stem: (q.stem || '').trim(),
      student_answer: (q.student_answer || '').trim(),
      bbox: (q as any).bbox,
      confidence: q.confidence
    }))
  if (cleaned.length === 0) {
    confirmError.value = '请至少保留一道有题干的题目'
    return
  }
  confirming.value = true
  confirmError.value = ''
  try {
    await exerciseApi.confirm(exerciseId.value, cleaned as Question[])
    router.replace(`/exercise/${exerciseId.value}/result?autostart=1`)
  } catch (err) {
    if (err instanceof ApiError && (err.status === 409 || err.code === 'invalid_state')) {
      try {
        await showDialog({
          title: '状态已变化',
          message: '这份作业已经确认过，可能正在生成讲解。是否直接查看讲解结果？',
          confirmButtonText: '查看结果'
        })
        router.replace(`/exercise/${exerciseId.value}/result`)
      } catch {
        // 用户取消，留在本页
      }
    } else {
      confirmError.value = errorText(err)
    }
  } finally {
    confirming.value = false
  }
}

function back(): void {
  router.back()
}

onMounted(() => load(false))
</script>

<style scoped>
.confirm-page {
  padding-top: 8px;
}
.confirm-head {
  margin: 6px 0 16px;
}
.row-between {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.confirm-skeleton {
  margin-top: 14px;
}
.original-card {
  padding: 14px 16px;
}
.original-strip {
  display: flex;
  gap: 10px;
  overflow-x: auto;
  padding: 10px 0 4px;
  -webkit-overflow-scrolling: touch;
}
.original-thumb {
  flex: none;
  width: 84px;
  height: 108px;
  padding: 0;
  border: 1px solid var(--xz-border);
  border-radius: 8px;
  overflow: hidden;
  background: var(--xz-fill);
  cursor: pointer;
}
.original-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.image-refresh {
  border: none;
  background: none;
  color: var(--xz-primary);
  font-size: 12px;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 0;
}
.image-fallback {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  font-size: 10px;
  color: var(--xz-text-2);
  background: var(--xz-fill);
  padding: 4px;
  text-align: center;
  line-height: 1.4;
}
.original-thumb {
  position: relative;
}
.image-hint {
  margin: 6px 2px 0;
  line-height: 1.5;
}
.q-card {
  padding: 14px 14px 12px;
  border: 1px solid transparent;
}
.q-card--low {
  border-color: #f0c36d;
  background: #fffaf0;
}
html.van-theme-dark .q-card--low {
  border-color: #7a5a18;
  background: #241d0f;
}
.q-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.q-no {
  font-size: 15px;
  font-weight: 600;
}
.q-remove {
  border: none;
  background: none;
  color: var(--xz-text-2);
  font-size: 12px;
  padding: 4px;
}
.field-label {
  font-size: 12px;
  color: var(--xz-text-2);
  margin: 8px 2px 2px;
}
.q-field {
  padding: 6px 10px;
  background: var(--xz-fill);
  border-radius: 8px;
}
.q-field :deep(.van-field__control) {
  font-size: 14px;
  line-height: 1.6;
}
.q-low-tip {
  margin: 8px 2px 0;
  font-size: 12px;
  color: #ad6200;
}
html.van-theme-dark .q-low-tip {
  color: #f0b429;
}
.add-question {
  width: 100%;
  border: 1px dashed var(--xz-border);
  background: transparent;
  color: var(--xz-primary);
  border-radius: 12px;
  padding: 13px;
  font-size: 14px;
  margin-bottom: 14px;
  cursor: pointer;
}
.ocr-card {
  padding: 0 8px;
}
.ocr-text {
  margin: 0;
  font-size: 12px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-all;
  color: var(--xz-text-2);
}
.inline-warn {
  display: flex;
  gap: 6px;
  align-items: center;
  padding: 9px 12px;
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
.text-btn {
  border: none;
  background: none;
  color: inherit;
  font-size: 12px;
  text-decoration: underline;
}
.empty-add {
  margin-left: 10px;
}
.confirm-btn {
  flex: 2;
}
</style>

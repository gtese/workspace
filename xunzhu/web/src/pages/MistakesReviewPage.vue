<template>
  <div class="page review-page">
    <van-nav-bar title="错题复习" left-arrow fixed placeholder @click-left="back" />

    <div v-if="loading" class="card"><van-skeleton title :row="6" animate /></div>

    <div v-else-if="loadError" class="card">
      <van-empty image="error" :description="loadError">
        <van-button size="small" type="primary" round @click="load">重新加载</van-button>
      </van-empty>
    </div>

    <div v-else-if="items.length === 0" class="card">
      <van-empty description="今天没有到期错题">
        <van-button size="small" type="primary" round @click="router.replace('/mistakes')">
          返回错题本
        </van-button>
      </van-empty>
    </div>

    <template v-else-if="phase === 'done'">
      <section class="card done-card">
        <div class="done-icon"><van-icon name="passed" /></div>
        <h2 class="done-title">本轮复习完成</h2>
        <p class="muted">共复习 {{ items.length }} 道错题，已按反馈安排下次时间。</p>
        <div class="summary-grid">
          <div class="summary-item">
            <div class="summary-num">{{ summary.again }}</div>
            <div class="small muted">忘记</div>
          </div>
          <div class="summary-item">
            <div class="summary-num">{{ summary.hard }}</div>
            <div class="small muted">困难</div>
          </div>
          <div class="summary-item">
            <div class="summary-num">{{ summary.good }}</div>
            <div class="small muted">掌握</div>
          </div>
          <div class="summary-item">
            <div class="summary-num">{{ summary.easy }}</div>
            <div class="small muted">简单</div>
          </div>
        </div>
        <van-button block round type="primary" @click="router.replace('/mistakes')">
          返回错题本
        </van-button>
      </section>
    </template>

    <template v-else-if="current">
      <div class="progress-head">
        <span class="small muted">{{ index + 1 }} / {{ items.length }}</span>
        <span class="pill pill--primary">{{ current.kp_name || '错题' }}</span>
      </div>
      <van-progress
        :percentage="Math.round(((index + 1) / items.length) * 100)"
        :show-pivot="false"
        stroke-width="6"
        color="#2f6fed"
        track-color="var(--xz-fill)"
      />

      <section class="card question-card">
        <div class="q-label">先自测</div>
        <div class="q-stem">
          <MarkdownView :content="current.stem || current.question_stem || `错题 #${current.id}`" />
        </div>
        <p class="small muted self-tip">先在心里做一遍或写下思路，再看解析效果更好。</p>
        <van-field
          v-model="selfAnswer"
          type="textarea"
          rows="2"
          autosize
          maxlength="500"
          placeholder="选填：写下你的思路或答案"
          class="self-input"
          :disabled="phase === 'analysis'"
        />
        <van-button
          v-if="phase === 'prompt'"
          block
          round
          type="primary"
          class="reveal-btn"
          @click="reveal"
        >
          看解析
        </van-button>
      </section>

      <template v-if="phase === 'analysis'">
        <section v-if="analysisLoading" class="card">
          <van-skeleton title :row="5" animate />
        </section>
        <div v-else-if="analysisError" class="inline-error">
          <van-icon name="warning-o" />
          <div class="grow">
            <div>{{ analysisError }}</div>
            <van-button size="mini" type="primary" plain round class="retry-btn" @click="loadAnalysis">
              重试
            </van-button>
          </div>
        </div>
        <template v-else>
          <AttemptSteps v-if="analysisAttempt" :attempt="analysisAttempt" hide-stem />
          <section v-else-if="current.analysis_md" class="card">
            <MarkdownView :content="current.analysis_md" :citations="current.citations || []" />
          </section>
          <div v-else class="card">
            <van-empty description="这道题暂无解析，可先回顾教材相关章节" />
          </div>
        </template>

        <section class="card feedback-card">
          <div class="feedback-title">这次记得怎么样？</div>
          <p class="small muted">按真实感受选择，系统会安排下次复习时间。</p>
          <div class="feedback-grid">
            <button
              v-for="option in feedbackOptions"
              :key="option.value"
              type="button"
              class="feedback-btn"
              :class="`feedback-btn--${option.type}`"
              :disabled="submitting"
              @click="submitFeedback(option.value)"
            >
              <span class="feedback-label">{{ option.label }}</span>
              <span class="feedback-sub">{{ option.sub }}</span>
            </button>
          </div>
          <div v-if="feedbackError" class="inline-error feedback-error">
            <van-icon name="warning-o" />
            <span class="grow">{{ feedbackError }}</span>
            <button type="button" class="text-btn" @click="retryFeedback">重试</button>
          </div>
        </section>
      </template>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import MarkdownView from '@/components/MarkdownView.vue'
import AttemptSteps from '@/components/AttemptSteps.vue'
import { attemptApi, mistakeApi } from '@/api'
import { errorText } from '@/api/client'
import type { Attempt, Mistake } from '@/api/types'
import { asArray } from '@/utils/shape'

type Phase = 'prompt' | 'analysis' | 'done'
type ReviewResult = 'again' | 'hard' | 'good' | 'easy'

const router = useRouter()

const loading = ref(true)
const loadError = ref('')
const items = ref<Mistake[]>([])
const index = ref(0)
const phase = ref<Phase>('prompt')
const selfAnswer = ref('')
const analysisLoading = ref(false)
const analysisError = ref('')
const analysisAttempt = ref<Attempt | null>(null)
const submitting = ref(false)
const feedbackError = ref('')
let lastFeedback: ReviewResult | null = null

const summary = reactive({ again: 0, hard: 0, good: 0, easy: 0 })

const feedbackOptions: Array<{
  value: ReviewResult
  label: string
  sub: string
  type: string
}> = [
  { value: 'again', label: '忘记', sub: '需重学', type: 'again' },
  { value: 'hard', label: '困难', sub: '再巩固', type: 'hard' },
  { value: 'good', label: '掌握', sub: '已掌握', type: 'good' },
  { value: 'easy', label: '简单', sub: '很熟练', type: 'easy' }
]

const current = computed<Mistake | null>(() => items.value[index.value] || null)

async function load(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const data = await mistakeApi.reviewPlan()
    items.value = asArray<Mistake>(data, ['items', 'mistakes', 'reviews', 'plan', 'data'])
    index.value = 0
    phase.value = items.value.length ? 'prompt' : 'done'
  } catch (err) {
    loadError.value = errorText(err)
  } finally {
    loading.value = false
  }
}

async function reveal(): Promise<void> {
  if (phase.value !== 'prompt') return
  phase.value = 'analysis'
  await loadAnalysis()
}

async function loadAnalysis(): Promise<void> {
  if (!current.value) return
  analysisLoading.value = true
  analysisError.value = ''
  analysisAttempt.value = null
  try {
    if (current.value.attempt_id) {
      analysisAttempt.value = await attemptApi.get(current.value.attempt_id)
    }
  } catch (err) {
    analysisError.value = errorText(err)
  } finally {
    analysisLoading.value = false
  }
}

async function submitFeedback(result: ReviewResult): Promise<void> {
  if (submitting.value || !current.value) return
  submitting.value = true
  feedbackError.value = ''
  lastFeedback = result
  try {
    await mistakeApi.review(current.value.id, result)
    summary[result] += 1
    index.value += 1
    selfAnswer.value = ''
    analysisAttempt.value = null
    feedbackError.value = ''
    if (index.value >= items.value.length) phase.value = 'done'
    else phase.value = 'prompt'
  } catch (err) {
    feedbackError.value = errorText(err)
  } finally {
    submitting.value = false
  }
}

function retryFeedback(): void {
  if (lastFeedback) submitFeedback(lastFeedback)
}

function back(): void {
  router.back()
}

onMounted(load)
</script>

<style scoped>
.review-page {
  padding-top: 8px;
}
.progress-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin: 6px 2px 8px;
}
.question-card {
  margin-top: 14px;
}
.q-label {
  font-size: 12px;
  color: var(--xz-primary);
  font-weight: 600;
  margin-bottom: 6px;
}
.q-stem {
  font-size: 16px;
}
.self-tip {
  margin: 8px 0;
}
.self-input {
  padding: 6px 10px;
  background: var(--xz-fill);
  border-radius: 8px;
  margin-bottom: 12px;
}
.reveal-btn {
  margin-top: 2px;
}
.inline-error {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  margin-bottom: 14px;
  border-radius: 10px;
  background: #fff1f1;
  color: #c0392b;
  font-size: 12px;
  line-height: 1.6;
}
html.van-theme-dark .inline-error {
  background: #3b1e20;
  color: #ff9a9d;
}
.retry-btn {
  margin-top: 8px;
}
.feedback-card {
  margin-top: 14px;
}
.feedback-title {
  font-size: 16px;
  font-weight: 600;
  margin-bottom: 2px;
}
.feedback-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  margin-top: 12px;
}
.feedback-btn {
  border: 1px solid var(--xz-border);
  background: var(--xz-card);
  border-radius: 10px;
  padding: 10px 4px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  cursor: pointer;
}
.feedback-btn:disabled {
  opacity: 0.6;
}
.feedback-label {
  font-size: 14px;
  font-weight: 600;
  color: var(--xz-text);
}
.feedback-sub {
  font-size: 11px;
  color: var(--xz-text-2);
}
.feedback-btn--again .feedback-label {
  color: #c0392b;
}
.feedback-btn--hard .feedback-label {
  color: #ad6200;
}
.feedback-btn--good .feedback-label {
  color: var(--xz-primary);
}
.feedback-btn--easy .feedback-label {
  color: var(--xz-success);
}
.feedback-error {
  margin: 12px 0 0;
}
.text-btn {
  border: none;
  background: none;
  color: inherit;
  font-size: 12px;
  text-decoration: underline;
}
.done-card {
  margin-top: 18px;
  text-align: center;
  padding: 28px 18px;
}
.done-icon {
  width: 56px;
  height: 56px;
  margin: 0 auto 12px;
  border-radius: 50%;
  background: #e6f7ef;
  color: var(--xz-success);
  font-size: 28px;
  display: flex;
  align-items: center;
  justify-content: center;
}
html.van-theme-dark .done-icon {
  background: #123126;
}
.done-title {
  margin: 0 0 4px;
  font-size: 19px;
}
.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  margin: 20px 0;
  padding: 12px 0;
  background: var(--xz-fill);
  border-radius: 12px;
}
.summary-num {
  font-size: 20px;
  font-weight: 700;
}
</style>

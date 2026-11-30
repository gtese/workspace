<template>
  <div class="page qa-page">
    <header class="qa-head">
      <h1 class="page-title">教材问答</h1>
      <p class="page-sub">只依据本年级教材回答，并标注出处</p>
    </header>

    <section class="card ask-card">
      <van-field
        v-model="question"
        type="textarea"
        rows="3"
        autosize
        maxlength="800"
        show-word-limit
        placeholder="输入你的问题，例如：牛顿第二定律的适用条件是什么？"
        class="ask-input"
      />
      <div class="subject-row">
        <span class="small muted">学科</span>
        <button
          v-for="item in subjects"
          :key="item.value"
          type="button"
          class="subject-chip"
          :class="{ 'subject-chip--active': subject === item.value }"
          @click="subject = item.value"
        >
          {{ item.label }}
        </button>
      </div>
      <div class="ask-actions">
        <van-button
          v-if="streaming"
          plain
          round
          size="small"
          @click="stop"
        >
          停止生成
        </van-button>
        <van-button
          type="primary"
          round
          :loading="streaming"
          :disabled="!online"
          class="ask-submit"
          @click="ask()"
        >
          {{ streaming ? '回答中…' : '提问' }}
        </van-button>
      </div>
      <p v-if="!online" class="small muted">网络已断开，恢复后可继续提问。</p>
      <p v-if="inputError" class="small input-error">{{ inputError }}</p>
    </section>

    <section v-if="phase === 'idle'" class="card qa-empty">
      <div class="qa-empty__icon"><van-icon name="chat-o" /></div>
      <div class="qa-empty__title">试试这样问</div>
      <p class="small muted">回答只来自教材内容；教材没覆盖时会直接说明。</p>
      <div class="suggestions">
        <button
          v-for="item in suggestions"
          :key="item"
          type="button"
          class="suggestion"
          @click="useSuggestion(item)"
        >
          {{ item }}
        </button>
      </div>
    </section>

    <section v-else class="card answer-card">
      <div class="answer-head">
        <div class="row">
          <van-icon name="chat-o" class="answer-icon" />
          <span class="answer-title">教材回答</span>
          <van-tag v-if="hits > 0" plain type="primary">命中 {{ hits }} 段</van-tag>
        </div>
        <van-loading v-if="phase === 'loading'" size="16" />
      </div>

      <div v-if="phase === 'loading'" class="answer-loading">
        <van-skeleton title :row="3" animate />
        <p class="small muted">正在检索教材并生成回答…</p>
      </div>

      <template v-else>
        <MarkdownView :content="answer" :citations="citations" />
        <div v-if="phase === 'streaming'" class="streaming-cursor" aria-hidden="true">▍</div>
        <p v-if="phase === 'done' && citations.length" class="answer-foot">
          <van-icon name="location-o" /> 引用 {{ citations.length }} 处，点击正文角标查看来源
        </p>
        <p v-if="stopped && phase === 'done'" class="answer-foot">已停止生成，以上为已完成部分。</p>
      </template>

      <div v-if="phase === 'error'" class="answer-error">
        <van-icon name="warning-o" />
        <div class="grow">
          <div>{{ error || '回答失败，请稍后重试' }}</div>
          <van-button size="mini" type="primary" plain round class="error-retry" @click="retry">
            重试
          </van-button>
        </div>
      </div>
    </section>

    <p class="qa-disclaimer small muted">
      AI 回答可能存在错误，请以教材与老师讲解为准；引用角标可追溯页码与章节。
    </p>
  </div>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue'
import MarkdownView from '@/components/MarkdownView.vue'
import { streamPost } from '@/api/sse'
import { errorText } from '@/api/client'
import { useOnline } from '@/composables/useOnline'
import type { CitationLike } from '@/utils/citations'
import { asArray } from '@/utils/shape'

type Phase = 'idle' | 'loading' | 'streaming' | 'done' | 'error'

const online = useOnline()
const question = ref('')
const subject = ref('')
const phase = ref<Phase>('idle')
const answer = ref('')
const citations = ref<CitationLike[]>([])
const hits = ref(0)
const error = ref('')
const stopped = ref(false)
const inputError = ref('')

let controller: AbortController | null = null
let lastQuestion = ''
let lastSubject = ''

const streaming = computed(() => phase.value === 'loading' || phase.value === 'streaming')

const subjects = [
  { label: '全部', value: '' },
  { label: '数学', value: '数学' },
  { label: '物理', value: '物理' },
  { label: '化学', value: '化学' }
]

const suggestions = [
  '牛顿第二定律的适用条件是什么？',
  '匀变速直线运动的速度公式怎么来的？',
  '如何判断摩擦力的方向？'
]

function useSuggestion(text: string): void {
  question.value = text
  ask()
}

function handleEvent(event: string, data: any): void {
  if (event === 'meta') {
    citations.value = asArray<CitationLike>(data?.citations, [])
    hits.value = Number(data?.hits ?? data?.hit_count ?? citations.value.length) || 0
  } else if (event === 'delta') {
    const text = typeof data === 'string' ? data : data?.text
    if (typeof text === 'string') {
      answer.value += text
      phase.value = 'streaming'
    }
  } else if (event === 'done') {
    if (typeof data?.text === 'string' && data.text.length >= answer.value.length) {
      answer.value = data.text
    }
    if (Array.isArray(data?.citations)) citations.value = data.citations
    if (!answer.value) answer.value = '教材未覆盖该内容。'
    phase.value = 'done'
  } else if (event === 'error') {
    error.value = data?.message || data?.detail || '回答失败，请稍后重试'
    phase.value = 'error'
  }
}

async function ask(text?: string): Promise<void> {
  const q = (text ?? question.value).trim()
  if (!q) {
    inputError.value = '请输入问题'
    return
  }
  inputError.value = ''
  if (streaming.value) controller?.abort()
  controller = new AbortController()
  lastQuestion = q
  lastSubject = subject.value
  stopped.value = false
  error.value = ''
  answer.value = ''
  citations.value = []
  hits.value = 0
  phase.value = 'loading'

  try {
    await streamPost(
      '/qa/stream',
      {
        question: q,
        ...(subject.value ? { subject: subject.value } : {})
      },
      { signal: controller.signal, onEvent: handleEvent }
    )
    if (phase.value === 'loading' || phase.value === 'streaming') {
      if (answer.value) phase.value = 'done'
      else {
        phase.value = 'error'
        error.value = '没有收到回答内容，请重试'
      }
    }
  } catch (err: any) {
    if (err?.name === 'AbortError') {
      if (!answer.value) {
        phase.value = 'idle'
      } else {
        phase.value = 'done'
      }
      stopped.value = true
      return
    }
    error.value = errorText(err)
    phase.value = 'error'
  } finally {
    controller = null
  }
}

function stop(): void {
  controller?.abort()
}

function retry(): void {
  ask(lastQuestion)
}

onUnmounted(() => controller?.abort())
</script>

<style scoped>
.qa-page {
  padding-top: 22px;
}
.qa-head {
  margin-bottom: 16px;
}
.ask-card {
  padding: 12px 14px 14px;
}
.ask-input {
  padding: 4px 0;
  --van-field-textarea-height: 84px;
}
.ask-input :deep(.van-field__control) {
  font-size: 15px;
  line-height: 1.6;
}
.subject-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin: 8px 0 4px;
}
.subject-chip {
  border: 1px solid var(--xz-border);
  background: var(--xz-card);
  color: var(--xz-text-2);
  border-radius: 99px;
  padding: 3px 12px;
  font-size: 12px;
  cursor: pointer;
}
.subject-chip--active {
  border-color: var(--xz-primary);
  color: var(--xz-primary);
  background: var(--xz-primary-weak);
}
.ask-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 10px;
}
.ask-submit {
  min-width: 96px;
}
.qa-empty {
  text-align: center;
  padding: 26px 18px;
}
.qa-empty__icon {
  width: 52px;
  height: 52px;
  margin: 0 auto 10px;
  border-radius: 50%;
  background: var(--xz-primary-weak);
  color: var(--xz-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 24px;
}
.qa-empty__title {
  font-size: 16px;
  font-weight: 600;
  margin-bottom: 4px;
}
.suggestions {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 16px;
  text-align: left;
}
.suggestion {
  border: 1px solid var(--xz-border);
  background: var(--xz-fill);
  color: var(--xz-text);
  border-radius: 10px;
  padding: 11px 14px;
  font-size: 14px;
  text-align: left;
  cursor: pointer;
}
.suggestion:active {
  background: var(--xz-primary-weak);
  border-color: var(--xz-primary);
}
.answer-card {
  padding: 16px;
}
.answer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.answer-icon {
  color: var(--xz-primary);
  font-size: 18px;
}
.answer-title {
  font-size: 16px;
  font-weight: 600;
}
.answer-loading {
  padding: 6px 0;
}
.streaming-cursor {
  color: var(--xz-primary);
  animation: blink 1s step-end infinite;
}
@keyframes blink {
  50% {
    opacity: 0;
  }
}
.answer-foot {
  margin: 12px 0 0;
  font-size: 12px;
  color: var(--xz-text-2);
}
.answer-error {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  background: #fff1f1;
  color: #c0392b;
  font-size: 13px;
  line-height: 1.6;
}
html.van-theme-dark .answer-error {
  background: #3b1e20;
  color: #ff9a9d;
}
.error-retry {
  margin-top: 8px;
}
.input-error {
  color: var(--xz-danger);
  margin: 6px 2px 0;
}
.qa-disclaimer {
  margin: 2px 4px 0;
  line-height: 1.6;
}
</style>

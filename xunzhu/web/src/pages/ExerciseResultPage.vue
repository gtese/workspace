<template>
  <div class="page result-page">
    <van-nav-bar title="分步讲解" left-arrow fixed placeholder @click-left="back">
      <template #right>
        <span class="nav-action" :class="{ disabled: analyzing || loading }" @click="regenerate">
          再讲一遍
        </span>
      </template>
    </van-nav-bar>

    <StateView
      :state="state"
      :description="state === 'error' || state === 'offline' ? error : ''"
      action-text="重新加载"
      :skeleton-rows="8"
      @retry="load()"
    >
      <template #loading>
        <div class="card">
          <van-skeleton title :row="2" animate />
        </div>
        <div class="card"><van-skeleton :row="7" animate /></div>
      </template>

      <template v-if="state === 'ready'">
        <section class="result-summary card">
          <div class="row-between">
            <div>
              <div class="result-summary__title">作业讲解</div>
              <div class="small muted">{{ relativeTime(exercise?.created_at) || '刚刚' }}</div>
            </div>
            <div class="row">
              <van-tag :type="exerciseStatusType(exercise?.status)" plain>
                {{ labelOf(EXERCISE_STATUS, exercise?.status) }}
              </van-tag>
              <span v-if="attempts.length" class="pill">{{ attempts.length }} 道</span>
            </div>
          </div>
          <div v-if="correctCount || wrongCount" class="result-counts">
            <span class="pill pill--success" v-if="correctCount">正确 {{ correctCount }}</span>
            <span class="pill pill--danger" v-if="wrongCount">错题 {{ wrongCount }}</span>
          </div>
        </section>

        <div v-if="wrongCount" class="wrong-notice">
          <van-icon name="warning-o" />
          <span class="grow">有 {{ wrongCount }} 道错题已加入错题本，建议按遗忘曲线复习。</span>
          <button type="button" class="wrong-link" @click="router.push('/mistakes')">去错题本</button>
        </div>

        <section v-if="analyzing" class="card analyzing-card">
          <div class="row">
            <van-loading size="20" />
            <div>
              <div class="analyzing-title">正在生成分步讲解</div>
              <div class="small muted">{{ STAGE_LABELS[stage] || '准备中…' }}</div>
            </div>
          </div>
          <div class="stage-list">
            <div
              v-for="(item, index) in stageList"
              :key="item"
              class="stage"
              :class="{ 'stage--done': stageIndex > index, 'stage--active': stageIndex === index }"
            >
              <van-icon
                :name="stageIndex > index ? 'passed' : stageIndex === index ? 'clock-o' : 'circle'"
              />
              <span>{{ STAGE_LABELS[item] || item }}</span>
            </div>
          </div>
          <p class="small muted stage-tip">通常需要 20~60 秒，请保持页面打开。</p>
        </section>

        <div v-if="analyzeError" class="inline-error">
          <van-icon name="warning-o" />
          <div class="grow">
            <div>{{ analyzeError }}</div>
            <van-button size="mini" type="primary" plain round class="error-retry" @click="analyze(false)">
              重试生成
            </van-button>
          </div>
        </div>

        <template v-if="!analyzing && attempts.length">
          <AttemptSteps
            v-for="(attempt, index) in attempts"
            :key="attempt.id"
            :attempt="attempt"
            :index="index"
          />
        </template>

        <div v-if="!analyzing && !attempts.length" class="card empty-result">
          <van-empty
            :description="
              exercise?.status === 'failed'
                ? '上次生成失败，可重新生成讲解'
                : '还没有生成讲解'
            "
          >
            <van-button
              v-if="canGenerate"
              type="primary"
              size="small"
              round
              :loading="analyzing"
              @click="analyze(false)"
            >
              {{ exercise?.status === 'failed' ? '重新生成讲解' : '开始生成讲解' }}
            </van-button>
            <van-button
              v-else
              plain
              type="primary"
              size="small"
              round
              @click="router.replace(`/exercise/${exerciseId}/confirm`)"
            >
              先确认题目
            </van-button>
          </van-empty>
          <p v-if="!canGenerate" class="small muted text-center">
            识别结果确认后才能生成讲解。
          </p>
        </div>

        <p class="result-disclaimer small muted">
          AI 讲解仅作学习参考，请以教材与老师讲解为准；步骤中的引用角标可查看出处。
        </p>
      </template>
    </StateView>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { showDialog } from 'vant'
import StateView from '@/components/StateView.vue'
import AttemptSteps from '@/components/AttemptSteps.vue'
import { exerciseApi } from '@/api'
import { ApiError, errorText } from '@/api/client'
import { streamPost } from '@/api/sse'
import { useOnline } from '@/composables/useOnline'
import { EXERCISE_STATUS, STAGE_LABELS, exerciseStatusType, labelOf } from '@/utils/labels'
import { relativeTime } from '@/utils/shape'
import type { Attempt, Exercise } from '@/api/types'

const route = useRoute()
const router = useRouter()
const online = useOnline()

const exerciseId = computed(() => String(route.params.id || ''))
const loading = ref(true)
const error = ref('')
const exercise = ref<Exercise | null>(null)
const attempts = ref<Attempt[]>([])
const analyzing = ref(false)
const stage = ref('')
const analyzeError = ref('')
let controller: AbortController | null = null
let pollTimer: number | null = null
let autoTried = false

const stageList = ['ocr', 'retrieval', 'generating']

const state = computed(() => {
  if (loading.value) return 'loading'
  if (error.value) return online.value ? 'error' : 'offline'
  return 'ready'
})

const stageIndex = computed(() => {
  const idx = stageList.indexOf(stage.value)
  return idx === -1 ? 0 : idx
})

const wrongCount = computed(
  () => attempts.value.filter((a) => a.is_correct === false).length
)
const correctCount = computed(
  () => attempts.value.filter((a) => a.is_correct === true).length
)

const canGenerate = computed(() => {
  const status = exercise.value?.status
  return status === 'confirmed' || status === 'failed' || status === 'done'
})

async function load(silent = false): Promise<void> {
  if (!silent) loading.value = true
  error.value = ''
  try {
    const ex = await exerciseApi.get(exerciseId.value)
    exercise.value = ex
    attempts.value = Array.isArray((ex as any).attempts) ? (ex as any).attempts : []
    if (ex.status === 'analyzing') startPolling()
  } catch (err) {
    if (!silent) error.value = errorText(err)
  } finally {
    if (!silent) loading.value = false
  }
}

function handleAnalyzeEvent(event: string, data: any): void {
  if (event === 'stage') {
    stage.value = String(data?.stage || data?.name || data || '')
  } else if (event === 'done') {
    if (Array.isArray(data?.attempts)) attempts.value = data.attempts
    stage.value = 'generating'
  } else if (event === 'error') {
    analyzeError.value = data?.message || data?.detail || '生成失败，请重试'
  }
}

async function analyze(auto: boolean): Promise<void> {
  if (analyzing.value) return
  if (!auto) {
    // 手动再讲一遍：不弹确认时也允许，由 regenerate 负责确认
  }
  analyzing.value = true
  analyzeError.value = ''
  stage.value = 'ocr'
  controller = new AbortController()
  try {
    await streamPost(
      `/exercises/${exerciseId.value}/analyze`,
      {},
      { signal: controller.signal, onEvent: handleAnalyzeEvent }
    )
    if (!analyzeError.value) {
      await load(true)
      if (!attempts.value.length) {
        analyzeError.value = '讲解已生成，但未取到内容，请重新加载'
      }
    }
  } catch (err: any) {
    if (err?.name === 'AbortError') return
    if (err instanceof ApiError && (err.status === 409 || err.code === 'invalid_state')) {
      analyzeError.value =
        '当前作业状态不允许重新生成讲解（后端 analyze 仅接受 confirmed/failed）。可等待后端开放“重讲”接口后再试。'
    } else {
      analyzeError.value = errorText(err)
    }
  } finally {
    analyzing.value = false
    controller = null
    stopPolling()
  }
}

async function regenerate(): Promise<void> {
  if (analyzing.value || loading.value) return
  try {
    await showDialog({
      title: '再讲一遍',
      message: '将基于同一份作业重新生成讲解，原有讲解会被替换。是否继续？',
      showCancelButton: true,
      confirmButtonText: '重新生成'
    })
  } catch {
    return
  }
  await analyze(true)
}

function startPolling(): void {
  if (pollTimer !== null) return
  pollTimer = window.setInterval(async () => {
    if (analyzing.value) return
    try {
      const ex = await exerciseApi.get(exerciseId.value)
      exercise.value = ex
      if (Array.isArray((ex as any).attempts)) attempts.value = (ex as any).attempts
      if (ex.status !== 'analyzing') stopPolling()
    } catch {
      // 轮询失败不打扰页面，等待下一次
    }
  }, 3000)
}

function stopPolling(): void {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

function back(): void {
  if (analyzing.value) {
    // 生成中返回不中断流，交给后端继续；这里只离开页面
  }
  router.back()
}

onMounted(async () => {
  await load()
  const autostart = route.query.autostart === '1' || route.query.autostart === 'true'
  if (
    autostart &&
    !autoTried &&
    !attempts.value.length &&
    exercise.value &&
    exercise.value.status !== 'analyzing'
  ) {
    autoTried = true
    analyze(true)
  }
})

onUnmounted(() => {
  stopPolling()
  controller?.abort()
})
</script>

<style scoped>
.result-page {
  padding-top: 8px;
}
.nav-action {
  color: var(--xz-primary);
  font-size: 14px;
  padding: 4px 2px;
}
.nav-action.disabled {
  opacity: 0.4;
}
.result-summary {
  padding: 14px 16px;
}
.result-summary__title {
  font-size: 17px;
  font-weight: 600;
}
.result-counts {
  display: flex;
  gap: 8px;
  margin-top: 10px;
}
.wrong-notice {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 10px 12px;
  margin-bottom: 14px;
  border-radius: 10px;
  background: #fff4e6;
  color: #ad6200;
  font-size: 12px;
  line-height: 1.6;
}
html.van-theme-dark .wrong-notice {
  background: #3a2c12;
  color: #f0b429;
}
.wrong-link {
  border: none;
  background: none;
  color: inherit;
  font-size: 12px;
  text-decoration: underline;
  flex: none;
}
.analyzing-card {
  padding: 16px;
}
.analyzing-title {
  font-size: 15px;
  font-weight: 600;
  margin-bottom: 2px;
}
.stage-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 14px 0 4px 4px;
}
.stage {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--xz-text-2);
}
.stage--active {
  color: var(--xz-primary);
  font-weight: 500;
}
.stage--done {
  color: var(--xz-success);
}
.stage-tip {
  margin: 8px 0 0;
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
.error-retry {
  margin-top: 8px;
}
.empty-result {
  padding: 10px 8px;
}
.result-disclaimer {
  margin: 4px 4px 0;
  line-height: 1.6;
}
</style>

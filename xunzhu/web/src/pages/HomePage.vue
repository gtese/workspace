<template>
  <div class="page home-page">
    <header class="home-head">
      <div>
        <p class="home-greet">{{ greeting }}</p>
        <h1 class="page-title">{{ displayName(authState.user) }}</h1>
        <p class="page-sub">{{ subtitle }}</p>
      </div>
      <button class="home-avatar" type="button" @click="router.push('/me')">
        {{ initial }}
      </button>
    </header>

    <StateView
      :state="state"
      :description="state === 'error' ? error || '首页数据加载失败' : ''"
      action-text="重新加载"
      :skeleton-rows="6"
      @retry="load"
    >
      <template #loading>
        <div class="card"><van-skeleton title :row="2" animate /></div>
        <div class="card"><van-skeleton :row="4" animate /></div>
        <div class="card"><van-skeleton :row="3" animate /></div>
      </template>

      <template v-if="state === 'ready'">
        <section class="card card--tint review-hero" @click="goReview">
          <div class="row-between">
            <div>
              <div class="review-hero__label">今日待复习</div>
              <div class="review-hero__count">
                {{ dueCount }}<span class="review-hero__unit">题</span>
              </div>
            </div>
            <van-button
              round
              size="small"
              plain
              class="review-hero__btn"
              :disabled="dueCount === 0"
              @click.stop="goReview"
            >
              {{ dueCount > 0 ? '开始复习' : '今日已完成' }}
            </van-button>
          </div>
          <p class="review-hero__tip">
            {{ dueCount > 0 ? '按遗忘曲线安排，先自测再看解析' : '保持节奏，明天再来巩固' }}
          </p>
        </section>

        <section class="card metrics-card">
          <div class="metric-grid">
            <div class="metric">
              <div class="metric-value">{{ metrics.exercises }}</div>
              <div class="metric-label">累计作业</div>
            </div>
            <div class="metric">
              <div class="metric-value">{{ metrics.accuracy }}</div>
              <div class="metric-label">正确率</div>
            </div>
            <div class="metric">
              <div class="metric-value">{{ metrics.streak }}</div>
              <div class="metric-label">连续天数</div>
            </div>
          </div>
        </section>

        <div class="section-head">
          <span class="section-title">快捷入口</span>
        </div>
        <div class="quick-grid">
          <button class="quick-item" type="button" @click="router.push('/exercise/new')">
            <van-icon name="photograph" />
            <span>拍作业</span>
          </button>
          <button class="quick-item" type="button" @click="router.push('/qa')">
            <van-icon name="chat-o" />
            <span>教材问答</span>
          </button>
          <button class="quick-item" type="button" @click="goReview">
            <van-icon name="notes-o" />
            <span>错题复习</span>
          </button>
        </div>

        <div class="section-head">
          <span class="section-title">最近作业</span>
          <span v-if="exercises.length" class="section-title__extra">{{ exercises.length }} 条</span>
        </div>

        <div v-if="partialError" class="partial-error">
          <van-icon name="warning-o" />
          <span>部分数据加载失败</span>
          <button type="button" class="link" @click="load">重试</button>
        </div>

        <div v-if="exercises.length === 0" class="card">
          <van-empty description="还没有作业记录">
            <van-button type="primary" size="small" round @click="router.push('/exercise/new')">
              拍第一份作业
            </van-button>
          </van-empty>
        </div>
        <div v-else class="card">
          <div
            v-for="item in exercises"
            :key="item.id"
            class="list-item"
            role="button"
            @click="openExercise(item)"
          >
            <div class="list-item__icon"><van-icon name="description-o" /></div>
            <div class="list-item__body">
              <div class="list-item__title">
                {{ item.title || `作业 #${item.id}` }}
              </div>
              <div class="list-item__desc">
                {{ relativeTime(item.created_at) }} · {{ asArray(item.questions).length }} 道题
              </div>
            </div>
            <van-tag :type="exerciseStatusType(item.status)" plain>
              {{ labelOf(EXERCISE_STATUS, item.status) }}
            </van-tag>
            <van-icon name="arrow" class="muted" />
          </div>
        </div>
      </template>
    </StateView>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import StateView from '@/components/StateView.vue'
import { exerciseApi, mistakeApi, statsApi } from '@/api'
import { errorText } from '@/api/client'
import { authState, displayName } from '@/stores/auth'
import { useOnline } from '@/composables/useOnline'
import { EXERCISE_STATUS, exerciseStatusType, labelOf } from '@/utils/labels'
import { asArray, percent, relativeTime } from '@/utils/shape'

const router = useRouter()
const online = useOnline()

const loading = ref(true)
const fatal = ref(false)
const partialError = ref(false)
const error = ref('')
const overview = ref<any>(null)
const plan = ref<any>(null)
const exercises = ref<any[]>([])

const state = computed(() => {
  if (loading.value) return 'loading'
  if (fatal.value) return online.value ? 'error' : 'offline'
  return 'ready'
})

const dueCount = computed(() => {
  const p = plan.value
  if (!p) return 0
  if (typeof p.total === 'number') return p.total
  if (typeof p.count === 'number') return p.count
  if (typeof p.due_count === 'number') return p.due_count
  return asArray(p, ['items', 'reviews', 'plan', 'mistakes', 'data']).length
})

const metrics = computed(() => {
  const s = overview.value || {}
  const exerciseCount =
    s.exercise_count ?? s.exercises ?? s.total_exercises ?? s.done_exercises ?? s.attempt_count
  const accuracy = s.accuracy ?? s.correct_rate ?? s.accuracy_rate ?? s.rate
  const streak = s.streak_days ?? s.streak ?? s.consecutive_days ?? s.days_streak
  return {
    exercises: exerciseCount === undefined || exerciseCount === null ? '—' : String(exerciseCount),
    accuracy:
      accuracy === undefined || accuracy === null
        ? '—'
        : percent(accuracy, Number(accuracy) <= 1 ? 0 : 0),
    streak: streak === undefined || streak === null ? '—' : String(streak)
  }
})

const hour = new Date().getHours()
const greeting = hour < 6 ? '夜深了' : hour < 12 ? '早上好' : hour < 18 ? '下午好' : '晚上好'
const subtitle = computed(() =>
  dueCount.value > 0 ? '先把今天到期的错题过一遍吧' : '拍下作业，按教材分步讲解'
)
const initial = computed(() => (displayName(authState.user) || '同').slice(0, 1))

async function load(): Promise<void> {
  loading.value = true
  fatal.value = false
  partialError.value = false
  error.value = ''
  const results = await Promise.allSettled([
    statsApi.overview(),
    mistakeApi.reviewPlan(),
    exerciseApi.list({ limit: 5 })
  ])

  const [statsResult, planResult, listResult] = results
  const rejected = results.filter((r) => r.status === 'rejected')
  if (rejected.length === results.length) {
    fatal.value = true
    error.value = errorText((rejected[0] as PromiseRejectedResult).reason)
    loading.value = false
    return
  }
  if (rejected.length > 0) {
    partialError.value = true
    error.value = errorText((rejected[0] as PromiseRejectedResult).reason)
  }

  if (statsResult.status === 'fulfilled') overview.value = statsResult.value
  if (planResult.status === 'fulfilled') plan.value = planResult.value
  if (listResult.status === 'fulfilled') {
    exercises.value = asArray(listResult.value, ['items', 'exercises', 'data'])
  }
  loading.value = false
}

function goReview(): void {
  if (dueCount.value > 0) router.push('/mistakes/review')
  else router.push('/mistakes')
}

function openExercise(item: any): void {
  if (!item?.id) return
  router.push(`/exercise/${item.id}/result`)
}

onMounted(load)
</script>

<style scoped>
.home-page {
  padding-top: 22px;
}
.home-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 18px;
}
.home-greet {
  margin: 0 0 2px;
  font-size: 13px;
  color: var(--xz-text-2);
}
.home-avatar {
  width: 42px;
  height: 42px;
  border-radius: 50%;
  border: none;
  background: var(--xz-primary-weak);
  color: var(--xz-primary);
  font-size: 18px;
  font-weight: 600;
  cursor: pointer;
  flex: none;
}
.review-hero {
  cursor: pointer;
  margin-bottom: 14px;
}
.review-hero__label {
  font-size: 13px;
  color: rgba(255, 255, 255, 0.82);
}
.review-hero__count {
  font-size: 34px;
  font-weight: 700;
  line-height: 1.2;
}
.review-hero__unit {
  font-size: 14px;
  font-weight: 400;
  margin-left: 4px;
}
.review-hero__btn {
  color: #fff;
  border-color: rgba(255, 255, 255, 0.7);
}
.review-hero__tip {
  margin: 8px 0 0;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.75);
}
.metrics-card {
  padding: 6px 8px;
}
.partial-error {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  margin-bottom: 10px;
  border-radius: 10px;
  background: #fff8e8;
  color: #ad6200;
  font-size: 12px;
}
html.van-theme-dark .partial-error {
  background: #3a2c12;
  color: #f0b429;
}
.partial-error button {
  margin-left: auto;
  background: none;
  border: none;
  font-size: 12px;
}
</style>

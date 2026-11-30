<template>
  <div class="page child-page">
    <van-nav-bar :title="childName" left-arrow fixed placeholder @click-left="router.back()">
      <template #right>
        <span class="nav-action" @click="openWeekly">周报</span>
      </template>
    </van-nav-bar>

    <section class="card child-head">
      <div class="child-big-avatar">{{ childName.slice(0, 1) }}</div>
      <div class="grow">
        <div class="child-name">{{ childName }}</div>
        <div class="small muted">
          {{ child?.grade || '年级未设置' }}{{ child?.edition ? ' · ' + child.edition : '' }}
        </div>
      </div>
      <van-button size="mini" round plain type="primary" @click="openWeekly">学习周报</van-button>
    </section>

    <van-tabs v-model:active="activeTab" class="child-tabs" @change="onTabChange">
      <van-tab title="作业" name="exercises" />
      <van-tab title="错题" name="mistakes" />
      <van-tab title="掌握度" name="mastery" />
    </van-tabs>

    <!-- 作业 -->
    <template v-if="activeTab === 'exercises'">
      <div v-if="exercisesLoading" class="card"><van-skeleton :row="5" animate /></div>
      <div v-else-if="exercisesError" class="card">
        <van-empty image="error" :description="exercisesError">
          <van-button size="small" type="primary" round @click="loadExercises">重试</van-button>
        </van-empty>
      </div>
      <div v-else-if="exercises.length === 0" class="card">
        <van-empty description="孩子还没有提交过作业" />
      </div>
      <template v-else>
        <article v-for="item in exercises" :key="item.id" class="card exercise-card">
          <div class="row-between">
            <div class="exercise-title">{{ item.title || `作业 #${item.id}` }}</div>
            <van-tag :type="exerciseStatusType(item.status)" plain>
              {{ labelOf(EXERCISE_STATUS, item.status) }}
            </van-tag>
          </div>
          <div class="small muted exercise-meta">
            {{ relativeTime(item.created_at) }} · {{ asArray(item.questions).length }} 道题
          </div>
          <div v-if="asArray(item.attempts).length" class="attempt-links">
            <button
              v-for="attempt in asArray(item.attempts)"
              :key="attempt.id"
              type="button"
              class="attempt-link"
              @click="openAttempt(attempt)"
            >
              第 {{ attempt.q_no ?? attempt.id }} 题
              <van-tag v-if="attempt.is_correct === false" type="danger" plain>错</van-tag>
              <van-icon name="arrow" />
            </button>
          </div>
          <div v-else class="small muted">讲解可在「错题」Tab 或学习周报中查看</div>
        </article>
      </template>
    </template>

    <!-- 错题 -->
    <template v-else-if="activeTab === 'mistakes'">
      <div v-if="mistakesLoading" class="card"><van-skeleton :row="5" animate /></div>
      <div v-else-if="mistakesError" class="card">
        <van-empty image="error" :description="mistakesError">
          <van-button size="small" type="primary" round @click="loadMistakes">重试</van-button>
        </van-empty>
      </div>
      <div v-else-if="mistakes.length === 0" class="card">
        <van-empty description="还没有错题记录" />
      </div>
      <template v-else>
        <article
          v-for="item in mistakes"
          :key="item.id"
          class="card mistake-card"
          role="button"
          @click="openMistake(item)"
        >
          <div class="row wrap">
            <span v-if="item.kp_name" class="pill pill--primary">{{ item.kp_name }}</span>
            <span v-if="item.mastered" class="pill pill--success">已掌握</span>
            <span v-else class="pill pill--warn">待巩固</span>
          </div>
          <p class="mistake-stem">{{ truncate(item.stem || item.question_stem || `错题 #${item.id}`, 90) }}</p>
          <div class="small muted">
            复习 {{ item.review_count ?? 0 }} 次
            <span v-if="item.created_at"> · {{ relativeDate(item.created_at) }}</span>
          </div>
        </article>
      </template>
    </template>

    <!-- 掌握度 -->
    <template v-else>
      <div v-if="masteryLoading" class="card"><van-skeleton :row="6" animate /></div>
      <div v-else-if="masteryError" class="card">
        <van-empty image="error" :description="masteryError">
          <van-button size="small" type="primary" round @click="loadMastery">重试</van-button>
        </van-empty>
      </div>
      <template v-else>
        <section class="card mastery-overview">
          <div class="metric-grid">
            <div class="metric">
              <div class="metric-value">{{ masteryItems.length }}</div>
              <div class="metric-label">知识点</div>
            </div>
            <div class="metric">
              <div class="metric-value">{{ averageMastery }}</div>
              <div class="metric-label">平均掌握度</div>
            </div>
            <div class="metric">
              <div class="metric-value">{{ weakItems.length }}</div>
              <div class="metric-label">薄弱点</div>
            </div>
          </div>
        </section>

        <section v-if="weakItems.length" class="card">
          <div class="section-title weak-title">薄弱知识点</div>
          <div v-for="(item, idx) in weakItems" :key="'weak-' + idx" class="mastery-row">
            <span class="mastery-name">{{ item.name }}</span>
            <div class="mastery-bar">
              <div class="mastery-fill mastery-fill--warn" :style="{ width: pctWidth(item.mastery) }"></div>
            </div>
            <span class="mastery-value">{{ percent(item.mastery) }}</span>
          </div>
        </section>

        <section v-if="masteryItems.length" class="card">
          <div class="section-title weak-title">全部知识点</div>
          <div v-for="(item, idx) in masteryItems" :key="'kp-' + idx" class="mastery-row">
            <span class="mastery-name">{{ item.name }}</span>
            <div class="mastery-bar">
              <div class="mastery-fill" :style="{ width: pctWidth(item.mastery) }"></div>
            </div>
            <span class="mastery-value">{{ percent(item.mastery) }}</span>
          </div>
        </section>

        <div v-if="!masteryItems.length && !weakItems.length" class="card">
          <van-empty description="暂无掌握度数据，完成作业讲解后生成" />
        </div>
      </template>
    </template>

    <van-popup
      v-model:show="showAttempt"
      position="bottom"
      round
      :style="{ height: '82%' }"
      teleport="body"
    >
      <div class="detail-sheet">
        <div class="detail-head">
          <div class="detail-title">讲解详情</div>
          <van-icon name="cross" size="20" @click="showAttempt = false" />
        </div>
        <div class="detail-body">
          <div v-if="attemptLoading" class="card"><van-skeleton :row="6" animate /></div>
          <div v-else-if="attemptError" class="card">
            <van-empty image="error" :description="attemptError">
              <van-button size="small" type="primary" round @click="reloadAttempt">重试</van-button>
            </van-empty>
          </div>
          <AttemptSteps v-else-if="attemptDetail" :attempt="attemptDetail" readonly />
        </div>
      </div>
    </van-popup>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AttemptSteps from '@/components/AttemptSteps.vue'
import { parentApi } from '@/api'
import { errorText } from '@/api/client'
import type { Attempt } from '@/api/types'
import { EXERCISE_STATUS, exerciseStatusType, labelOf } from '@/utils/labels'
import {
  asArray,
  formatDate,
  pctWidth,
  percent,
  relativeTime,
  truncate
} from '@/utils/shape'

const route = useRoute()
const router = useRouter()

const sid = computed(() => String(route.params.sid || ''))
const activeTab = ref<'exercises' | 'mistakes' | 'mastery'>('exercises')
const child = ref<any>(null)
const exercises = ref<any[]>([])
const mistakes = ref<any[]>([])
const masteryData = ref<any>(null)

const exercisesLoading = ref(false)
const exercisesError = ref('')
const mistakesLoading = ref(false)
const mistakesError = ref('')
const masteryLoading = ref(false)
const masteryError = ref('')

const showAttempt = ref(false)
const attemptLoading = ref(false)
const attemptError = ref('')
const attemptDetail = ref<Attempt | null>(null)
let attemptRef: { exerciseId?: string; attemptId?: string } | null = null

const childName = computed(() => child.value?.name || '孩子')

const masteryItems = computed(() => {
  const data = masteryData.value
  const list = asArray(data, ['items', 'mastery', 'kps', 'data'])
  return list.map((item: any) => ({
    name: item.kp_name || item.name || item.knowledge_point || `知识点 #${item.kp_id || item.id}`,
    mastery: item.mastery ?? item.score ?? item.rate ?? 0
  }))
})

const weakItems = computed(() => {
  const data = masteryData.value || {}
  const raw = data.weak || data.weak_top3 || data.weakest || data.weak_points || data.weak_items
  const list = Array.isArray(raw) ? raw : []
  if (list.length) {
    return list.map((item: any) => ({
      name: item.kp_name || item.name || `知识点 #${item.kp_id || item.id}`,
      mastery: item.mastery ?? item.score ?? item.rate ?? 0
    }))
  }
  return [...masteryItems.value].sort((a, b) => Number(a.mastery) - Number(b.mastery)).slice(0, 3)
})

const averageMastery = computed(() => {
  if (!masteryItems.value.length) return '—'
  const sum = masteryItems.value.reduce((acc, item) => acc + Number(item.mastery || 0), 0)
  return percent(sum / masteryItems.value.length)
})

function relativeDate(value?: string): string {
  return value ? formatDate(value) : ''
}

function onTabChange(name: string | number): void {
  const tab = name as 'exercises' | 'mistakes' | 'mastery'
  if (tab === 'exercises' && !exercises.value.length && !exercisesLoading.value) loadExercises()
  if (tab === 'mistakes' && !mistakes.value.length && !mistakesLoading.value) loadMistakes()
  if (tab === 'mastery' && !masteryData.value && !masteryLoading.value) loadMastery()
}

async function loadChild(): Promise<void> {
  try {
    const data = await parentApi.children()
    const list = asArray(data, ['children', 'items', 'data'])
    child.value = list.find((item: any) => String(item.id) === sid.value) || null
  } catch {
    child.value = null
  }
}

async function loadExercises(): Promise<void> {
  exercisesLoading.value = true
  exercisesError.value = ''
  try {
    const data = await parentApi.childExercises(sid.value, { limit: 20 })
    exercises.value = asArray(data, ['items', 'exercises', 'data'])
  } catch (err) {
    exercisesError.value = errorText(err)
  } finally {
    exercisesLoading.value = false
  }
}

async function loadMistakes(): Promise<void> {
  mistakesLoading.value = true
  mistakesError.value = ''
  try {
    const data = await parentApi.childMistakes(sid.value, { limit: 50 })
    mistakes.value = asArray(data, ['items', 'mistakes', 'data'])
  } catch (err) {
    mistakesError.value = errorText(err)
  } finally {
    mistakesLoading.value = false
  }
}

async function loadMastery(): Promise<void> {
  masteryLoading.value = true
  masteryError.value = ''
  try {
    masteryData.value = await parentApi.childMastery(sid.value)
  } catch (err) {
    masteryError.value = errorText(err)
  } finally {
    masteryLoading.value = false
  }
}

async function openAttempt(attempt: any): Promise<void> {
  if (!attempt?.id) return
  attemptRef = { attemptId: String(attempt.id) }
  showAttempt.value = true
  await loadAttempt()
}

async function openMistake(item: any): Promise<void> {
  if (item?.attempt_id) {
    attemptRef = { attemptId: String(item.attempt_id) }
    showAttempt.value = true
    await loadAttempt()
  } else if (item?.analysis_md) {
    // 没有 attempt_id 时用错题自带解析兜底
    attemptRef = null
    attemptDetail.value = {
      id: item.id,
      stem: item.stem,
      analysis_md: item.analysis_md,
      citations: item.citations || []
    } as Attempt
    attemptError.value = ''
    showAttempt.value = true
  }
}

async function loadAttempt(): Promise<void> {
  if (!attemptRef?.attemptId) return
  attemptLoading.value = true
  attemptError.value = ''
  attemptDetail.value = null
  try {
    const data: any = await parentApi.childAttempt(sid.value, attemptRef.attemptId)
    attemptDetail.value = data?.attempt || data?.item || data
  } catch (err) {
    attemptError.value = errorText(err)
  } finally {
    attemptLoading.value = false
  }
}

function reloadAttempt(): void {
  loadAttempt()
}

function openWeekly(): void {
  router.push(`/parent/child/${sid.value}/weekly`)
}


onMounted(async () => {
  const queryTab = String(route.query.tab || '')
  if (queryTab === 'mistakes' || queryTab === 'mastery' || queryTab === 'exercises') {
    activeTab.value = queryTab
  }
  await loadChild()
  if (activeTab.value === 'exercises') loadExercises()
  else if (activeTab.value === 'mistakes') loadMistakes()
  else loadMastery()
})
</script>

<style scoped>
.child-page {
  padding-top: 8px;
}
.nav-action {
  color: var(--xz-primary);
  font-size: 14px;
}
.child-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 16px;
}
.child-big-avatar {
  width: 46px;
  height: 46px;
  border-radius: 50%;
  background: var(--xz-primary-weak);
  color: var(--xz-primary);
  font-size: 19px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
}
.child-name {
  font-size: 17px;
  font-weight: 600;
}
.child-tabs {
  margin: 4px -4px 12px;
}
.child-tabs :deep(.van-tabs__wrap) {
  background: transparent;
}
.exercise-card {
  padding: 14px 16px;
}
.exercise-title {
  font-size: 15px;
  font-weight: 600;
}
.exercise-meta {
  margin-top: 4px;
}
.attempt-links {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}
.attempt-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 1px solid var(--xz-border);
  background: var(--xz-fill);
  border-radius: 99px;
  padding: 5px 12px;
  font-size: 12px;
  color: var(--xz-text);
  cursor: pointer;
}
.mistake-card {
  padding: 13px 14px;
  cursor: pointer;
}
.mistake-stem {
  margin: 8px 0;
  font-size: 14px;
  line-height: 1.6;
}
.mastery-overview {
  padding: 10px 8px;
}
.weak-title {
  margin-bottom: 10px;
}
.mastery-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 0;
}
.mastery-name {
  width: 108px;
  flex: none;
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mastery-bar {
  flex: 1;
  height: 8px;
  border-radius: 99px;
  background: var(--xz-fill);
  overflow: hidden;
}
.mastery-fill {
  height: 100%;
  border-radius: 99px;
  background: linear-gradient(90deg, #2f6fed, #5b8cff);
}
.mastery-fill--warn {
  background: linear-gradient(90deg, #e08a00, #f0b429);
}
.mastery-value {
  width: 42px;
  text-align: right;
  font-size: 12px;
  color: var(--xz-text-2);
  flex: none;
}
.detail-sheet {
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--xz-bg);
}
.detail-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 18px 16px 10px;
  background: var(--xz-card);
  border-bottom: 1px solid var(--xz-border);
}
.detail-title {
  font-size: 17px;
  font-weight: 600;
}
.detail-body {
  flex: 1;
  overflow-y: auto;
  padding: 14px 16px calc(20px + env(safe-area-inset-bottom));
}
</style>

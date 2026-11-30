<template>
  <div class="page mistakes-page">
    <header class="mistakes-head">
      <div>
        <h1 class="page-title">错题本</h1>
        <p class="page-sub">按遗忘曲线复习：先自测，再看解析</p>
      </div>
      <button type="button" class="refresh-btn" :disabled="loading" @click="loadActive(true)">
        <van-icon name="replay" />
      </button>
    </header>

    <section class="card review-card" @click="goReview">
      <div class="row-between">
        <div>
          <div class="review-card__label">今日到期</div>
          <div class="review-card__count">
            {{ dueCount }}<span> 题</span>
          </div>
        </div>
        <van-button round size="small" type="primary" plain :disabled="dueCount === 0">
          {{ dueCount > 0 ? '开始复习' : '暂无到期' }}
        </van-button>
      </div>
      <p class="small muted review-card__tip">
        {{ dueCount > 0 ? '复习后按「忘记/困难/掌握/简单」安排下次时间' : '今天没有到期错题，可翻看下面的错题巩固' }}
      </p>
    </section>

    <van-tabs v-model:active="activeTab" class="mistake-tabs" @change="onTabChange">
      <van-tab title="待复习" name="due" />
      <van-tab title="全部错题" name="all" />
      <van-tab title="已掌握" name="mastered" />
    </van-tabs>

    <div v-if="kpOptions.length > 1" class="filter-row">
      <button
        type="button"
        class="filter-chip"
        :class="{ 'filter-chip--active': !selectedKp }"
        @click="selectedKp = ''"
      >
        全部知识点
      </button>
      <button
        v-for="kp in kpOptions"
        :key="kp.id"
        type="button"
        class="filter-chip"
        :class="{ 'filter-chip--active': selectedKp === kp.id }"
        @click="selectedKp = kp.id"
      >
        {{ kp.name }}
      </button>
    </div>

    <div v-if="showErrorBanner" class="inline-warn">
      <van-icon name="warning-o" /> {{ tabError }}
      <button type="button" class="text-btn" @click="loadActive(true)">重试</button>
    </div>

    <StateView
      :state="state"
      :description="state === 'error' || state === 'offline' ? tabError : emptyText"
      :action-text="state === 'empty' ? '' : '重新加载'"
      :skeleton-rows="5"
      @retry="loadActive(true)"
    >
      <template v-if="state === 'ready'">
        <div class="mistake-list">
          <article
            v-for="item in filteredItems"
            :key="item.id"
            class="card mistake-card"
            role="button"
            @click="openDetail(item)"
          >
            <div class="mistake-head">
              <div class="row wrap">
                <span v-if="item.kp_name" class="pill pill--primary">{{ item.kp_name }}</span>
                <span v-if="item.subject" class="pill">{{ item.subject }}</span>
                <span v-if="isDue(item)" class="pill pill--warn">今日到期</span>
                <span v-if="item.mastered" class="pill pill--success">已掌握</span>
              </div>
              <van-icon name="arrow" class="muted" />
            </div>
            <p class="mistake-stem">{{ truncate(item.stem || item.question_stem || `错题 #${item.id}`, 90) }}</p>
            <div class="mistake-foot small muted">
              <span>复习 {{ item.review_count ?? 0 }} 次</span>
              <span v-if="item.due_at || item.next_review_at">
                · 下次 {{ formatDate(item.due_at || item.next_review_at) }}
              </span>
              <span v-if="item.created_at"> · {{ relativeTime(item.created_at) }}</span>
            </div>
          </article>
        </div>
      </template>
    </StateView>

    <van-popup
      v-model:show="showDetail"
      position="bottom"
      round
      :style="{ height: '82%' }"
      teleport="body"
    >
      <div class="detail-sheet">
        <div class="detail-head">
          <div>
            <div class="detail-title">错题详情</div>
            <div class="small muted">{{ selected?.kp_name || '历史错题' }}</div>
          </div>
          <van-icon name="cross" size="20" @click="showDetail = false" />
        </div>
        <div class="detail-body">
          <div v-if="detailLoading" class="card"><van-skeleton :row="6" animate /></div>
          <div v-else-if="detailError" class="card">
            <van-empty image="error" :description="detailError">
              <van-button size="small" type="primary" round @click="loadDetail">重试</van-button>
            </van-empty>
          </div>
          <template v-else>
            <AttemptSteps v-if="detailAttempt" :attempt="detailAttempt" />
            <div v-else-if="selected?.analysis_md" class="card">
              <MarkdownView :content="selected.analysis_md" :citations="selected.citations || []" />
            </div>
            <div v-else class="card">
              <van-empty description="暂无解析内容，可重新拍照让 AI 讲解" />
            </div>
          </template>
        </div>
      </div>
    </van-popup>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import StateView from '@/components/StateView.vue'
import MarkdownView from '@/components/MarkdownView.vue'
import AttemptSteps from '@/components/AttemptSteps.vue'
import { attemptApi, mistakeApi } from '@/api'
import { errorText } from '@/api/client'
import { useOnline } from '@/composables/useOnline'
import type { Attempt, Mistake } from '@/api/types'
import { asArray, formatDate, parseDate, relativeTime, truncate } from '@/utils/shape'

const router = useRouter()
const online = useOnline()

type TabName = 'due' | 'all' | 'mastered'

const activeTab = ref<TabName>('due')
const dueLoading = ref(true)
const allLoading = ref(false)
const masteredLoading = ref(false)
const dueError = ref('')
const allError = ref('')
const masteredError = ref('')
const plan = ref<any>(null)
const dueItems = ref<Mistake[]>([])
const allItems = ref<Mistake[]>([])
const masteredItems = ref<Mistake[]>([])
const loaded = ref<Record<TabName, boolean>>({ due: false, all: false, mastered: false })
const selectedKp = ref('')

const showDetail = ref(false)
const selected = ref<Mistake | null>(null)
const detailAttempt = ref<Attempt | null>(null)
const detailLoading = ref(false)
const detailError = ref('')

const loading = computed(() =>
  activeTab.value === 'due'
    ? dueLoading.value
    : activeTab.value === 'all'
      ? allLoading.value
      : masteredLoading.value
)

const tabError = computed(() =>
  activeTab.value === 'due'
    ? dueError.value
    : activeTab.value === 'all'
      ? allError.value
      : masteredError.value
)

const list = computed<Mistake[]>(() =>
  activeTab.value === 'due'
    ? dueItems.value
    : activeTab.value === 'all'
      ? allItems.value
      : masteredItems.value
)

const kpOptions = computed(() => {
  const map = new Map<string, string>()
  list.value.forEach((item) => {
    if (item.kp_id !== undefined && item.kp_id !== null) {
      map.set(String(item.kp_id), item.kp_name || `知识点 #${item.kp_id}`)
    }
  })
  return Array.from(map.entries()).map(([id, name]) => ({ id, name }))
})

const filteredItems = computed(() => {
  if (!selectedKp.value) return list.value
  return list.value.filter((item) => String(item.kp_id) === selectedKp.value)
})

const state = computed(() => {
  if (loading.value) return 'loading'
  if (tabError.value && !list.value.length) return online.value ? 'error' : 'offline'
  if (!filteredItems.value.length) return 'empty'
  return 'ready'
})

const showErrorBanner = computed(() => !!tabError.value && list.value.length > 0)

const emptyText = computed(() => {
  if (activeTab.value === 'due') return '今天没有到期错题，保持节奏'
  if (activeTab.value === 'mastered') return '还没有已掌握的错题'
  return '还没有错题记录，先去做一份作业吧'
})

const dueCount = computed(() => {
  if (!plan.value) return 0
  if (typeof plan.value.total === 'number') return plan.value.total
  if (typeof plan.value.due_count === 'number') return plan.value.due_count
  return dueItems.value.length
})

function isDue(item: Mistake): boolean {
  if (item.mastered) return false
  const value = item.due_at || item.next_review_at
  if (!value) return false
  const date = parseDate(value)
  return !Number.isNaN(date.getTime()) && date.getTime() <= Date.now()
}

async function loadDue(silent = false): Promise<void> {
  if (!silent) dueLoading.value = true
  dueError.value = ''
  try {
    const data = await mistakeApi.reviewPlan()
    plan.value = data
    dueItems.value = asArray<Mistake>(data, ['items', 'mistakes', 'reviews', 'plan', 'data'])
    loaded.value.due = true
  } catch (err) {
    dueError.value = errorText(err)
  } finally {
    dueLoading.value = false
  }
}

async function loadAll(silent = false): Promise<void> {
  if (!silent) allLoading.value = true
  allError.value = ''
  try {
    const data = await mistakeApi.list({ mastered: false, limit: 100 })
    allItems.value = asArray<Mistake>(data, ['items', 'mistakes', 'data'])
    loaded.value.all = true
  } catch (err) {
    allError.value = errorText(err)
  } finally {
    allLoading.value = false
  }
}

async function loadMastered(silent = false): Promise<void> {
  if (!silent) masteredLoading.value = true
  masteredError.value = ''
  try {
    const data = await mistakeApi.list({ mastered: true, limit: 100 })
    masteredItems.value = asArray<Mistake>(data, ['items', 'mistakes', 'data'])
    loaded.value.mastered = true
  } catch (err) {
    masteredError.value = errorText(err)
  } finally {
    masteredLoading.value = false
  }
}

function loadActive(force = false): void {
  if (activeTab.value === 'due') {
    if (force || !loaded.value.due) loadDue(force)
    else loadDue(true)
  } else if (activeTab.value === 'all') {
    loadAll(force)
  } else {
    loadMastered(force)
  }
}

function onTabChange(name: string | number): void {
  const tab = name as TabName
  selectedKp.value = ''
  if (!loaded.value[tab]) {
    if (tab === 'due') loadDue()
    else if (tab === 'all') loadAll()
    else loadMastered()
  }
}

function goReview(): void {
  if (dueCount.value === 0) return
  router.push('/mistakes/review')
}

async function openDetail(item: Mistake): Promise<void> {
  selected.value = item
  detailAttempt.value = null
  detailError.value = ''
  showDetail.value = true
  await loadDetail()
}

async function loadDetail(): Promise<void> {
  if (!selected.value) return
  detailLoading.value = true
  detailError.value = ''
  try {
    if (selected.value.attempt_id) {
      detailAttempt.value = await attemptApi.get(selected.value.attempt_id)
    }
  } catch (err) {
    detailError.value = errorText(err)
  } finally {
    detailLoading.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadDue(), loadAll()])
})
</script>

<style scoped>
.mistakes-page {
  padding-top: 22px;
}
.mistakes-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 16px;
}
.refresh-btn {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  border: 1px solid var(--xz-border);
  background: var(--xz-card);
  color: var(--xz-text-2);
  font-size: 17px;
  cursor: pointer;
}
.review-card {
  cursor: pointer;
}
.review-card__label {
  font-size: 12px;
  color: var(--xz-text-2);
}
.review-card__count {
  font-size: 28px;
  font-weight: 700;
  line-height: 1.3;
}
.review-card__count span {
  font-size: 13px;
  font-weight: 400;
  color: var(--xz-text-2);
}
.review-card__tip {
  margin: 6px 0 0;
}
.mistake-tabs {
  margin: 4px -4px 10px;
}
.mistake-tabs :deep(.van-tabs__wrap) {
  background: transparent;
}
.filter-row {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  padding-bottom: 8px;
  margin-bottom: 4px;
}
.filter-chip {
  flex: none;
  border: 1px solid var(--xz-border);
  background: var(--xz-card);
  color: var(--xz-text-2);
  padding: 4px 12px;
  border-radius: 99px;
  font-size: 12px;
  cursor: pointer;
}
.filter-chip--active {
  border-color: var(--xz-primary);
  color: var(--xz-primary);
  background: var(--xz-primary-weak);
}
.mistake-card {
  padding: 13px 14px;
  cursor: pointer;
}
.mistake-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 8px;
}
.mistake-stem {
  margin: 0 0 8px;
  font-size: 14px;
  line-height: 1.6;
  color: var(--xz-text);
}
.mistake-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 2px;
}
.inline-warn {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  margin-bottom: 10px;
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
  align-items: flex-start;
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

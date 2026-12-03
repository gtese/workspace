<template>
  <div class="page admin-page">
    <header class="admin-head">
      <div>
        <h1 class="page-title">管理看板</h1>
        <p class="page-sub">教材、用户与调用成本概览</p>
      </div>
      <button type="button" class="refresh-btn" :disabled="loading" @click="load">
        <van-icon name="replay" />
      </button>
    </header>

    <StateView
      :state="state"
      :description="state === 'error' || state === 'offline' ? error : ''"
      action-text="重新加载"
      :skeleton-rows="7"
      @retry="load"
    >
      <template #loading>
        <div class="card"><van-skeleton title :row="3" animate /></div>
        <div class="card"><van-skeleton :row="5" animate /></div>
      </template>

      <template v-if="state === 'ready'">
        <div v-if="partialError" class="inline-warn">
          <van-icon name="warning-o" /> {{ partialError }}
          <button type="button" class="text-btn" @click="load">重试</button>
        </div>

        <section class="card">
          <div class="metric-grid metric-grid--4">
            <div class="metric">
              <div class="metric-value">{{ stats.users }}</div>
              <div class="metric-label">用户数</div>
            </div>
            <div class="metric">
              <div class="metric-value">{{ stats.textbooks }}</div>
              <div class="metric-label">教材数</div>
            </div>
            <div class="metric">
              <div class="metric-value">{{ stats.exercises }}</div>
              <div class="metric-label">作业数</div>
            </div>
            <div class="metric">
              <div class="metric-value">{{ stats.failed }}</div>
              <div class="metric-label">失败任务</div>
            </div>
          </div>
          <div class="divider"></div>
          <div class="row-between">
            <span class="small muted">近 30 天模型成本</span>
            <span class="cost-value">¥{{ usageTotal }}</span>
          </div>
        </section>

        <div class="quick-grid admin-quick">
          <button type="button" class="quick-item" @click="router.push('/admin/textbooks')">
            <van-icon name="notes-o" />
            <span>教材</span>
          </button>
          <button type="button" class="quick-item" @click="router.push('/admin/users')">
            <van-icon name="friends-o" />
            <span>用户</span>
          </button>
          <button type="button" class="quick-item" @click="router.push('/admin/invites')">
            <van-icon name="coupon-o" />
            <span>邀请码</span>
          </button>
        </div>

        <section class="card">
          <div class="row-between usage-head">
            <span class="section-title">每日成本</span>
            <span class="small muted">近 {{ usageItems.length }} 天</span>
          </div>
          <div v-if="usageItems.length" class="usage-list">
            <div v-for="item in usageItems" :key="item.date" class="usage-row">
              <span class="usage-date">{{ item.date }}</span>
              <div class="usage-bar">
                <div class="usage-fill" :style="{ width: item.width }"></div>
              </div>
              <span class="usage-cost">¥{{ item.costText }}</span>
            </div>
          </div>
          <van-empty v-else description="暂无成本数据" />
        </section>

        <section class="card">
          <div class="row-between usage-head">
            <span class="section-title">最近审计</span>
            <span class="small muted">最近 {{ auditItems.length }} 条</span>
          </div>
          <div v-if="auditItems.length">
            <div v-for="(item, index) in auditItems" :key="index" class="audit-row">
              <div class="audit-dot"></div>
              <div class="grow">
                <div class="audit-action">{{ item.action }}</div>
                <div class="small muted">{{ item.meta }}</div>
              </div>
              <span class="small muted">{{ item.time }}</span>
            </div>
          </div>
          <van-empty v-else description="暂无审计记录" />
        </section>
      </template>
    </StateView>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import StateView from '@/components/StateView.vue'
import { adminApi } from '@/api'
import { errorText } from '@/api/client'
import { useOnline } from '@/composables/useOnline'
import { asArray, formatDateTime, relativeTime } from '@/utils/shape'

const router = useRouter()
const online = useOnline()

const loading = ref(true)
const error = ref('')
const partialError = ref('')
const statsRaw = ref<any>(null)
const usageRaw = ref<any>(null)
const auditRaw = ref<any>(null)

const state = computed(() => {
  if (loading.value) return 'loading'
  if (error.value) return online.value ? 'error' : 'offline'
  return 'ready'
})

function num(value: any): string {
  if (value === undefined || value === null) return '—'
  if (typeof value === 'object') {
    const total = value.total ?? value.count ?? value.value
    return total === undefined ? '—' : String(total)
  }
  return String(value)
}

const stats = computed(() => {
  const s = statsRaw.value || {}
  return {
    users: num(s.users_count ?? s.users ?? s.total_users ?? s.students_count),
    textbooks: num(s.textbooks_count ?? s.textbooks ?? s.total_textbooks),
    exercises: num(s.exercises_count ?? s.exercises ?? s.total_exercises),
    failed: num(s.failed_jobs ?? s.failed_jobs_count ?? s.failed_tasks)
  }
})

const usageAll = computed(() => {
  const raw = usageRaw.value
  const list = asArray(raw, ['items', 'usage', 'days', 'data'])
  return list
    .map((item: any) => {
      const cost = Number(item.cost_cny ?? item.cost ?? item.amount ?? 0) || 0
      return {
        date: String(item.date || item.day || '').slice(5),
        cost,
        costText: cost.toFixed(2)
      }
    })
    .filter((item: any) => item.date)
})

const usageItems = computed(() => {
  const arr = usageAll.value.slice(-14)
  const max = Math.max(...arr.map((item) => item.cost), 0.01)
  return arr.map((item) => ({
    ...item,
    width: `${Math.max(2, Math.round((item.cost / max) * 100))}%`
  }))
})

const usageTotal = computed(() => {
  const explicit = usageRaw.value?.total_cost_cny ?? usageRaw.value?.total_cost
  if (explicit !== undefined) return Number(explicit).toFixed(2)
  const total = usageAll.value.reduce((acc, item) => acc + item.cost, 0)
  return total.toFixed(2)
})

const auditItems = computed(() => {
  const list = asArray(auditRaw.value, ['items', 'audit', 'logs', 'data'])
  return list.slice(0, 8).map((item: any) => {
    const action = item.action || item.event || item.type || '操作'
    const actor = item.actor_name || item.actor_id || item.user_id
    const target = item.target ? `目标 ${item.target}` : ''
    let detailText = ''
    const detail = item.detail
    if (typeof detail === 'string') detailText = detail
    else if (detail && typeof detail === 'object') {
      detailText = Object.keys(detail)
        .slice(0, 3)
        .map((key) => `${key}=${JSON.stringify(detail[key])}`)
        .join(' ')
    }
    const at = item.created_at || item.time
    return {
      action: String(action),
      meta:
        [actor !== undefined ? `#${actor}` : '', target, detailText].filter(Boolean).join(' · ') ||
        '—',
      time: at ? relativeTime(at) : formatDateTime(at)
    }
  })
})

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  partialError.value = ''
  const results = await Promise.allSettled([
    adminApi.stats(),
    adminApi.usage(30),
    adminApi.audit(20)
  ])
  const [statsRes, usageRes, auditRes] = results
  const rejected = results.filter((r) => r.status === 'rejected')
  if (rejected.length === results.length) {
    error.value = errorText((rejected[0] as PromiseRejectedResult).reason)
    loading.value = false
    return
  }
  if (rejected.length > 0) {
    partialError.value = `部分数据加载失败：${errorText((rejected[0] as PromiseRejectedResult).reason)}`
  }
  if (statsRes.status === 'fulfilled') statsRaw.value = statsRes.value
  if (usageRes.status === 'fulfilled') usageRaw.value = usageRes.value
  if (auditRes.status === 'fulfilled') auditRaw.value = auditRes.value
  loading.value = false
}

onMounted(load)
</script>

<style scoped>
.admin-page {
  padding-top: 22px;
}
.admin-head {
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
.admin-quick {
  margin-bottom: 4px;
}
.cost-value {
  font-size: 17px;
  font-weight: 700;
  color: var(--xz-primary);
}
.usage-head {
  margin-bottom: 10px;
}
.usage-list {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.usage-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.usage-date {
  width: 42px;
  font-size: 11px;
  color: var(--xz-text-2);
  flex: none;
}
.usage-bar {
  flex: 1;
  height: 8px;
  border-radius: 99px;
  background: var(--xz-fill);
  overflow: hidden;
}
.usage-fill {
  height: 100%;
  border-radius: 99px;
  background: linear-gradient(90deg, #2f6fed, #7ea3ff);
}
.usage-cost {
  width: 46px;
  text-align: right;
  font-size: 11px;
  color: var(--xz-text-2);
  flex: none;
}
.audit-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 7px 0;
  border-bottom: 1px solid var(--xz-border);
}
.audit-row:last-child {
  border-bottom: none;
}
.audit-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--xz-primary);
  margin-top: 7px;
  flex: none;
}
.audit-action {
  font-size: 13px;
  color: var(--xz-text);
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
}
</style>

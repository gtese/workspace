<template>
  <div class="page weekly-page">
    <van-nav-bar title="学习周报" left-arrow fixed placeholder @click-left="router.back()" />

    <div v-if="loading" class="card"><van-skeleton title :row="6" animate /></div>

    <div v-else-if="error" class="card">
      <van-empty image="error" :description="error">
        <van-button size="small" type="primary" round @click="load">重新加载</van-button>
      </van-empty>
    </div>

    <div v-else-if="!report" class="card">
      <van-empty description="还没有周报数据，孩子完成作业后生成" />
    </div>

    <template v-else>
      <section class="card weekly-hero">
        <div class="weekly-week">{{ weekRange }}</div>
        <h2 class="weekly-title">{{ childName }}的学习周报</h2>
        <p class="small muted weekly-sub">
          {{ summaryText }}
        </p>
      </section>

      <section class="card">
        <div class="metric-grid">
          <div class="metric">
            <div class="metric-value">{{ metrics.exercises }}</div>
            <div class="metric-label">完成作业</div>
          </div>
          <div class="metric">
            <div class="metric-value">{{ metrics.accuracy }}</div>
            <div class="metric-label">正确率</div>
          </div>
          <div class="metric">
            <div class="metric-value">{{ metrics.third }}</div>
            <div class="metric-label">{{ metrics.thirdLabel }}</div>
          </div>
        </div>
      </section>

      <section v-if="summaryMd" class="card">
        <div class="section-title weekly-section">本周小结</div>
        <MarkdownView :content="summaryMd" />
      </section>

      <section v-if="weakItems.length" class="card">
        <div class="section-title weekly-section">薄弱知识点</div>
        <div v-for="(item, idx) in weakItems" :key="'w-' + idx" class="weekly-weak">
          <div class="row-between">
            <span class="weak-name">{{ item.name }}</span>
            <span class="small muted">{{ item.masteryText }}</span>
          </div>
          <div class="weak-bar">
            <div class="weak-fill" :style="{ width: item.width }"></div>
          </div>
        </div>
      </section>

      <section v-if="subjectRows.length" class="card">
        <div class="section-title weekly-section">学科情况</div>
        <div v-for="(row, idx) in subjectRows" :key="'s-' + idx" class="subject-row">
          <span class="subject-name">{{ row.name }}</span>
          <span class="small muted">{{ row.text }}</span>
        </div>
      </section>

      <section v-if="suggestions.length" class="card suggestion-card">
        <div class="section-title weekly-section">给家长的建议</div>
        <ul class="suggestion-list">
          <li v-for="(item, idx) in suggestions" :key="'t-' + idx">{{ item }}</li>
        </ul>
      </section>

      <p class="small muted weekly-tip">
        周报用于了解学习节奏，不排名、不公开；若有疑问请与孩子和老师沟通。
      </p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import MarkdownView from '@/components/MarkdownView.vue'
import { parentApi } from '@/api'
import { errorText } from '@/api/client'
import { formatDate, pctWidth, percent } from '@/utils/shape'

const route = useRoute()
const router = useRouter()

const sid = computed(() => String(route.params.sid || ''))
const loading = ref(true)
const error = ref('')
const report = ref<any>(null)
const childName = ref('孩子')

const metrics = computed(() => {
  const r = report.value || {}
  const exercises =
    r.exercise_count ?? r.exercises ?? r.attempt_count ?? r.done_count ?? r.total_exercises
  const accuracy = r.accuracy ?? r.correct_rate ?? r.accuracy_rate
  const days = r.study_days ?? r.days ?? r.active_days
  const attempts = r.attempts ?? r.attempt_count
  const hasDays = days !== undefined && days !== null
  return {
    exercises: exercises ?? '—',
    accuracy: accuracy !== undefined && accuracy !== null ? percent(accuracy) : '—',
    third: hasDays ? days : attempts ?? '—',
    thirdLabel: hasDays ? '学习天数' : '讲解数'
  }
})

const weekRange = computed(() => {
  const r = report.value || {}
  const start = r.week_start || r.start_date || r.period_start
  const end = r.week_end || r.end_date || r.period_end
  if (start) {
    if (end) return `${formatDate(start)} ~ ${formatDate(end)}`
    const startDate = new Date(start)
    if (!Number.isNaN(startDate.getTime())) {
      startDate.setDate(startDate.getDate() + 6)
      return `${formatDate(start)} ~ ${formatDate(startDate)}`
    }
  }
  if (end) return `— ~ ${formatDate(end)}`
  return '本周'
})

const summaryText = computed(() => {
  const r = report.value || {}
  if (typeof r.summary === 'string' && r.summary) return r.summary
  if (typeof r.comment === 'string' && r.comment) return r.comment
  return '本周学习情况汇总，数据来自作业与错题记录。'
})

const summaryMd = computed(() => {
  const r = report.value || {}
  return r.summary_md || r.analysis_md || r.report_md || ''
})

const weakItems = computed(() => {
  const r = report.value || {}
  const raw = r.top_weak || r.weak_points || r.weak_kps || r.weak_top3 || r.weakest
  const list = Array.isArray(raw) ? raw : []
  return list.map((item: any) => {
    const mastery = item.mastery ?? item.score ?? item.rate
    return {
      name: item.kp_name || item.name || `知识点 #${item.kp_id || item.id}`,
      masteryText:
        item.mastery !== undefined || item.score !== undefined || item.rate !== undefined
          ? percent(mastery)
          : item.wrong !== undefined
            ? `错 ${item.wrong} 次`
            : '待加强',
      width: mastery !== undefined ? pctWidth(mastery) : '35%'
    }
  })
})

const subjectRows = computed(() => {
  const r = report.value || {}
  const raw = r.subjects || r.subject_stats
  if (Array.isArray(raw)) {
    return raw.map((item: any) => ({
      name: item.subject || item.name || '学科',
      text:
        item.accuracy !== undefined
          ? `正确率 ${percent(item.accuracy)}`
          : item.count !== undefined
            ? `${item.count} 道`
            : '—'
    }))
  }
  if (raw && typeof raw === 'object') {
    return Object.entries(raw).map(([name, value]: [string, any]) => ({
      name,
      text:
        typeof value === 'object' && value?.accuracy !== undefined
          ? `正确率 ${percent(value.accuracy)}`
          : String(value)
    }))
  }
  return []
})

const suggestions = computed(() => {
  const r = report.value || {}
  const raw = r.suggestions || r.advice || r.tips
  if (Array.isArray(raw)) return raw.filter((x: any) => typeof x === 'string')
  if (typeof r.suggestion === 'string' && r.suggestion) return [r.suggestion]
  return []
})

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const data: any = await parentApi.childWeekly(sid.value)
    report.value = data?.report || data?.weekly_report || data?.data || data || null
    if (report.value?.student_name) childName.value = report.value.student_name
    else if (data?.child?.name) childName.value = data.child.name
    else if (data?.student?.name) childName.value = data.student.name
  } catch (err) {
    error.value = errorText(err)
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.weekly-page {
  padding-top: 8px;
}
.weekly-hero {
  background: linear-gradient(135deg, #2f6fed 0%, #5b8cff 100%);
  color: #fff;
  box-shadow: 0 8px 22px rgba(47, 111, 237, 0.24);
}
html.van-theme-dark .weekly-hero {
  background: linear-gradient(135deg, #22437f 0%, #2f5fb8 100%);
  border: none;
}
.weekly-week {
  font-size: 12px;
  color: rgba(255, 255, 255, 0.78);
}
.weekly-title {
  margin: 4px 0 6px;
  font-size: 20px;
  font-weight: 700;
}
.weekly-sub {
  color: rgba(255, 255, 255, 0.85);
  margin: 0;
}
.weekly-section {
  margin-bottom: 10px;
}
.weekly-weak {
  margin-bottom: 10px;
}
.weak-name {
  font-size: 14px;
}
.weak-bar {
  height: 8px;
  border-radius: 99px;
  background: var(--xz-fill);
  overflow: hidden;
  margin-top: 5px;
}
.weak-fill {
  height: 100%;
  background: linear-gradient(90deg, #e08a00, #f0b429);
  border-radius: 99px;
}
.subject-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 0;
  border-bottom: 1px solid var(--xz-border);
}
.subject-row:last-child {
  border-bottom: none;
}
.subject-name {
  font-size: 14px;
  font-weight: 500;
}
.suggestion-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.8;
  color: var(--xz-text-2);
}
.weekly-tip {
  margin: 4px 4px 0;
  line-height: 1.6;
}
</style>

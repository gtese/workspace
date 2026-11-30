<template>
  <div class="page parent-page">
    <header class="parent-head">
      <div>
        <h1 class="page-title">孩子</h1>
        <p class="page-sub">只读视角 · 查看作业与学习情况</p>
      </div>
      <button type="button" class="refresh-btn" :disabled="loading" @click="reload">
        <van-icon name="replay" />
      </button>
    </header>

    <StateView
      :state="pageState"
      :description="pageState === 'error' || pageState === 'offline' ? error : ''"
      action-text="重新加载"
      :skeleton-rows="5"
      @retry="reload"
    >
      <template #empty>
        <div class="card">
          <van-empty description="还没有绑定孩子">
            <van-button size="small" type="primary" round @click="router.push('/me')">
              去绑定
            </van-button>
          </van-empty>
        </div>
      </template>
      <template #loading>
        <div class="card"><van-skeleton title :row="3" animate /></div>
        <div class="card"><van-skeleton :row="5" animate /></div>
      </template>

      <template v-if="pageState === 'ready'">
        <div v-if="error" class="inline-warn">
          <van-icon name="warning-o" /> {{ error }}
          <button type="button" class="text-btn" @click="reload">重试</button>
        </div>

        <section class="card switch-card">
          <div class="small muted switch-label">当前查看</div>
          <div class="child-switch">
            <button
              v-for="child in children"
              :key="child.id"
              type="button"
              class="child-chip"
              :class="{ 'child-chip--active': String(child.id) === String(selectedSid) }"
              @click="selectChild(child)"
            >
              <span class="child-avatar">{{ (child.name || '孩').slice(0, 1) }}</span>
              <span class="child-meta">
                <span class="child-name">{{ child.name || '孩子' }}</span>
                <span class="child-grade">{{ child.grade || '年级未设置' }}</span>
              </span>
            </button>
          </div>
        </section>

        <div class="quick-grid parent-quick">
          <button type="button" class="quick-item" @click="openChild('exercises')">
            <van-icon name="description-o" />
            <span>作业</span>
          </button>
          <button type="button" class="quick-item" @click="openChild('mistakes')">
            <van-icon name="notes-o" />
            <span>错题</span>
          </button>
          <button type="button" class="quick-item" @click="openChild('mastery')">
            <van-icon name="chart-trending-o" />
            <span>掌握度</span>
          </button>
        </div>

        <div class="section-head">
          <span class="section-title">最近作业</span>
          <span class="section-title__extra" @click="openWeekly">学习周报 ›</span>
        </div>

        <div v-if="exercisesLoading" class="card"><van-skeleton :row="4" animate /></div>
        <div v-else-if="exercisesError" class="card">
          <van-empty image="error" :description="exercisesError">
            <van-button size="small" type="primary" round @click="loadExercises">重试</van-button>
          </van-empty>
        </div>
        <div v-else-if="exercises.length === 0" class="card">
          <van-empty description="孩子还没有提交过作业" />
        </div>
        <div v-else class="card">
          <div
            v-for="item in exercises"
            :key="item.id"
            class="list-item"
            role="button"
            @click="openChild('exercises')"
          >
            <div class="list-item__icon"><van-icon name="description-o" /></div>
            <div class="list-item__body">
              <div class="list-item__title">{{ item.title || `作业 #${item.id}` }}</div>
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

        <p class="small muted parent-tip">
          家长端为只读视角，不能代替孩子提交作业；如需解绑请联系管理员。
        </p>
      </template>
    </StateView>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import StateView from '@/components/StateView.vue'
import { parentApi } from '@/api'
import { errorText } from '@/api/client'
import { useOnline } from '@/composables/useOnline'
import { EXERCISE_STATUS, exerciseStatusType, labelOf } from '@/utils/labels'
import { asArray, relativeTime } from '@/utils/shape'

const router = useRouter()
const online = useOnline()

const loading = ref(true)
const error = ref('')
const children = ref<any[]>([])
const selectedSid = ref<string>('')
const exercises = ref<any[]>([])
const exercisesLoading = ref(false)
const exercisesError = ref('')

const CHILD_KEY = 'xz.parentChild'

const pageState = computed(() => {
  if (loading.value) return 'loading'
  if (error.value && children.value.length === 0) return online.value ? 'error' : 'offline'
  if (children.value.length === 0) return 'empty'
  return 'ready'
})

function currentChild(): any {
  return children.value.find((c) => String(c.id) === String(selectedSid.value)) || children.value[0]
}

function selectChild(child: any): void {
  selectedSid.value = String(child.id)
  try {
    localStorage.setItem(CHILD_KEY, selectedSid.value)
  } catch {
    // ignore
  }
  loadExercises()
}

async function reload(): Promise<void> {
  loading.value = true
  error.value = ''
  exercisesError.value = ''
  try {
    const data = await parentApi.children()
    children.value = asArray(data, ['children', 'items', 'data'])
    let stored: string | null = null
    try {
      stored = localStorage.getItem(CHILD_KEY)
    } catch {
      stored = null
    }
    const fallback = children.value[0]?.id
    selectedSid.value =
      (stored && children.value.some((c) => String(c.id) === stored) ? stored : String(fallback || '')) || ''
    if (children.value.length) {
      try {
        localStorage.setItem(CHILD_KEY, selectedSid.value)
      } catch {
        // ignore
      }
      await loadExercises()
    }
  } catch (err) {
    error.value = errorText(err)
  } finally {
    loading.value = false
  }
}

async function loadExercises(): Promise<void> {
  if (!selectedSid.value) return
  exercisesLoading.value = true
  exercisesError.value = ''
  try {
    const data = await parentApi.childExercises(selectedSid.value, { limit: 10 })
    exercises.value = asArray(data, ['items', 'exercises', 'data'])
  } catch (err) {
    exercisesError.value = errorText(err)
  } finally {
    exercisesLoading.value = false
  }
}

function openChild(tab: 'exercises' | 'mistakes' | 'mastery'): void {
  if (!selectedSid.value) return
  router.push({ path: `/parent/child/${selectedSid.value}`, query: { tab } })
}

function openWeekly(): void {
  if (!selectedSid.value) return
  router.push(`/parent/child/${selectedSid.value}/weekly`)
}

onMounted(reload)
</script>

<style scoped>
.parent-page {
  padding-top: 22px;
}
.parent-head {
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
.switch-label {
  margin-bottom: 8px;
}
.child-switch {
  display: flex;
  gap: 10px;
  overflow-x: auto;
  padding-bottom: 2px;
}
.child-chip {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--xz-border);
  background: var(--xz-card);
  border-radius: 12px;
  padding: 8px 12px;
  cursor: pointer;
}
.child-chip--active {
  border-color: var(--xz-primary);
  background: var(--xz-primary-weak);
}
.child-avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--xz-fill);
  color: var(--xz-primary);
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
}
.child-meta {
  display: flex;
  flex-direction: column;
  text-align: left;
}
.child-name {
  font-size: 14px;
  font-weight: 600;
}
.child-grade {
  font-size: 11px;
  color: var(--xz-text-2);
}
.parent-quick {
  margin-bottom: 4px;
}
.parent-tip {
  margin: 18px 4px 0;
  line-height: 1.6;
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

<template>
  <div class="page admin-invites">
    <van-nav-bar title="邀请码" left-arrow fixed placeholder @click-left="router.back()" />

    <header class="invites-head">
      <h1 class="page-title">邀请码</h1>
      <p class="page-sub">家长绑定孩子需一次性邀请码，24 小时内有效</p>
    </header>

    <section class="card create-card">
      <div class="small muted">生成给指定学生（管理员必须选择学生）</div>
      <van-field
        :model-value="selectedStudentName"
        readonly
        is-link
        label="学生"
        placeholder="请选择要邀请家长的学生"
        @click="showStudents = true"
      />
      <van-button
        block
        round
        type="primary"
        :loading="creating"
        :disabled="!selectedStudent"
        class="create-btn"
        @click="createInvite"
      >
        生成邀请码
      </van-button>
      <p v-if="createError" class="small error-text">{{ createError }}</p>
    </section>

    <div class="section-head">
      <span class="section-title">全部邀请码</span>
      <span class="section-title__extra" @click="load">刷新</span>
    </div>

    <StateView
      :state="state"
      :description="state === 'error' || state === 'offline' ? error : '还没有邀请码'"
      action-text="重新加载"
      :skeleton-rows="5"
      @retry="load"
    >
      <template #loading>
        <div class="card"><van-skeleton :row="4" animate /></div>
      </template>

      <template v-if="state === 'ready'">
        <article v-for="(invite, idx) in invites" :key="invite.id ?? invite.code ?? idx" class="card invite-row">
          <div class="row-between">
            <div class="invite-code">{{ invite.code || '••••••' }}</div>
            <van-tag :type="statusOf(invite).type" plain>{{ statusOf(invite).text }}</van-tag>
          </div>
          <div class="small muted invite-meta">
            学生 {{ invite.student_name || (invite.student_id ? '#' + invite.student_id : '通用') }}
            <span v-if="invite.created_at"> · 创建于 {{ formatDateTime(invite.created_at) }}</span>
          </div>
          <div class="small muted invite-meta">
            过期时间：{{ invite.expires_at ? formatDateTime(invite.expires_at) : '—' }}
          </div>
          <van-button
            v-if="invite.code"
            size="mini"
            plain
            round
            type="primary"
            class="copy-btn"
            @click="copyCode(invite.code)"
          >
            复制
          </van-button>
        </article>
      </template>
    </StateView>

    <van-action-sheet
      v-model:show="showStudents"
      :actions="studentActions"
      title="选择学生"
      cancel-text="取消"
      close-on-click-action
      @select="onSelectStudent"
    />

    <van-popup v-model:show="showCode" position="bottom" round teleport="body">
      <div class="code-sheet">
        <div class="code-title">邀请码已生成</div>
        <p class="small muted">发给家长，24 小时内有效且只能使用一次。</p>
        <div class="big-code">{{ createdCode }}</div>
        <van-button block round type="primary" @click="copyCode(createdCode)">复制邀请码</van-button>
        <van-button block round plain class="code-close" @click="showCode = false">关闭</van-button>
      </div>
    </van-popup>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { showToast } from 'vant'
import StateView from '@/components/StateView.vue'
import { adminApi, inviteApi } from '@/api'
import { errorText } from '@/api/client'
import { useOnline } from '@/composables/useOnline'
import type { Invite, User } from '@/api/types'
import { asArray, formatDateTime } from '@/utils/shape'

const router = useRouter()
const online = useOnline()

const loading = ref(true)
const error = ref('')
const invites = ref<Invite[]>([])
const students = ref<User[]>([])
const selectedStudent = ref<User | null>(null)
const showStudents = ref(false)
const creating = ref(false)
const createError = ref('')
const showCode = ref(false)
const createdCode = ref('')

const selectedStudentName = computed(() => selectedStudent.value?.name || '')

const studentActions = computed(() =>
  students.value.map((student) => ({
    name: student.name || `学生 #${student.id}`,
    subname: student.grade ? `${student.grade} · open_id ${student.feishu_open_id || student.id}` : '',
    id: student.id
  }))
)

const state = computed(() => {
  if (loading.value) return 'loading'
  if (error.value) return online.value ? 'error' : 'offline'
  if (invites.value.length === 0) return 'empty'
  return 'ready'
})

function statusOf(invite: Invite): { text: string; type: 'success' | 'danger' | 'default' } {
  const used = invite.used === true || !!invite.used_at || !!invite.used_by
  if (used) return { text: '已使用', type: 'default' }
  const expires = invite.expires_at || invite.expire_at
  if (expires) {
    const time = new Date(expires).getTime()
    if (!Number.isNaN(time) && time < Date.now()) return { text: '已过期', type: 'danger' }
  }
  return { text: '未使用', type: 'success' }
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const [inviteRes, studentRes] = await Promise.allSettled([
      inviteApi.list(),
      adminApi.users({ role: 'student', limit: 100 })
    ])
    if (inviteRes.status === 'fulfilled') {
      invites.value = asArray<Invite>(inviteRes.value, ['items', 'invites', 'data'])
    } else {
      throw inviteRes.reason
    }
    if (studentRes.status === 'fulfilled') {
      students.value = asArray<User>(studentRes.value, ['items', 'users', 'data'])
    }
  } catch (err) {
    error.value = errorText(err)
  } finally {
    loading.value = false
  }
}

function onSelectStudent(action: any): void {
  const student = students.value.find((item) => String(item.id) === String(action.id))
  selectedStudent.value = student || null
  showStudents.value = false
}

async function createInvite(): Promise<void> {
  if (creating.value) return
  if (!selectedStudent.value) {
    createError.value = '请先选择学生（管理员生成邀请码必须指定学生）'
    return
  }
  creating.value = true
  createError.value = ''
  try {
    const data: any = await inviteApi.create({ student_id: selectedStudent.value.id })
    const invite = data?.invite || data?.data || data
    createdCode.value = invite?.code || data?.code || ''
    if (!createdCode.value) throw new Error('后端未返回邀请码明文')
    showCode.value = true
    await load()
  } catch (err) {
    createError.value = errorText(err)
  } finally {
    creating.value = false
  }
}

async function copyCode(code: string): Promise<void> {
  if (!code) return
  try {
    await navigator.clipboard.writeText(code)
    showToast('已复制')
  } catch {
    createError.value = `复制失败，请手动记录：${code}`
  }
}

onMounted(load)
</script>

<style scoped>
.admin-invites {
  padding-top: 8px;
}
.invites-head {
  margin: 6px 0 16px;
}
.create-card {
  padding: 14px 16px;
}
.create-btn {
  margin-top: 12px;
}
.invite-row {
  padding: 13px 15px;
  position: relative;
}
.invite-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 2px;
  color: var(--xz-primary);
}
.invite-meta {
  margin-top: 4px;
}
.copy-btn {
  margin-top: 8px;
}
.error-text {
  color: var(--xz-danger);
  margin: 8px 2px 0;
}
.code-sheet {
  padding: 22px 18px calc(22px + env(safe-area-inset-bottom));
}
.code-title {
  font-size: 18px;
  font-weight: 700;
}
.big-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  text-align: center;
  font-size: 30px;
  font-weight: 700;
  letter-spacing: 6px;
  color: var(--xz-primary);
  background: var(--xz-fill);
  border-radius: 12px;
  padding: 18px 10px;
  margin: 16px 0;
}
.code-close {
  margin-top: 10px;
}
</style>

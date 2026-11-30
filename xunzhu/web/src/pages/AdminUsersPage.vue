<template>
  <div class="page admin-users">
    <van-nav-bar title="用户与年级" left-arrow fixed placeholder @click-left="router.back()" />

    <header class="users-head">
      <h1 class="page-title">用户</h1>
      <p class="page-sub">设置学生年级/版本与账号角色</p>
    </header>

    <van-search
      v-model="q"
      placeholder="搜索姓名 / open_id"
      shape="round"
      background="transparent"
      @search="load"
      @clear="load"
    />

    <van-tabs v-model:active="roleFilter" class="role-tabs" @change="load">
      <van-tab title="全部" name="all" />
      <van-tab title="学生" name="student" />
      <van-tab title="家长" name="parent" />
      <van-tab title="管理员" name="admin" />
    </van-tabs>

    <StateView
      :state="state"
      :description="state === 'error' || state === 'offline' ? error : '没有匹配的用户'"
      action-text="重新加载"
      :skeleton-rows="5"
      @retry="load"
    >
      <template #loading>
        <div class="card"><van-skeleton avatar title :row="2" animate /></div>
        <div class="card"><van-skeleton avatar title :row="2" animate /></div>
      </template>

      <template v-if="state === 'ready'">
        <div v-if="notice" class="inline-warn">
          <van-icon name="info-o" /> {{ notice }}
        </div>
        <article
          v-for="user in users"
          :key="user.id"
          class="card user-card"
          role="button"
          @click="openEditor(user)"
        >
          <div class="user-avatar">{{ (user.name || '用').slice(0, 1) }}</div>
          <div class="grow">
            <div class="user-name">
              {{ user.name || '未命名' }}
              <van-tag plain type="primary" round>{{ roleLabel(user.role) }}</van-tag>
              <van-tag v-if="user.status && user.status !== 'active'" type="danger" plain>停用</van-tag>
            </div>
            <div class="small muted">
              {{ user.grade || '年级未设置' }}{{ user.edition ? ' · ' + user.edition : '' }}
            </div>
            <div class="small muted ellipsis">
              open_id: {{ user.feishu_open_id || user.open_id || '—' }}
            </div>
          </div>
          <van-icon name="edit" class="muted" />
        </article>
      </template>
    </StateView>

    <van-popup v-model:show="showEditor" position="bottom" round teleport="body">
      <div class="editor-sheet">
        <div class="editor-head">
          <div>
            <div class="editor-title">编辑用户</div>
            <div class="small muted">{{ editing?.name || '—' }}</div>
          </div>
          <van-icon name="cross" size="20" @click="showEditor = false" />
        </div>

        <van-field v-model="draft.grade" label="年级" placeholder="如：高一" maxlength="20" />
        <van-field v-model="draft.edition" label="教材版本" placeholder="如：人教版" maxlength="20" />

        <div class="editor-block">
          <div class="editor-label">角色</div>
          <van-radio-group v-model="draft.role" direction="horizontal" class="role-radios">
            <van-radio name="student">学生</van-radio>
            <van-radio name="parent">家长</van-radio>
            <van-radio name="admin">管理员</van-radio>
          </van-radio-group>
        </div>

        <div class="editor-block row-between">
          <div>
            <div class="editor-label">账号状态</div>
            <div class="small muted">停用后无法登录</div>
          </div>
          <van-switch v-model="activeStatus" size="22" />
        </div>

        <p v-if="saveError" class="small error-text">{{ saveError }}</p>
        <van-button
          block
          round
          type="primary"
          :loading="saving"
          class="save-btn"
          @click="save"
        >
          保存
        </van-button>
        <p class="small muted editor-tip">
          年级/版本决定该学生可检索的教材范围，请谨慎修改。
        </p>
      </div>
    </van-popup>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import StateView from '@/components/StateView.vue'
import { adminApi } from '@/api'
import { errorText } from '@/api/client'
import { useOnline } from '@/composables/useOnline'
import { roleLabel } from '@/stores/auth'
import type { User } from '@/api/types'
import { asArray } from '@/utils/shape'

const router = useRouter()
const online = useOnline()

const q = ref('')
const roleFilter = ref('all')
const users = ref<User[]>([])
const loading = ref(true)
const error = ref('')
const notice = ref('')
const showEditor = ref(false)
const editing = ref<User | null>(null)
const draft = ref({ grade: '', edition: '', role: 'student' })
const activeStatus = ref(true)
const saving = ref(false)
const saveError = ref('')

const state = computed(() => {
  if (loading.value) return 'loading'
  if (error.value) return online.value ? 'error' : 'offline'
  if (users.value.length === 0) return 'empty'
  return 'ready'
})

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const data = await adminApi.users({
      role: roleFilter.value === 'all' ? undefined : roleFilter.value,
      q: q.value.trim() || undefined,
      limit: 100
    })
    users.value = asArray<User>(data, ['items', 'users', 'data'])
  } catch (err) {
    error.value = errorText(err)
  } finally {
    loading.value = false
  }
}

function openEditor(user: User): void {
  editing.value = user
  draft.value = {
    grade: user.grade || '',
    edition: user.edition || '',
    role: (user.role as string) || 'student'
  }
  activeStatus.value = (user.status || 'active') === 'active'
  saveError.value = ''
  showEditor.value = true
}

async function save(): Promise<void> {
  if (!editing.value || saving.value) return
  saving.value = true
  saveError.value = ''
  try {
    const updated = await adminApi.updateUser(editing.value.id, {
      grade: draft.value.grade.trim() || null,
      edition: draft.value.edition.trim() || null,
      role: draft.value.role,
      status: activeStatus.value ? 'active' : 'disabled'
    })
    const index = users.value.findIndex((u) => String(u.id) === String(editing.value?.id))
    if (index >= 0) {
      users.value[index] = {
        ...users.value[index],
        ...(updated || {}),
        grade: draft.value.grade.trim(),
        edition: draft.value.edition.trim(),
        role: draft.value.role as any,
        status: activeStatus.value ? 'active' : 'disabled'
      }
    }
    notice.value = '已保存用户信息'
    showEditor.value = false
  } catch (err) {
    saveError.value = errorText(err)
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.admin-users {
  padding-top: 8px;
}
.users-head {
  margin: 6px 0 14px;
}
.role-tabs {
  margin: 4px -4px 12px;
}
.role-tabs :deep(.van-tabs__wrap) {
  background: transparent;
}
.user-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 13px 15px;
  cursor: pointer;
}
.user-avatar {
  width: 42px;
  height: 42px;
  border-radius: 50%;
  background: var(--xz-primary-weak);
  color: var(--xz-primary);
  font-size: 17px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
}
.user-name {
  font-size: 15px;
  font-weight: 600;
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.inline-warn {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 12px;
  margin-bottom: 12px;
  border-radius: 10px;
  background: #eef5ff;
  color: var(--xz-primary);
  font-size: 12px;
}
html.van-theme-dark .inline-warn {
  background: #1c2c4d;
  color: #9dbaff;
}
.editor-sheet {
  padding: 18px 16px calc(20px + env(safe-area-inset-bottom));
}
.editor-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 10px;
}
.editor-title {
  font-size: 17px;
  font-weight: 600;
}
.editor-block {
  padding: 12px 16px;
  border-bottom: 1px solid var(--xz-border);
}
.editor-label {
  font-size: 14px;
  color: var(--xz-text);
  margin-bottom: 8px;
}
.role-radios {
  padding: 2px 0;
}
.save-btn {
  margin-top: 16px;
}
.editor-tip {
  margin: 12px 2px 0;
  line-height: 1.6;
}
.error-text {
  color: var(--xz-danger);
  margin: 10px 2px 0;
}
</style>

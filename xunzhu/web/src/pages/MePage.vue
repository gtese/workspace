<template>
  <div class="page me-page">
    <header class="me-head">
      <h1 class="page-title">我的</h1>
      <p class="page-sub">账号与家庭绑定</p>
    </header>

    <StateView
      :state="state"
      :description="state === 'error' || state === 'offline' ? loadError : ''"
      action-text="重新加载"
      :skeleton-rows="6"
      @retry="load"
    >
      <template #loading>
        <div class="card"><van-skeleton avatar title :row="2" animate /></div>
        <div class="card"><van-skeleton :row="4" animate /></div>
      </template>

      <template v-if="state === 'ready'">
        <div v-if="loadError" class="inline-warn">
          <van-icon name="warning-o" /> {{ loadError }}
          <button type="button" class="text-btn" @click="load">重试</button>
        </div>

        <section class="card profile-card">
          <div class="profile-avatar">{{ initial }}</div>
          <div class="grow">
            <div class="profile-name">
              {{ displayName(authState.user) }}
              <van-tag plain type="primary" round>{{ roleLabel(currentRole) }}</van-tag>
            </div>
            <div class="small muted">
              {{ authState.user?.grade ? `${authState.user.grade}${authState.user.edition ? ' · ' + authState.user.edition : ''}` : '未设置年级' }}
            </div>
          </div>
          <van-icon name="edit" class="edit-icon" @click="openNameEditor" />
        </section>

        <van-cell-group inset class="me-cells">
          <van-cell title="姓名" :value="displayName(authState.user)" is-link @click="openNameEditor" />
          <van-cell title="角色" :value="roleLabel(currentRole)" />
          <van-cell
            title="年级"
            :value="authState.user?.grade || '未设置（联系管理员）'"
          />
          <van-cell
            v-if="currentRole === 'student'"
            title="待复习错题"
            :value="`${authState.unreadMistakes} 道`"
            is-link
            @click="router.push('/mistakes')"
          />
        </van-cell-group>

        <!-- 学生：邀请家长 -->
        <template v-if="currentRole === 'student'">
          <div class="section-head"><span class="section-title">家庭绑定</span></div>
          <section class="card invite-card">
            <div class="row">
              <div class="invite-icon"><van-icon name="friends-o" /></div>
              <div class="grow">
                <div class="invite-title">邀请家长查看学习情况</div>
                <div class="small muted">生成一次性绑定码，24 小时内有效</div>
              </div>
            </div>
            <van-button
              block
              round
              type="primary"
              plain
              class="invite-btn"
              :loading="inviteLoading"
              @click="createInvite"
            >
              生成家长绑定码
            </van-button>
            <p v-if="inviteError" class="small error-text">{{ inviteError }}</p>
            <p v-if="unusedInvites > 0" class="small muted invite-count">
              当前有 {{ unusedInvites }} 个未使用邀请码
            </p>
          </section>
        </template>

        <!-- 家长：绑定孩子 -->
        <template v-if="currentRole === 'parent'">
          <div class="section-head"><span class="section-title">我的孩子</span></div>
          <section class="card">
            <template v-if="children.length">
              <div
                v-for="child in children"
                :key="child.id"
                class="list-item"
                role="button"
                @click="openChild(child)"
              >
                <div class="list-item__icon">{{ (child.name || '孩').slice(0, 1) }}</div>
                <div class="list-item__body">
                  <div class="list-item__title">{{ child.name || '孩子' }}</div>
                  <div class="list-item__desc">
                    {{ child.grade || '年级未设置' }}{{ child.edition ? ' · ' + child.edition : '' }}
                  </div>
                </div>
                <van-icon name="arrow" class="muted" />
              </div>
            </template>
            <div v-else class="small muted empty-children">还没有绑定孩子，请在下方输入孩子提供的绑定码。</div>

            <div class="divider"></div>
            <div class="field-label">输入绑定码</div>
            <van-field
              v-model="bindCode"
              placeholder="请输入孩子提供的 6 位绑定码"
              maxlength="32"
              class="bind-field"
            />
            <van-button
              block
              round
              type="primary"
              class="bind-btn"
              :loading="bindLoading"
              :disabled="!bindCode.trim()"
              @click="bindChild"
            >
              绑定孩子
            </van-button>
            <p v-if="bindError" class="small error-text">{{ bindError }}</p>
          </section>
        </template>

        <!-- 管理员入口 -->
        <template v-if="currentRole === 'admin'">
          <div class="section-head"><span class="section-title">管理后台</span></div>
          <section class="card admin-links">
            <div class="list-item" role="button" @click="router.push('/admin')">
              <div class="list-item__icon"><van-icon name="bar-chart-o" /></div>
              <div class="list-item__body"><div class="list-item__title">数据看板</div></div>
              <van-icon name="arrow" class="muted" />
            </div>
            <div class="list-item" role="button" @click="router.push('/admin/textbooks')">
              <div class="list-item__icon"><van-icon name="book-o" /></div>
              <div class="list-item__body"><div class="list-item__title">教材管理</div></div>
              <van-icon name="arrow" class="muted" />
            </div>
            <div class="list-item" role="button" @click="router.push('/admin/users')">
              <div class="list-item__icon"><van-icon name="friends-o" /></div>
              <div class="list-item__body"><div class="list-item__title">用户与年级</div></div>
              <van-icon name="arrow" class="muted" />
            </div>
            <div class="list-item" role="button" @click="router.push('/admin/invites')">
              <div class="list-item__icon"><van-icon name="coupon-o" /></div>
              <div class="list-item__body"><div class="list-item__title">邀请码</div></div>
              <van-icon name="arrow" class="muted" />
            </div>
          </section>
        </template>

        <van-cell-group inset class="me-cells about-cells">
          <van-cell title="版本" value="0.1.0" />
          <van-cell title="隐私说明" is-link @click="showPrivacy = true" />
        </van-cell-group>

        <van-button block round plain type="danger" class="logout-btn" @click="logout">
          退出登录
        </van-button>
      </template>
    </StateView>

    <van-popup v-model:show="showInvite" position="bottom" round>
      <div class="invite-sheet">
        <div class="invite-sheet__title">家长绑定码</div>
        <p class="small muted">把下面的绑定码发给家长，24 小时内有效，且只能使用一次。</p>
        <div class="invite-code">{{ inviteCode || '—' }}</div>
        <van-button
          block
          round
          type="primary"
          :disabled="!inviteCode"
          @click="copyInvite"
        >
          复制绑定码
        </van-button>
        <van-button block round plain class="invite-close" @click="showInvite = false">
          关闭
        </van-button>
      </div>
    </van-popup>

    <van-popup v-model:show="showPrivacy" position="bottom" round>
      <div class="invite-sheet">
        <div class="invite-sheet__title">隐私说明</div>
        <p class="privacy-text">
          作业照片与识别结果仅用于生成讲解与错题复习，家长只能查看已绑定孩子的学习数据；
          教材与讲解内容来自内网知识库。若需删除数据，请联系管理员。
        </p>
        <van-button block round type="primary" @click="showPrivacy = false">知道了</van-button>
      </div>
    </van-popup>

    <van-dialog
      v-model:show="showName"
      title="修改姓名"
      show-cancel-button
      confirm-button-text="保存"
      :before-close="beforeNameClose"
    >
      <van-field
        v-model="nameDraft"
        placeholder="请输入姓名"
        maxlength="20"
        class="name-field"
        :border="false"
      />
      <p v-if="nameError" class="small error-text name-error">{{ nameError }}</p>
    </van-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { showDialog, showToast } from 'vant'
import StateView from '@/components/StateView.vue'
import { authApi, inviteApi, meApi, parentApi } from '@/api'
import { errorText } from '@/api/client'
import { useOnline } from '@/composables/useOnline'
import {
  authState,
  currentRole,
  displayName,
  roleLabel,
  setMe
} from '@/stores/auth'
import { asArray, unwrapEntity } from '@/utils/shape'

const router = useRouter()
const online = useOnline()

const loading = ref(false)
const loadError = ref('')
const nameDraft = ref('')
const showName = ref(false)
const nameError = ref('')
const showInvite = ref(false)
const inviteCode = ref('')
const inviteLoading = ref(false)
const inviteError = ref('')
const unusedInvites = ref(0)
const bindCode = ref('')
const bindLoading = ref(false)
const bindError = ref('')
const showPrivacy = ref(false)

const children = computed(() => authState.children || [])
const initial = computed(() => (displayName(authState.user) || '同').slice(0, 1))

const state = computed(() => {
  if (loading.value && !authState.user) return 'loading'
  if (loadError.value && !authState.user) return online.value ? 'error' : 'offline'
  return 'ready'
})

async function load(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const data = await meApi.get()
    if (Array.isArray(data?.children)) {
      authState.children = data.children
    }
    await loadInvites()
  } catch (err) {
    loadError.value = errorText(err)
  } finally {
    loading.value = false
  }
}

async function loadInvites(): Promise<void> {
  if (currentRole.value !== 'student') return
  try {
    const data = await inviteApi.list()
    const list = asArray(data, ['items', 'invites', 'data'])
    unusedInvites.value = list.filter((item: any) => !item.used && !item.used_at).length
  } catch {
    unusedInvites.value = 0
  }
}

function openNameEditor(): void {
  nameDraft.value = displayName(authState.user)
  nameError.value = ''
  showName.value = true
}

async function beforeNameClose(action: string): Promise<boolean> {
  if (action !== 'confirm') return true
  const name = nameDraft.value.trim()
  if (!name) {
    nameError.value = '姓名不能为空'
    return false
  }
  try {
    await meApi.update({ name })
    if (authState.user) {
      setMe({
        user: { ...authState.user, name },
        children: authState.children,
        unread_mistakes: authState.unreadMistakes
      })
    }
    return true
  } catch (err) {
    nameError.value = errorText(err)
    return false
  }
}

async function createInvite(): Promise<void> {
  if (inviteLoading.value) return
  inviteLoading.value = true
  inviteError.value = ''
  try {
    const data = await inviteApi.create()
    const invite: any = unwrapEntity(data, ['invite', 'data', 'result'])
    inviteCode.value = invite?.code || data?.code || ''
    if (!inviteCode.value) throw new Error('后端未返回邀请码')
    showInvite.value = true
    await loadInvites()
  } catch (err) {
    inviteError.value = errorText(err)
  } finally {
    inviteLoading.value = false
  }
}

async function copyInvite(): Promise<void> {
  if (!inviteCode.value) return
  try {
    await navigator.clipboard.writeText(inviteCode.value)
    showToast('已复制')
  } catch {
    // 剪贴板不可用时引导手动选择
    showDialog({
      title: '复制失败',
      message: `请手动记录绑定码：${inviteCode.value}`,
      confirmButtonText: '知道了'
    })
  }
}

async function bindChild(): Promise<void> {
  const code = bindCode.value.trim()
  if (!code || bindLoading.value) return
  bindLoading.value = true
  bindError.value = ''
  try {
    await parentApi.bind(code)
    bindCode.value = ''
    await meApi.get()
    await showDialog({
      title: '绑定成功',
      message: '已绑定孩子，可在「孩子」页查看学习情况。',
      confirmButtonText: '知道了'
    })
  } catch (err) {
    bindError.value = errorText(err)
  } finally {
    bindLoading.value = false
  }
}

function openChild(child: any): void {
  if (!child?.id) return
  router.push(`/parent/child/${child.id}`)
}

async function logout(): Promise<void> {
  try {
    await showDialog({
      title: '退出登录',
      message: '退出后需要重新登录，是否继续？',
      showCancelButton: true,
      confirmButtonText: '退出'
    })
  } catch {
    return
  }
  await authApi.logout()
  router.replace('/login')
}

onMounted(load)
</script>

<style scoped>
.me-page {
  padding-top: 22px;
}
.me-head {
  margin-bottom: 16px;
}
.profile-card {
  display: flex;
  align-items: center;
  gap: 14px;
}
.profile-avatar {
  width: 54px;
  height: 54px;
  border-radius: 18px;
  background: linear-gradient(135deg, #2f6fed, #5b8cff);
  color: #fff;
  font-size: 22px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
}
.profile-name {
  font-size: 18px;
  font-weight: 600;
  display: flex;
  align-items: center;
  gap: 8px;
}
.edit-icon {
  color: var(--xz-text-2);
  font-size: 18px;
  padding: 8px;
}
.me-cells {
  margin-bottom: 4px;
}
.about-cells {
  margin-top: 20px;
}
.invite-card {
  padding: 16px;
}
.invite-icon {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: var(--xz-primary-weak);
  color: var(--xz-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
}
.invite-title {
  font-weight: 600;
  font-size: 15px;
}
.invite-btn {
  margin-top: 14px;
}
.invite-count {
  margin: 8px 2px 0;
}
.invite-sheet {
  padding: 22px 18px calc(22px + env(safe-area-inset-bottom));
}
.invite-sheet__title {
  font-size: 18px;
  font-weight: 700;
  margin-bottom: 6px;
}
.invite-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 30px;
  font-weight: 700;
  letter-spacing: 6px;
  text-align: center;
  padding: 18px 10px;
  margin: 16px 0;
  background: var(--xz-fill);
  border-radius: 12px;
  color: var(--xz-primary);
}
.invite-close {
  margin-top: 10px;
}
.privacy-text {
  font-size: 14px;
  line-height: 1.8;
  color: var(--xz-text-2);
  margin: 10px 0 20px;
}
.logout-btn {
  margin-top: 24px;
}
.admin-links {
  padding: 2px 16px;
}
.empty-children {
  padding: 10px 0;
}
.field-label {
  font-size: 12px;
  color: var(--xz-text-2);
  margin-bottom: 6px;
}
.bind-field {
  padding: 8px 12px;
  background: var(--xz-fill);
  border-radius: 8px;
}
.bind-btn {
  margin-top: 12px;
}
.error-text {
  color: var(--xz-danger);
  margin: 8px 2px 0;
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
.name-field {
  padding: 10px 16px;
}
.name-error {
  padding: 0 16px 8px;
}
</style>

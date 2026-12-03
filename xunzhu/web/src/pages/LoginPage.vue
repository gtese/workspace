<template>
  <div class="login-page">
    <div class="login-hero">
      <div class="brand-mark">
        <van-icon name="notes-o" size="30" />
      </div>
      <h1 class="login-title">教材问答 · 作业辅导</h1>
      <p class="login-sub">拍下作业，按教材分步讲解；错题自动沉淀。</p>
    </div>

    <div class="login-card">
      <div v-if="autoTrying" class="auto-tip">
        <van-loading size="18" />
        <span>正在通过飞书免登…</span>
      </div>

      <template v-else>
        <van-button
          type="primary"
          block
          round
          icon="link-o"
          :loading="feishuLoading"
          :disabled="!feishuConfigured"
          @click="loginWithFeishu(false)"
        >
          飞书免登
        </van-button>
        <p v-if="!feishuConfigured" class="login-hint">
          飞书免登暂不可用，请使用下方账号登录；或稍后从飞书工作台重新进入。
        </p>
        <p v-else class="login-hint">在飞书内打开时自动免登；失败可重试，或使用下方账号登录。</p>

        <div class="login-divider"><span>账号登录</span></div>

        <van-cell-group inset class="login-form">
          <van-field
            v-model="username"
            label="用户名"
            placeholder="用户名"
            clearable
            autocomplete="username"
          />
          <van-field
            v-model="password"
            type="password"
            label="密码"
            placeholder="密码"
            autocomplete="current-password"
            @keyup.enter="passwordLogin"
          />
        </van-cell-group>

        <van-button
          type="primary"
          plain
          block
          round
          class="login-dev-btn"
          :loading="pwdLoading"
          @click="passwordLogin"
        >
          登录
        </van-button>

        <template v-if="isDev">
          <div class="login-divider"><span>开发环境登录</span></div>

          <van-cell-group inset class="login-form">
            <van-field
              v-model="openId"
              label="open_id"
              placeholder="飞书 open_id，例如 ou_xxx"
              clearable
              autocomplete="off"
            />
            <van-field v-model="name" label="姓名" placeholder="选填" clearable />
            <van-field
              :model-value="roleLabel"
              label="角色"
              readonly
              is-link
              placeholder="选择角色"
              @click="showRole = true"
            />
          </van-cell-group>

          <van-button
            type="primary"
            plain
            block
            round
            class="login-dev-btn"
            :loading="devLoading"
            @click="devLogin"
          >
            进入（开发登录）
          </van-button>

          <p class="login-hint login-hint--muted">
            开发登录仅在后端 DEV_AUTH=1 时可用；生产环境请使用飞书免登或管理员账号。
          </p>
        </template>
      </template>

      <div v-if="notice" class="login-notice">
        <van-icon name="info-o" /> {{ notice }}
      </div>
      <div v-if="error" class="login-error">
        <van-icon name="warning-o" />
        <span>{{ error }}</span>
      </div>
    </div>

    <van-action-sheet
      v-model:show="showRole"
      :actions="roleActions"
      cancel-text="取消"
      close-on-click-action
      @select="onSelectRole"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { authApi, meApi, publicApi } from '@/api'
import { errorText } from '@/api/client'
import { currentRole, isAuthed, isFeishuWebView, roleHome } from '@/stores/auth'
import {
  canAttemptFeishuLogin,
  getFeishuCodeWithSdk,
  setFeishuAppId,
  shouldAutoTryFeishu,
  startFeishuOAuth
} from '@/utils/feishu'

const route = useRoute()
const router = useRouter()

const isDev = import.meta.env.DEV
const username = ref('')
const password = ref('')
const pwdLoading = ref(false)
const openId = ref('')
const name = ref('')
const role = ref<'student' | 'parent' | 'admin'>('student')
const showRole = ref(false)
const devLoading = ref(false)
const feishuLoading = ref(false)
const autoTrying = ref(false)
const error = ref('')
const notice = ref('')

const runtimeAppId = ref('')
const feishuConfigured = computed(() => !!runtimeAppId.value || canAttemptFeishuLogin())

const roleActions = [
  { name: '学生', value: 'student', subname: '拍作业、问教材、复习错题' },
  { name: '家长', value: 'parent', subname: '只读查看孩子学习情况' },
  { name: '管理员', value: 'admin', subname: '教材与用户管理' }
]

const roleLabel = computed(
  () => roleActions.find((item) => item.value === role.value)?.name || '学生'
)

function redirectAfterLogin(): void {
  const raw = route.query.redirect
  const target = typeof raw === 'string' && raw.startsWith('/') && !raw.startsWith('/login') ? raw : ''
  router.replace(target || roleHome(currentRole.value))
}

async function loginWithFeishu(auto: boolean): Promise<void> {
  if (feishuLoading.value) return
  if (!feishuConfigured.value) {
    error.value = '未配置飞书应用 appId，请使用开发登录'
    return
  }
  feishuLoading.value = true
  if (auto) autoTrying.value = true
  error.value = ''
  notice.value = ''
  try {
    const { code, state: sdkState } = await getFeishuCodeWithSdk()
    // JS-SDK 只回 code 不回 state：先向后端领取一次性 state，再完成兑换
    const state = sdkState || (await authApi.feishuState()).state
    await authApi.feishuCallback(code, state)
    await meApi.get()
    redirectAfterLogin()
  } catch (err: any) {
    // SDK 加载失败/超时：自动改用 OAuth 跳转（每个会话只尝试一次，避免循环）
    const OAUTH_KEY = 'xz.feishu.oauthTried'
    let tried = ''
    try {
      tried = sessionStorage.getItem(OAUTH_KEY) || ''
    } catch {
      tried = ''
    }
    if (!tried) {
      try {
        sessionStorage.setItem(OAUTH_KEY, '1')
      } catch {
        // ignore
      }
      notice.value = '飞书 SDK 不可用，正在跳转飞书授权登录…'
      startFeishuOAuth(route.fullPath || '/')
      return
    }
    error.value = err?.message || errorText(err)
    notice.value = '飞书免登未完成，请使用下方账号登录。'
  } finally {
    feishuLoading.value = false
    autoTrying.value = false
  }
}

async function passwordLogin(): Promise<void> {
  const user = username.value.trim()
  if (!user || !password.value) {
    error.value = '请输入用户名和密码'
    return
  }
  pwdLoading.value = true
  error.value = ''
  notice.value = ''
  try {
    await authApi.passwordLogin({ username: user, password: password.value })
    await meApi.get()
    redirectAfterLogin()
  } catch (err) {
    error.value = errorText(err)
  } finally {
    pwdLoading.value = false
  }
}

async function devLogin(): Promise<void> {
  const id = openId.value.trim()
  if (!id) {
    error.value = '请输入 open_id（开发登录）'
    return
  }
  devLoading.value = true
  error.value = ''
  notice.value = ''
  try {
    await authApi.devLogin({
      open_id: id,
      name: name.value.trim() || id,
      role: role.value
    })
    await meApi.get()
    redirectAfterLogin()
  } catch (err) {
    error.value = errorText(err)
  } finally {
    devLoading.value = false
  }
}

function onSelectRole(action: any): void {
  role.value = action.value
  showRole.value = false
}

/**
 * 飞书浏览器授权回跳：后端 302 到 /#/login?code=XXX&state=YYY
 * hash 路由下参数在 route.query 里（不是 window.location.search），这里只消费一次。
 */
async function loginWithHashCode(code: string, state?: string): Promise<void> {
  autoTrying.value = true
  feishuLoading.value = true
  error.value = ''
  notice.value = ''
  try {
    await authApi.feishuCallback(code, state)
    await meApi.get()
    redirectAfterLogin()
  } catch (err) {
    error.value = errorText(err)
    notice.value = '飞书授权回跳登录失败，请使用下方账号登录，或重新从飞书工作台进入。'
    autoTrying.value = false
    feishuLoading.value = false
    // code 一次性，清掉 hash query，避免刷新时重复消费失败
    router.replace({ path: '/login' })
  }
}

onMounted(async () => {
  // 运行时读取公开配置：appId 由后端 .env 下发，不需要重新构建前端
  try {
    const cfg = await publicApi.config()
    runtimeAppId.value = (cfg?.feishu_app_id || '').trim()
    setFeishuAppId(runtimeAppId.value)
  } catch {
    // 配置接口不可用时退回手动登录
  }
  const code = typeof route.query.code === 'string' ? route.query.code : ''
  const state = typeof route.query.state === 'string' ? route.query.state : ''
  if (code) {
    await loginWithHashCode(code, state)
    return
  }
  if (isAuthed.value) {
    router.replace(roleHome(currentRole.value))
    return
  }
  if (isFeishuWebView() && !feishuConfigured.value) {
    notice.value = '当前在飞书内打开，但未获取到 appId；请使用账号登录。'
  }
  // 仅在飞书容器内自动免登；普通浏览器/PC 直接停在账号登录页，避免被弹去飞书授权
  if (isFeishuWebView() && shouldAutoTryFeishu()) {
    loginWithFeishu(true)
  }
})
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  padding: 0 20px calc(32px + env(safe-area-inset-bottom));
  background: var(--xz-bg);
}
.login-hero {
  padding: 12vh 4px 26px;
  text-align: left;
}
.brand-mark {
  width: 56px;
  height: 56px;
  border-radius: 16px;
  background: linear-gradient(135deg, #2f6fed, #5b8cff);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 8px 20px rgba(47, 111, 237, 0.3);
  margin-bottom: 18px;
}
.login-title {
  margin: 0;
  font-size: 26px;
  line-height: 1.3;
  font-weight: 700;
  color: var(--xz-text);
}
.login-sub {
  margin: 8px 0 0;
  font-size: 14px;
  color: var(--xz-text-2);
  line-height: 1.6;
}
.login-card {
  background: var(--xz-card);
  border-radius: 16px;
  padding: 20px 16px;
  box-shadow: 0 10px 30px rgba(24, 39, 75, 0.07);
}
html.van-theme-dark .login-card {
  border: 1px solid var(--xz-border);
  box-shadow: none;
}
.login-hint {
  margin: 10px 4px 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--xz-text-2);
}
.login-hint--muted {
  margin-top: 12px;
}
.login-divider {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 22px 0 14px;
  color: var(--xz-text-2);
  font-size: 12px;
}
.login-divider::before,
.login-divider::after {
  content: '';
  flex: 1;
  height: 1px;
  background: var(--xz-border);
}
.login-form {
  margin-bottom: 14px;
}
.login-dev-btn {
  margin-top: 2px;
}
.login-error {
  margin-top: 14px;
  padding: 10px 12px;
  border-radius: 10px;
  background: #fff1f1;
  color: #c0392b;
  font-size: 13px;
  line-height: 1.6;
  display: flex;
  gap: 6px;
  align-items: flex-start;
}
html.van-theme-dark .login-error {
  background: #3b1e20;
  color: #ff9a9d;
}
.login-notice {
  margin-top: 14px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--xz-text-2);
}
.auto-tip {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 18px 4px;
  color: var(--xz-text-2);
  font-size: 14px;
}
</style>

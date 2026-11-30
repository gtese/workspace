<template>
  <van-config-provider :theme="theme" class="app-provider">
    <div class="app-shell" :class="{ 'has-tabbar': hasTabbar }">
      <router-view v-slot="{ Component }">
        <component :is="Component" />
      </router-view>
    </div>
    <AppTabbar />
    <OfflineBar />
  </van-config-provider>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import AppTabbar from '@/components/AppTabbar.vue'
import OfflineBar from '@/components/OfflineBar.vue'

const route = useRoute()
const dark = ref(false)
let media: MediaQueryList | null = null

const theme = computed(() => (dark.value ? 'dark' : 'light'))
const hasTabbar = computed(() => !!route.meta.tabbar)

function applyTheme(value: boolean): void {
  try {
    document.documentElement.classList.toggle('van-theme-dark', value)
    document.body.classList.toggle('xz-dark', value)
  } catch {
    // ignore
  }
}

function onChange(event: MediaQueryListEvent): void {
  dark.value = event.matches
}

watch(dark, applyTheme, { immediate: true })

onMounted(() => {
  if (typeof window.matchMedia !== 'function') return
  media = window.matchMedia('(prefers-color-scheme: dark)')
  dark.value = media.matches
  if (media.addEventListener) media.addEventListener('change', onChange)
  else media.addListener?.(onChange)
})

onUnmounted(() => {
  if (!media) return
  if (media.removeEventListener) media.removeEventListener('change', onChange)
  else media.removeListener?.(onChange)
})
</script>

<style scoped>
.app-provider {
  display: block;
  min-height: 100vh;
  background: var(--xz-bg);
}
.app-shell {
  min-height: 100vh;
}
.app-shell.has-tabbar {
  padding-bottom: calc(58px + env(safe-area-inset-bottom));
}
</style>

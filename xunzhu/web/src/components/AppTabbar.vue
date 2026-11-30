<template>
  <van-tabbar
    v-if="visible"
    route
    fixed
    safe-area-inset-bottom
    placeholder
    active-color="#2f6fed"
    inactive-color="#8a93a6"
    class="app-tabbar"
  >
    <van-tabbar-item
      v-for="item in items"
      :key="item.path"
      :to="item.path"
      :icon="item.icon"
      :badge="item.badge || undefined"
      replace
    >
      {{ item.label }}
    </van-tabbar-item>
  </van-tabbar>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { authState, currentRole } from '@/stores/auth'

const route = useRoute()

const visible = computed(() => !!route.meta.tabbar)

const items = computed(() => {
  if (currentRole.value === 'parent') {
    return [
      { path: '/parent', icon: 'friends-o', label: '孩子', badge: 0 },
      { path: '/me', icon: 'user-o', label: '我的', badge: 0 }
    ]
  }
  if (currentRole.value === 'admin') {
    return [
      { path: '/admin', icon: 'bar-chart-o', label: '看板', badge: 0 },
      { path: '/me', icon: 'user-o', label: '我的', badge: 0 }
    ]
  }
  return [
    { path: '/', icon: 'home-o', label: '首页', badge: 0 },
    { path: '/qa', icon: 'chat-o', label: '问答', badge: 0 },
    {
      path: '/mistakes',
      icon: 'notes-o',
      label: '错题',
      badge: authState.unreadMistakes > 0 ? authState.unreadMistakes : 0
    },
    { path: '/me', icon: 'user-o', label: '我的', badge: 0 }
  ]
})
</script>

<style scoped>
.app-tabbar {
  border-top: 1px solid var(--xz-border);
}
</style>

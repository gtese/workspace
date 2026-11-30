<template>
  <transition name="offline-slide">
    <van-notice-bar
      v-if="!online"
      left-icon="warning-o"
      text="网络已断开，新内容暂时无法加载"
      background="#fff4e6"
      color="#ad6200"
      class="offline-bar"
    />
  </transition>
</template>

<script setup lang="ts">
import { useOnline } from '@/composables/useOnline'

const online = useOnline()
</script>

<style scoped>
.offline-bar {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 3000;
  font-size: 13px;
}
.offline-slide-enter-active,
.offline-slide-leave-active {
  transition: transform 0.2s ease;
}
.offline-slide-enter-from,
.offline-slide-leave-to {
  transform: translateY(-100%);
}
</style>

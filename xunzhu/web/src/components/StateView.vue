<template>
  <div class="state-view">
    <template v-if="state === 'loading'">
      <slot name="skeleton">
        <div class="state-skeleton">
          <van-skeleton title :row="skeletonRows" animate />
        </div>
      </slot>
    </template>

    <template v-else-if="state === 'error'">
      <slot name="error">
        <van-empty image="error" :description="description || '加载失败，请稍后重试'">
          <van-button v-if="showAction" type="primary" size="small" round @click="$emit('retry')">
            {{ actionText }}
          </van-button>
        </van-empty>
      </slot>
    </template>

    <template v-else-if="state === 'offline'">
      <slot name="offline">
        <van-empty image="network" :description="description || '网络已断开，请检查网络后重试'">
          <van-button v-if="showAction" type="primary" size="small" round @click="$emit('retry')">
            {{ actionText }}
          </van-button>
        </van-empty>
      </slot>
    </template>

    <template v-else-if="state === 'empty'">
      <slot name="empty">
        <van-empty :description="description || '暂无内容'">
          <van-button
            v-if="showAction && actionText"
            plain
            type="primary"
            size="small"
            round
            @click="$emit('action')"
          >
            {{ actionText }}
          </van-button>
        </van-empty>
      </slot>
    </template>

    <slot v-else />
  </div>
</template>

<script setup lang="ts">
withDefaults(
  defineProps<{
    state: 'loading' | 'ready' | 'empty' | 'error' | 'offline'
    description?: string
    actionText?: string
    skeletonRows?: number
    showAction?: boolean
  }>(),
  {
    description: '',
    actionText: '重试',
    skeletonRows: 4,
    showAction: true
  }
)

defineEmits<{
  (e: 'retry'): void
  (e: 'action'): void
}>()
</script>

<style scoped>
.state-skeleton {
  padding: 18px 16px;
  background: var(--xz-card);
  border-radius: 12px;
}
</style>

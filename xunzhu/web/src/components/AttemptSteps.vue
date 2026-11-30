<template>
  <section class="attempt-card">
    <header class="attempt-head">
      <div class="attempt-head__title">
        第 {{ attempt.q_no ?? index + 1 }} 题
        <van-tag v-if="attempt.is_correct === true" type="success" round class="attempt-tag">正确</van-tag>
        <van-tag v-else-if="attempt.is_correct === false" type="danger" round class="attempt-tag">错题</van-tag>
      </div>
      <van-button
        v-if="!readonly"
        size="mini"
        plain
        :type="speakingId === attempt.id ? 'primary' : 'default'"
        :loading="ttsLoading"
        icon="volume-o"
        round
        @click="speak"
      >
        朗读
      </van-button>
    </header>

    <div v-if="attempt.stem && !hideStem" class="attempt-stem">
      <div class="attempt-label">题目</div>
      <MarkdownView :content="attempt.stem" :citations="citationList" />
    </div>

    <div v-if="attempt.student_ans" class="attempt-answer">
      <span class="attempt-label">你的答案</span>
      <span>{{ attempt.student_ans }}</span>
    </div>
    <div v-if="attempt.correct_ans" class="attempt-answer attempt-answer--correct">
      <span class="attempt-label">正确答案</span>
      <span>{{ attempt.correct_ans }}</span>
    </div>

    <div v-if="kpHints.length" class="attempt-kps">
      <van-tag v-for="kp in kpHints" :key="kp" plain type="primary" class="kp-tag">{{ kp }}</van-tag>
    </div>

    <van-collapse v-if="steps.length" v-model="activeSteps" class="steps-collapse">
      <van-collapse-item
        v-for="(step, idx) in steps"
        :key="idx"
        :name="String(idx)"
        :title="step.title"
        class="step-item"
      >
        <MarkdownView v-if="step.content_md" :content="step.content_md" :citations="step.citations" />
        <div v-else class="step-empty">此步骤暂无文字说明</div>
      </van-collapse-item>
    </van-collapse>
    <div v-else class="step-empty">暂无分步讲解内容</div>

    <div v-if="attempt.final_answer" class="final-answer">
      <div class="final-answer__label">最终答案</div>
      <MarkdownView :content="String(attempt.final_answer)" :citations="citationList" />
    </div>

    <p class="attempt-tip">
      <van-icon name="info-o" /> 讲解由 AI 生成，仅作学习参考；请以教材和老师讲解为准。
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { showDialog } from 'vant'
import MarkdownView from '@/components/MarkdownView.vue'
import { attemptApi } from '@/api'
import { errorText } from '@/api/client'
import type { Attempt, Citation, Step } from '@/api/types'
import { asArray } from '@/utils/shape'

const props = withDefaults(
  defineProps<{
    attempt: Attempt
    index?: number
    hideStem?: boolean
    readonly?: boolean
  }>(),
  { index: 0, hideStem: false, readonly: false }
)

const emit = defineEmits<{
  (e: 'speak', attempt: Attempt): void
}>()

interface RenderStep {
  title: string
  content_md: string
  citations: Citation[]
}

const activeSteps = ref<string[]>(['0'])
const ttsLoading = ref(false)
const speakingId = ref<number | string | null>(null)
let audio: HTMLAudioElement | null = null

const rawSteps = computed<Step[]>(() => {
  const value: any =
    (props.attempt as any).steps ??
    (props.attempt as any).steps_json ??
    (props.attempt as any).analysis_steps
  if (typeof value === 'string') {
    try {
      const parsed = JSON.parse(value)
      return Array.isArray(parsed) ? parsed : []
    } catch {
      return []
    }
  }
  return Array.isArray(value) ? value : []
})

const citationList = computed<Citation[]>(() => asArray<Citation>(props.attempt.citations, []))

const kpHints = computed<string[]>(() => {
  const tags = (props.attempt as any).kp_tags || (props.attempt as any).kps
  if (Array.isArray(tags)) {
    return tags.map((t: any) => (typeof t === 'string' ? t : t?.name || '')).filter(Boolean)
  }
  return []
})

function citationsForStep(step: Step): Citation[] {
  const extra = Array.isArray(step.citation)
    ? step.citation
    : step.citation && typeof step.citation === 'object'
      ? [step.citation]
      : []
  return [...citationList.value, ...(extra as Citation[])]
}

const steps = computed<RenderStep[]>(() => {
  if (rawSteps.value.length > 0) {
    return rawSteps.value.map((step, idx) => ({
      title: step.title || `步骤 ${step.no ?? idx + 1}`,
      content_md: String(step.content_md ?? step.content ?? step.md ?? ''),
      citations: citationsForStep(step)
    }))
  }
  const analysis = (props.attempt as any).analysis_md
  if (analysis) {
    return [{ title: '讲解', content_md: String(analysis), citations: citationList.value }]
  }
  return []
})

watch(
  () => steps.value.length,
  (len) => {
    activeSteps.value = len > 0 ? ['0'] : []
  }
)

async function speak(): Promise<void> {
  if (ttsLoading.value) return
  ttsLoading.value = true
  emit('speak', props.attempt)
  try {
    const res = await attemptApi.tts(props.attempt.id)
    if (audio) {
      audio.pause()
      audio = null
    }
    if (res?.audio_url) {
      audio = new Audio(res.audio_url)
      speakingId.value = props.attempt.id
      audio.onended = () => {
        speakingId.value = null
      }
      try {
        await audio.play()
      } catch {
        showDialog({
          title: '无法自动播放',
          message: '浏览器拦截了音频播放，请点击页面后重试；或先阅读文字解析。',
          confirmButtonText: '知道了'
        })
        speakingId.value = null
      }
    } else {
      showDialog({
        title: '朗读文本',
        message: res?.text || '当前为模拟模式，暂未生成语音；请阅读上方文字解析。',
        confirmButtonText: '知道了'
      })
    }
  } catch (err) {
    showDialog({
      title: '朗读失败',
      message: errorText(err),
      confirmButtonText: '知道了'
    })
  } finally {
    ttsLoading.value = false
  }
}
</script>

<style scoped>
.attempt-card {
  background: var(--xz-card);
  border-radius: 12px;
  padding: 16px;
  margin-bottom: 14px;
}
.attempt-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}
.attempt-head__title {
  font-size: 16px;
  font-weight: 600;
  color: var(--xz-text);
  display: flex;
  align-items: center;
  gap: 8px;
}
.attempt-tag {
  font-weight: 400;
}
.attempt-stem {
  margin-bottom: 10px;
  padding: 12px;
  background: var(--xz-fill);
  border-radius: 10px;
}
.attempt-label {
  font-size: 12px;
  color: var(--xz-text-2);
  margin-right: 6px;
}
.attempt-answer {
  font-size: 14px;
  color: var(--xz-text);
  margin-bottom: 6px;
}
.attempt-answer--correct {
  color: #1a9c63;
}
.attempt-kps {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 8px 0;
}
.kp-tag {
  font-size: 11px;
}
.steps-collapse {
  margin-top: 10px;
}
.step-empty {
  font-size: 14px;
  color: var(--xz-text-2);
  padding: 10px 0;
}
.final-answer {
  margin-top: 10px;
  padding: 12px;
  border: 1px solid var(--xz-border);
  border-radius: 10px;
}
.final-answer__label {
  font-size: 13px;
  font-weight: 600;
  color: var(--xz-primary);
  margin-bottom: 6px;
}
.attempt-tip {
  margin: 12px 0 0;
  font-size: 12px;
  color: var(--xz-text-2);
  line-height: 1.6;
}
:deep(.van-collapse-item__title) {
  font-size: 15px;
  font-weight: 500;
}
</style>

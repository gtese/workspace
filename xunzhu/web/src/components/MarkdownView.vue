<template>
  <div class="markdown-wrap">
    <div ref="root" class="markdown-body" @click="onMarkdownClick" v-html="html"></div>

    <van-popup
      v-model:show="showCitation"
      position="bottom"
      round
      :style="{ maxHeight: '72%' }"
      teleport="body"
    >
      <div class="citation-sheet">
        <div class="citation-sheet__head">
          <div>
            <div class="citation-sheet__title">引用来源</div>
            <div class="citation-sheet__sub">{{ sourceText }}</div>
          </div>
          <van-icon name="cross" size="20" class="citation-sheet__close" @click="showCitation = false" />
        </div>

        <div v-if="selected.citation?.quote" class="citation-quote">
          {{ selected.citation.quote }}
        </div>

        <van-cell-group inset class="citation-cells">
          <van-cell title="角标" :value="selected.raw" />
          <van-cell title="页码" :value="selected.page ? `第 ${selected.page} 页` : '—'" />
          <van-cell title="章节" :value="selected.section || '—'" />
          <van-cell
            title="教材"
            :value="
              selected.citation?.textbook_title ||
              (selected.citation?.textbook_id ? `教材 #${selected.citation.textbook_id}` : '—')
            "
          />
        </van-cell-group>

        <p class="citation-sheet__tip">
          引用来自本次检索命中的教材片段，仅用于溯源；若引用与正文不一致，以教材原文为准。
        </p>
      </div>
    </van-popup>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import {
  CITATION_CHIP_CLASS,
  renderMarkdownHtml,
  renderMathIn,
  replaceCitationTextNodes
} from '@/utils/markdown'
import { citationSourceText, findCitation, type CitationLike } from '@/utils/citations'

const props = withDefaults(
  defineProps<{
    content?: string
    citations?: CitationLike[]
    /** 关闭 KaTeX 渲染（例如纯文本题干） */
    plain?: boolean
  }>(),
  { content: '', citations: () => [], plain: false }
)

const emit = defineEmits<{
  (e: 'citation-click', payload: any): void
}>()

const root = ref<HTMLElement | null>(null)
const showCitation = ref(false)
const selected = ref<{
  raw: string
  page?: number
  section?: string
  citation?: CitationLike
}>({ raw: '' })

const html = computed(() => renderMarkdownHtml(props.content || ''))

const sourceText = computed(() => citationSourceText(selected.value.citation))

function decorate(): void {
  const el = root.value
  if (!el) return
  replaceCitationTextNodes(el)
  if (!props.plain) renderMathIn(el)
}

function onClick(event: MouseEvent): void {
  const target = (event.target as HTMLElement | null)?.closest?.(
    `.${CITATION_CHIP_CLASS}`
  ) as HTMLElement | null
  if (!target) return
  event.preventDefault()
  const page = Number(target.dataset.page)
  const section = target.dataset.section || undefined
  const citation = findCitation(props.citations, page, section)
  selected.value = {
    raw: target.dataset.raw || target.textContent || '',
    page: Number.isFinite(page) ? page : undefined,
    section,
    citation
  }
  showCitation.value = true
  emit('citation-click', selected.value)
}

function refresh(): void {
  nextTick(() => {
    // 等 v-html 更新完再挂角标与公式
    requestAnimationFrame(decorate)
  })
}

onMounted(refresh)

// content 变化（流式回答）时重新渲染与渲染公式
watch(
  () => props.content,
  () => refresh()
)

defineExpose({ decorate })
</script>

<style scoped>
.markdown-wrap {
  width: 100%;
}
.citation-sheet {
  padding: 20px 16px calc(20px + env(safe-area-inset-bottom));
}
.citation-sheet__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}
.citation-sheet__title {
  font-size: 17px;
  font-weight: 600;
  color: var(--xz-text);
}
.citation-sheet__sub {
  margin-top: 4px;
  font-size: 13px;
  color: var(--xz-text-2);
}
.citation-sheet__close {
  color: var(--xz-text-2);
  padding: 4px;
}
.citation-quote {
  margin-bottom: 14px;
  padding: 12px 14px;
  background: var(--xz-fill);
  border-left: 3px solid var(--xz-primary);
  border-radius: 8px;
  font-size: 14px;
  line-height: 1.7;
  color: var(--xz-text);
  white-space: pre-wrap;
}
.citation-sheet__tip {
  margin: 16px 4px 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--xz-text-2);
}
</style>

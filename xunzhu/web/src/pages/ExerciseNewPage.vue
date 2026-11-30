<template>
  <div class="page page--with-actions photo-page">
    <van-nav-bar title="拍作业" left-arrow fixed placeholder @click-left="back" />

    <header class="photo-head">
      <h1 class="page-title">上传作业照片</h1>
      <p class="page-sub">支持 1~9 张，自动压缩长边至 2000px；识别后可逐题核对。</p>
    </header>

    <div v-if="notice" class="inline-warn">
      <van-icon name="info-o" /> {{ notice }}
    </div>
    <div v-if="!online" class="inline-warn">
      <van-icon name="warning-o" /> 网络已断开，照片会保留在本页，恢复后再上传。
    </div>

    <section class="card">
      <div class="add-actions">
        <button type="button" class="add-btn" :disabled="full" @click="pickCamera">
          <van-icon name="photograph" />
          <span>拍照</span>
        </button>
        <button type="button" class="add-btn" :disabled="full" @click="pickAlbum">
          <van-icon name="photo-o" />
          <span>相册</span>
        </button>
      </div>
      <p class="small muted add-hint">
        已选 {{ images.length }}/9 张。压缩仅用于上传，原图会保留到确认页对照。
      </p>

      <div v-if="images.length" class="thumbs">
        <div v-for="(item, index) in images" :key="item.id" class="thumb">
          <img :src="item.previewUrl" :alt="`作业照片 ${index + 1}`" @click="preview(index)" />
          <span v-if="item.status === 'compressing'" class="thumb-mask">
            <van-loading size="16" color="#fff" />
          </span>
          <span v-else-if="item.status === 'failed'" class="thumb-mask thumb-mask--error">
            <van-icon name="warning-o" />
          </span>
          <button
            v-else
            type="button"
            class="thumb-del"
            aria-label="移除照片"
            @click.stop="remove(index)"
          >
            <van-icon name="cross" />
          </button>
          <span class="thumb-no">{{ index + 1 }}</span>
        </div>
      </div>

      <div v-if="compressError" class="inline-error">
        <van-icon name="warning-o" />
        <span class="grow">{{ compressError }}</span>
        <button type="button" class="text-btn" @click="retryCompress">重试</button>
      </div>

      <div v-if="images.length" class="file-list">
        <div v-for="item in images" :key="`f-${item.id}`" class="file-row">
          <span class="file-name ellipsis">{{ item.original.name }}</span>
          <span class="small muted">
            {{
              item.status === 'compressing'
                ? '压缩中…'
                : item.compressed
                  ? `${formatBytes(item.original.size)} → ${formatBytes(item.compressed.size)}`
                  : formatBytes(item.original.size)
            }}
          </span>
          <van-icon
            v-if="item.status === 'ready'"
            name="passed"
            class="file-ok"
          />
          <van-icon v-else-if="item.status === 'failed'" name="warning-o" class="file-bad" />
        </div>
      </div>
    </section>

    <section v-if="uploading || progress > 0" class="card">
      <div class="row-between small">
        <span>{{ uploading ? '正在上传…' : '上次上传进度' }}</span>
        <span class="muted">{{ progress }}%</span>
      </div>
      <van-progress
        :percentage="progress"
        :show-pivot="false"
        stroke-width="6"
        color="#2f6fed"
        track-color="var(--xz-fill)"
        class="upload-progress"
      />
    </section>

    <div v-if="uploadError" class="card error-card">
      <div class="row">
        <van-icon name="warning-o" class="error-icon" />
        <div class="grow">
          <div class="error-title">上传失败</div>
          <div class="small muted">{{ uploadError }}</div>
        </div>
      </div>
      <van-button
        size="small"
        type="primary"
        plain
        round
        class="error-retry"
        :loading="uploading"
        @click="upload"
      >
        重试上传
      </van-button>
    </div>

    <div class="tips card card--flat">
      <div class="tips-title">拍摄建议</div>
      <ul>
        <li>保持纸面平整、光线均匀，避免反光和阴影。</li>
        <li>尽量拍全题目与手写作答，字迹清楚。</li>
        <li>一次可上传多页，识别后可在确认页修改题干。</li>
      </ul>
    </div>

    <div class="fixed-actions">
      <van-button block round plain :disabled="uploading" @click="back">取消</van-button>
      <van-button
        block
        round
        type="primary"
        :loading="uploading"
        :disabled="!canUpload || uploading"
        class="upload-btn"
        @click="upload"
      >
        {{ uploading ? `上传中 ${progress}%` : '上传并识别' }}
      </van-button>
    </div>

    <input
      ref="cameraInput"
      type="file"
      accept="image/*"
      capture="environment"
      class="hidden-input"
      @change="onFilesChange"
    />
    <input
      ref="albumInput"
      type="file"
      accept="image/*"
      multiple
      class="hidden-input"
      @change="onFilesChange"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { showImagePreview } from 'vant'
import { exerciseApi } from '@/api'
import { errorText } from '@/api/client'
import { useOnline } from '@/composables/useOnline'
import { compressImage, formatBytes, previewUrl } from '@/utils/image'
import { putExerciseOriginals } from '@/stores/uploadCache'

type ImageStatus = 'pending' | 'compressing' | 'ready' | 'failed'

interface SelectedImage {
  id: string
  original: File
  compressed?: File
  previewUrl: string
  status: ImageStatus
  error?: string
}

const router = useRouter()
const online = useOnline()

const images = ref<SelectedImage[]>([])
const cameraInput = ref<HTMLInputElement | null>(null)
const albumInput = ref<HTMLInputElement | null>(null)
const uploading = ref(false)
const progress = ref(0)
const uploadError = ref('')
const compressError = ref('')
const notice = ref('')
let queueRunning = false
let leftForUpload = false
let seq = 0

const full = computed(() => images.value.length >= 9)
const canUpload = computed(
  () =>
    images.value.length > 0 &&
    images.value.length <= 9 &&
    images.value.every((item) => item.status === 'ready' || item.status === 'failed') &&
    images.value.every((item) => item.status === 'ready') &&
    !!online.value
)

function pickCamera(): void {
  if (full.value) return
  cameraInput.value?.click()
}

function pickAlbum(): void {
  if (full.value) return
  albumInput.value?.click()
}

async function onFilesChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (files.length === 0) return
  const room = 9 - images.value.length
  if (room <= 0) {
    notice.value = '最多只能上传 9 张照片'
    return
  }
  const accepted = files.slice(0, room)
  if (files.length > room) {
    notice.value = `最多 9 张，已保留前 ${room} 张`
  }
  for (const file of accepted) {
    if (!file.type.startsWith('image/')) continue
    images.value.push({
      id: `img-${++seq}`,
      original: file,
      previewUrl: previewUrl(file),
      status: 'pending'
    })
  }
  await runCompressQueue()
}

async function runCompressQueue(): Promise<void> {
  if (queueRunning) return
  queueRunning = true
  compressError.value = ''
  try {
    for (;;) {
      const next = images.value.find(
        (item) => item.status === 'pending' || item.status === 'compressing'
      )
      if (!next) break
      next.status = 'compressing'
      try {
        next.compressed = await compressImage(next.original)
        next.status = 'ready'
        next.error = ''
      } catch (err: any) {
        next.status = 'failed'
        next.error = err?.message || '压缩失败'
        compressError.value = next.error
      }
    }
  } finally {
    queueRunning = false
  }
}

function retryCompress(): void {
  images.value
    .filter((item) => item.status === 'failed')
    .forEach((item) => {
      item.status = 'pending'
      item.error = ''
    })
  runCompressQueue()
}

function remove(index: number): void {
  if (uploading.value) return
  const [item] = images.value.splice(index, 1)
  if (item) URL.revokeObjectURL(item.previewUrl)
}

function preview(index: number): void {
  const urls = images.value.map((item) => item.previewUrl)
  showImagePreview({ images: urls, startPosition: index, closeable: true })
}

async function upload(): Promise<void> {
  if (uploading.value) return
  if (!online.value) {
    uploadError.value = '网络已断开，请恢复网络后重试'
    return
  }
  if (images.value.length === 0) {
    uploadError.value = '请先拍照或从相册选择照片'
    return
  }
  if (images.value.some((item) => item.status !== 'ready')) {
    uploadError.value = '有图片仍在处理或压缩失败，请重试压缩或移除后再上传'
    return
  }
  const files = images.value.map((item) => item.compressed!).filter(Boolean)
  uploading.value = true
  progress.value = 0
  uploadError.value = ''
  try {
    const res = await exerciseApi.create(files, (p) => {
      progress.value = p.percent
    })
    const id = (res as any)?.id ?? (res as any)?.exercise?.id ?? (res as any)?.data?.id
    if (!id) throw new Error('上传成功但未返回作业 ID，请联系管理员')
    leftForUpload = true
    putExerciseOriginals(
      id,
      images.value.map((item) => item.previewUrl)
    )
    router.replace(`/exercise/${id}/confirm`)
  } catch (err) {
    uploadError.value = errorText(err)
  } finally {
    uploading.value = false
  }
}

function back(): void {
  if (uploading.value) return
  router.back()
}

onUnmounted(() => {
  if (!leftForUpload) {
    images.value.forEach((item) => URL.revokeObjectURL(item.previewUrl))
  }
})
</script>

<style scoped>
.photo-page {
  padding-top: 8px;
}
.photo-head {
  margin: 6px 0 16px;
}
.inline-warn {
  display: flex;
  gap: 6px;
  align-items: center;
  padding: 9px 12px;
  margin-bottom: 12px;
  border-radius: 10px;
  background: #fff4e6;
  color: #ad6200;
  font-size: 13px;
}
html.van-theme-dark .inline-warn {
  background: #3a2c12;
  color: #f0b429;
}
.add-actions {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.add-btn {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 20px 10px;
  border: 1px dashed var(--xz-border);
  border-radius: 12px;
  background: var(--xz-fill);
  color: var(--xz-primary);
  font-size: 14px;
  cursor: pointer;
}
.add-btn .van-icon {
  font-size: 26px;
}
.add-btn:disabled {
  opacity: 0.5;
}
.add-hint {
  margin: 10px 2px 0;
}
.thumbs {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
  margin-top: 14px;
}
.thumb {
  position: relative;
  padding-top: 100%;
  border-radius: 10px;
  overflow: hidden;
  background: var(--xz-fill);
}
.thumb img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.thumb-mask {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(15, 23, 42, 0.45);
  color: #fff;
  font-size: 20px;
}
.thumb-mask--error {
  background: rgba(192, 57, 43, 0.6);
}
.thumb-del {
  position: absolute;
  top: 4px;
  right: 4px;
  width: 22px;
  height: 22px;
  border: none;
  border-radius: 50%;
  background: rgba(15, 23, 42, 0.55);
  color: #fff;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.thumb-no {
  position: absolute;
  left: 4px;
  bottom: 4px;
  min-width: 18px;
  height: 18px;
  padding: 0 4px;
  border-radius: 9px;
  background: rgba(15, 23, 42, 0.55);
  color: #fff;
  font-size: 11px;
  line-height: 18px;
  text-align: center;
}
.inline-error {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 12px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #fff1f1;
  color: #c0392b;
  font-size: 12px;
}
html.van-theme-dark .inline-error {
  background: #3b1e20;
  color: #ff9a9d;
}
.text-btn {
  border: none;
  background: none;
  color: inherit;
  font-size: 12px;
  text-decoration: underline;
}
.file-list {
  margin-top: 14px;
  border-top: 1px solid var(--xz-border);
  padding-top: 8px;
}
.file-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 0;
  font-size: 13px;
}
.file-name {
  flex: 1;
  min-width: 0;
}
.file-ok {
  color: var(--xz-success);
}
.file-bad {
  color: var(--xz-danger);
}
.upload-progress {
  margin-top: 8px;
}
.error-card {
  border: 1px solid #f3c4c4;
}
.error-icon {
  color: var(--xz-danger);
  font-size: 20px;
}
.error-title {
  font-weight: 600;
  color: var(--xz-text);
}
.error-retry {
  margin-top: 10px;
}
.tips {
  padding: 14px 16px;
}
.tips-title {
  font-size: 14px;
  font-weight: 600;
  margin-bottom: 4px;
}
.tips ul {
  margin: 0;
  padding-left: 18px;
  color: var(--xz-text-2);
  font-size: 12px;
  line-height: 1.8;
}
.hidden-input {
  display: none;
}
@media (max-width: 360px) {
  .thumbs {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>

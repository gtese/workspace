import { createApp } from 'vue'
import Vant from 'vant'
import 'vant/lib/index.css'
import 'katex/dist/katex.min.css'
import './styles/global.css'
import App from './App.vue'
import router from './router'

const app = createApp(App)
app.use(router)
app.use(Vant)

// 阻止 WebView 内双击缩放导致的误触（input/textarea 不受影响）
document.addEventListener(
  'dblclick',
  (event) => {
    const tag = (event.target as HTMLElement)?.tagName
    if (tag !== 'INPUT' && tag !== 'TEXTAREA') event.preventDefault()
  },
  { passive: false }
)

app.config.errorHandler = (err) => {
  console.error('[app] unhandled error', err)
}

app.mount('#app')

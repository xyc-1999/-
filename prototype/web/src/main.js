import {createApp} from 'vue'
import {createPinia} from 'pinia'
import 'element-plus/dist/index.css'
import 'katex/dist/katex.min.css'
import './style.css'
import App from './App.vue'
import router from './router'
import {report} from './api/client'
const app=createApp(App)
app.config.errorHandler=report
app.use(createPinia()).use(router).mount('#app')

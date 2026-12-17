<script setup>
import { Sparkles } from 'lucide-vue-next'
defineProps({ progress: String })
</script>

<template>
  <div class="answer-pending" role="status" aria-live="polite">
    <span class="badge"><Sparkles :size="18" aria-hidden="true" /></span>
    {{ progress || '正在思考你的问题' }}
    <span class="dots" aria-hidden="true"><i></i><i></i><i></i></span>
  </div>
</template>

<style scoped>
.answer-pending { display:flex; align-items:center; gap:10px; width:fit-content; max-width:100%; margin:16px 0; padding:6px 16px 6px 6px; border-radius:22px; background:#f7f6ff; color:#504781; font-size:14px }
.badge { display:grid; place-items:center; width:30px; height:30px; border-radius:50%; color:#6749e5; background:#eae6ff }
.dots { display:flex; gap:4px }
.dots i { width:5px; height:5px; border-radius:50%; background:#785fe0 }
@media (prefers-reduced-motion: no-preference) {
  .dots i { animation:pulse 1.35s ease-in-out infinite }
  .dots i:nth-child(2) { animation-delay:.16s }
  .dots i:nth-child(3) { animation-delay:.32s }
}
@keyframes pulse {
  0%, 60%, 100% { opacity:.4; transform:translateY(0) }
  30% { opacity:1; transform:translateY(-3px) }
}
</style>

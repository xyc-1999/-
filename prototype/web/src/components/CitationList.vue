<script setup>
import { computed } from 'vue'
import { BookOpen, ChevronDown } from 'lucide-vue-next'
import { ids } from '../api/contracts'

const props = defineProps({ items: [String, Array] })
// 只摘录完整语句，不推测 OCR 丢失的上下标或分数线。
function sentences(text) {
  return (text || '')
    .replace(/&lt;|&#60;/gi, '<').replace(/&gt;|&#62;/gi, '>')
    .replace(/<\/?(?:br|p|tr|td|div|table)\b[^>]*>/gi, '\n')
    .replace(/<\/?(?:i|b|em|strong|span)\b[^>]*>/gi, '')
    .replace(/&nbsp;|\u00a0/g, ' ')
    .split(/\n|(?<=[。！？!?])|(?<=\.)\s+/)
    .map(line => line.trim())
    .filter(line => line.length >= 5 && line.length <= 220 && /[。！？!?.]$/.test(line)
      && !/[<>\\$^_{}=|]|&\w+;|[+\-*/]\s*\d|【学习任务/.test(line)
      && /[\u3400-\u9fff]{3}|[a-z]{4}/i.test(line))
}

function describe(chapters) {
  return Array.from(chapters, ([chapter, pages]) => {
    const ranges = []
    for (const [start, end] of pages.sort((a,b) => a[0]-b[0])) {
      const last = ranges.at(-1)
      if (last && start <= last[1]+1) last[1] = Math.max(last[1], end)
      else ranges.push([start,end])
    }
    const numbers = ranges.map(([a,b]) => a === b ? a : a + ' 至 ' + b)
    return [chapter && '“' + chapter + '”', numbers.length && '第 ' + numbers.join('、') + ' 页'].filter(Boolean).join(' ')
  }).filter(Boolean).join('、')
}

const sources = computed(() => {
  const books = new Map()
  for (const c of ids(props.items)) {
    const title = c.title?.trim().replace(/^《(.+)》$/, '$1')
    const info = [c.grade, c.edition].filter(Boolean).join('，')
    const name = (c.document_id ? '' : '示例资料') +
      (title ? '《' + title + '》' : c.document_id ? '教材' : '') +
      (info ? '（' + info + '）' : '')
    const key = JSON.stringify([c.document_id, name])
    if (!books.has(key)) books.set(key, { key, name, chapters: new Map(), excerpts: new Set() })
    const book = books.get(key)
    const chapter = c.chapter && c.chapter !== title ? c.chapter : ''
    if (!book.chapters.has(chapter)) book.chapters.set(chapter, [])
    if (c.page) book.chapters.get(chapter).push([Number(c.page), Number(c.end_page || c.page)])
    for (const sentence of sentences(c.text)) {
      if (book.excerpts.size >= 4) break
      book.excerpts.add(sentence)
    }
  }
  return [...books.values()].map(book => ({ ...book, location: describe(book.chapters) }))
})
</script>

<template>
  <div v-for="book in sources" :key="book.key" class="source">
    <BookOpen :size="17" aria-hidden="true" />
    <div>
      这段回答参考了<strong>{{ book.name }}</strong><template v-if="book.location">的{{ book.location }}</template>。
      <details v-if="book.excerpts.size">
        <summary><span class="show">查看教材摘句</span><span class="hide">收起摘句</span><ChevronDown :size="15" aria-hidden="true" /></summary>
        <div v-for="line in book.excerpts" :key="line" class="excerpt">{{ line }}</div>
      </details>
      <div v-else>这部分内容未能完整提取，请对照教材查看。</div>
    </div>
  </div>
</template>

<style scoped>
.source { display:grid; grid-template-columns:17px minmax(0,1fr); gap:10px; margin:12px 0; padding:12px 15px; border-radius:12px; background:#f7f6fd; color:#555570; font-size:14px; line-height:1.75; overflow-wrap:anywhere }
.source > svg { margin-top:4px; color:#7056d6 }
strong { color:#383657; font-weight:600 }
details { margin:4px 0 0; background:none; padding:0 }
summary { display:flex; align-items:center; gap:4px; width:fit-content; color:#5843bb }
summary::-webkit-details-marker, .hide, details[open] .show { display:none }
details[open] .hide { display:inline }
details[open] svg { transform:rotate(180deg) }
.excerpt { border-top:1px solid #e3e0f3; margin-top:8px; padding-top:8px; color:#50506b; white-space:pre-wrap }
</style>

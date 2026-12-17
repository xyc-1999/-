<script setup>
import { answerLabel } from '../answerLabel.js'

import {ref,computed} from 'vue'
import {ElSelect,ElOption,ElDropdown,ElDropdownMenu,ElDropdownItem} from 'element-plus'
import {ArrowUp,ArrowUpRight,BookOpen,Calculator,Languages,MessagesSquare,Plus,History,MessageCircle,Ellipsis,X,Square,Layers,AudioLines} from 'lucide-vue-next'
import {useStore} from '../stores'
import {useChat} from '../composables/useChat'
import ChatMessage from '../components/ChatMessage.vue'
import HandoffStatus from '../components/HandoffStatus.vue'
import Owl from '../components/Owl.vue'
const store=useStore()
const {current,text,selected,mode,messages,panel,more,older,handoff,busy,progress,playing,human,generation,list,open,history,send,stop,transfer,remove,offline}=useChat()
const input=ref()
const examples=computed(()=>[
['math',Calculator,'如何理解一元二次方程的判别式？'],
['chinese',BookOpen,'怎样区分比喻和拟人？'],
['english',Languages,'一般过去时怎么用？'],
['chemistry',Layers,'配平化学方程式：Fe + O2 → Fe3O4'],
['physics',Calculator,'欧姆定律的适用条件是什么？'],
['biology',BookOpen,'光合作用的过程是什么？'],
['history',History,'工业革命的影响是什么？'],
['geography',Layers,'季风的成因是什么？']
].filter(([id])=>store.subjects.some(s=>s.id===id)))
function fill(id,q){selected.value=[id];text.value=q;input.value.focus()}
function key(e){if(!e.isComposing&&!e.shiftKey&&e.keyCode!==229){e.preventDefault();send()}}
</script>
<template>
<div class="layout" @keydown.esc="store.drawer=false">
<div class="shade" v-if="store.drawer" @click="store.drawer=false"></div>
<aside :class="{shown:store.drawer}">
<button class="primary new" :disabled="busy" @click="open()"><Plus/>新建对话</button>
<div class="row caption"><History :size="16"/>最近对话<button class="mobile end" aria-label="关闭" @click="store.drawer=false"><X/></button></div>
<div class="scroll">
<div class="row session" v-for="s in store.sessions" :key="s.id" :class="{active:s.id===current?.id}">
<button class="title" :disabled="busy" @click="open(s)" :title="s.title"><MessageCircle :size="16"/><span>{{s.title}}</span></button>
<el-dropdown trigger="click" @command="cmd=>remove(s,cmd==='clear')"><button aria-label="会话操作"><Ellipsis :size="16"/></button><template #dropdown><el-dropdown-menu><el-dropdown-item command="clear">清空消息</el-dropdown-item><el-dropdown-item command="delete">删除对话</el-dropdown-item></el-dropdown-menu></template></el-dropdown>
</div>
<small v-if="!store.sessions.length">还没有对话记录</small>
<button v-if="more" @click="list(true)">加载更多</button>
</div>
</aside>
<main>
<div class="row toolbar"><strong>{{current?.title||'智能答疑'}}</strong><button class="pill end" :disabled="busy||!!human" @click="transfer"><MessagesSquare :size="17"/>{{human?'教师答疑':'转接教师'}}</button></div>
<div ref="panel" class="scroll feed" @scroll="panel.scrollTop<30&&older&&history(current,true)">
<div class="wrap welcome" v-if="!messages.length&&!human&&!progress&&!generation">
<Owl/><h1>你好，今天想学点什么？</h1><p>把问题告诉我，我会查找课程资料，找不到可靠答案时会转给老师。</p>
<div class="examples"><button v-for="[id,Icon,q] in examples" :class="id" @click="fill(id,q)"><span class="row"><i><component :is="Icon" :size="20"/></i>{{store.names([id])}}<ArrowUpRight class="end" :size="18"/></span>{{q}}</button></div>
</div>
<div v-else class="wrap stream">
<button v-if="older" @click="history(current,true)">查看更早消息</button>
<ChatMessage v-for="m in messages" :key="m.id" :m="m" student @retry="send"/>
<article v-if="playing?.shown"><small>AI 助手 · {{answerLabel(playing)}}</small><div class="bubble">{{playing.shown}}</div></article>
<p role="status" v-else-if="progress||generation">{{progress||'正在处理问题…'}}</p>
</div></div>
<div class="wrap dock">
<p v-if="offline" role="alert">实时连接中断，正在同步消息…</p>
<HandoffStatus v-if="handoff" :task="handoff"><button :disabled="busy" @click="transfer">取消转接</button></HandoffStatus>
<div class="composer">
<textarea ref="input" v-model="text" :readonly="busy" maxlength="8000" aria-label="问题" :placeholder="human?'补充问题，发送给老师…':'输入你的问题，Shift + Enter 换行…'" @keydown.enter="key"></textarea>
<div class="row">
<el-select v-if="!human" v-model="selected" multiple filterable collapse-tags collapse-tags-tooltip :multiple-limit="3" :disabled="busy" aria-label="选择学科，最多三科" placeholder="选择学科"><template #prefix><Layers :size="16"/></template><el-option v-for="s in store.subjects" :key="s.id" :value="s.id" :label="s.name"/></el-select>
<label v-if="!human" class="mode"><AudioLines :size="16"/><select v-model="mode" :disabled="busy" aria-label="回答模式"><option value="stream">流式回答</option><option value="normal">普通回答</option></select></label>
<button v-if="generation||playing" class="primary send end" aria-label="停止" @click="stop"><Square fill="white" :size="16"/></button>
<button v-else class="primary send end" aria-label="发送" :disabled="busy||!text.trim()" @click="send()"><ArrowUp/></button>
</div></div>
<footer>优先查教材，通用知识经复核后回答，无法确认时转教师</footer></div>
</main></div></template>

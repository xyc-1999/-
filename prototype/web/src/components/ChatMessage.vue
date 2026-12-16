<script setup>
import { answerLabel } from '../answerLabel.js'

import {computed,ref} from 'vue'
import MarkdownIt from 'markdown-it'
import katex from 'katex'
import DOMPurify from 'dompurify'
import {ThumbsUp,ThumbsDown} from 'lucide-vue-next'
import {ElMessageBox,ElMessage} from 'element-plus'
import {api} from '../api/client'
import {labels,time} from '../api/contracts'
import CitationList from './CitationList.vue'
const props=defineProps({m:Object,student:Boolean})
defineEmits(['retry'])
const md=new MarkdownIt({html:false,breaks:true}).disable(['image','link','autolink'])
md.inline.ruler.before('escape','math',(state,silent)=>{
const match=/^(\$\$|\\\[|\\\(|\$)/.exec(state.src.slice(state.pos))
if(!match)return false
const open=match[0],close=({'\\[':'\\]','\\(':'\\)'})[open]||open
const i=state.pos+open.length,end=state.src.indexOf(close,i)
if(end<=i)return false
if(!silent){
const t=state.push('formula','',0)
t.content=state.src.slice(i,end)
t.blockMath=open==='$$'||open==='\\['
}
state.pos=end+close.length
return true
})
md.renderer.rules.formula=(tokens,i)=>katex.renderToString(tokens[i].content,{trust:false,throwOnError:false,maxSize:10,maxExpand:500,displayMode:tokens[i].blockMath,output:'html'})
const html=computed(()=>DOMPurify.sanitize(md.render(props.m.content||''),{USE_PROFILES:{html:true}}))
const retry=computed(()=>props.m.generation_id||sessionStorage['retry:'+props.m.id])
const rating=ref('')
async function vote(value){
let reason=''
if(value==='down')reason=(await ElMessageBox.prompt('可以留下原因，帮助改进回答','反馈',{confirmButtonText:'提交',cancelButtonText:'取消',inputPattern:/^[\s\S]{0,2000}$/,inputErrorMessage:'最多 2000 字'})).value||''
await api('/messages/'+props.m.id+'/feedback','PUT',{rating:value,reason})
rating.value=value;ElMessage.success('反馈已保存')
}
</script>
<template><article :class="m.role" v-if="m.status!=='pending_review'&&m.status!=='handed_off'">
<small>{{labels[m.role]}} {{m.role==='assistant'?'· '+answerLabel(m):''}} {{time(m.created_at)}} {{labels[m.status]}}</small>
<div class="bubble" v-if="m.content" v-html="html"></div>
<citation-list :items="m.citations"/>
<button v-if="student&&retry&&['failed','cancelled'].includes(m.status)" @click="$emit('retry',retry)">重新尝试</button>
<div v-if="student&&['assistant','teacher'].includes(m.role)&&m.status==='completed'" class="row"><button aria-label="有帮助" :class="{active:rating==='up'}" @click="vote('up')"><ThumbsUp :size="15"/></button><button aria-label="没帮助" :class="{active:rating==='down'}" @click="vote('down')"><ThumbsDown :size="15"/></button></div>
</article></template>

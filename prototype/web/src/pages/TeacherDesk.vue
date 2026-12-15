<script setup>
const reasonLabels = {
  school_information: '校内安排需要确认', student_requested: '学生主动请求', no_matching_knowledge: '未匹配到教材',
  irrelevant: '教材与问题无关', insufficient_evidence: '资料不足', conflicting_evidence: '资料矛盾',
  clarification_exhausted: '题干仍不完整', provider_unavailable: '答疑服务不可用',
  answer_verification_failed: '答案未通过复核', model_unable_to_answer: '模型无法确认答案'
}

import {ref,computed,onMounted,onUnmounted} from 'vue'
import {api,post,report} from '../api/client'
import {labels,time,ids} from '../api/contracts'
import {useStore} from '../stores'
import ChatMessage from '../components/ChatMessage.vue'
import HandoffStatus from '../components/HandoffStatus.vue'
const store=useStore(),mine=ref(false),tasks=ref([]),task=ref(),reply=ref(''),busy=ref(false)
const filtered=computed(()=>tasks.value.filter(t=>mine.value?t.teacher_id===store.user.id:t.status==='pending'))
let version=0,timer,last
async function refresh(id=task.value?.id){
const token=++version,rows=[]
let cursor=''
do{
const r=await api('/handoffs?cursor='+cursor)
rows.push(...r.items);cursor=r.next_cursor
}while(cursor)
if(token!==version)return
tasks.value=rows.sort((a,b)=>b.created_at.localeCompare(a.created_at))
const active=filtered.value.find(t=>t.id===id)||filtered.value[0]
const detail=active?await api('/handoffs/'+active.id):null
if(version!==token)return
if(task.value?.id!==detail?.id)reply.value=''
task.value=detail
}
async function action(name){
if(busy.value)return
busy.value=true
const t=task.value
try{
const sending=name==='replies'
if(sending&&last?.signature!==t.id+reply.value)last={signature:t.id+reply.value,key:crypto.randomUUID()}
await post('/handoffs/'+t.id+'/'+name,sending?{content:reply.value.trim(),expected_revision:t.revision}:undefined,sending?last.key:undefined)
last=null;reply.value=''
mine.value=name!=='release'
}finally{busy.value=false;await refresh(t.id)}
}
onMounted(()=>{timer=setInterval(()=>{if(!document.hidden&&!busy.value)refresh().catch(report)},5000);return refresh()})
onUnmounted(()=>clearInterval(timer))
</script><template>
<div class="staff"><div class="row"><h2>教师工作台</h2><button class="pill end" @click="refresh()">刷新</button></div>
<div class="desk"><section><div class="row"><button v-for="v in [false,true]" :class="{active:mine===v}" @click="mine=v;refresh()">{{v?'我的任务':'待接队列'}}</button></div>
<p v-if="!filtered.length">暂无答疑任务</p>
<button v-for="t in filtered" :key="t.id" class="task" :class="{active:t.id===task?.id}" @click="refresh(t.id)">{{store.names(ids(t.subjects))}} · {{labels[t.status]}}<small>{{time(t.created_at)}} · {{t.id.slice(-6)}}</small></button></section>
<section v-if="task"><HandoffStatus :task="task"/><p>转接原因 · {{reasonLabels[task.reason_code] || task.reason_code}}</p><details v-if="task.context"><summary>问题背景</summary>{{task.context.summary}} · {{task.context.source}} · 检索 {{task.context.attempts}} 次</details>
<ChatMessage v-for="m in task.messages" :key="task.id+m.seq" :m="m"/>
<button class="primary" v-if="task.status==='pending'" :disabled="busy" @click="action('claim')">领取问题</button>
<template v-else-if="['assigned','in_progress'].includes(task.status)">
<textarea v-model="reply" aria-label="教师回复" placeholder="输入答疑内容…" maxlength="8000"/>
<div class="row"><button :disabled="busy" @click="action(task.status==='assigned'?'release':'resolve')">{{task.status==='assigned'?'退回队列':'标记解决'}}</button><button class="end primary" :disabled="busy||!reply.trim()" @click="action('replies')">发送回复</button></div>
</template></section><section v-else>请选择答疑任务查看上下文</section></div></div></template>

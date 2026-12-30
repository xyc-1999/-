<script setup>
import {ref,onMounted} from 'vue'
import {api,report} from '../api/client'
const counts=ref([])
const reasons={school_information:"校务确认",student_requested:"学生请求",conflicting_evidence:"资料冲突",clarification_exhausted:"追问达到上限",answer_verification_failed:"复核未通过",provider_unavailable:"服务不可用",task_timeout:"任务超时",no_matching_knowledge:"未匹配教材",insufficient_evidence:"证据不足",handoff_failed:"转接未确认"}
const items=ref([]), steps=ref([]), selected=ref(''), query=ref(''), cursor=ref(), busy=ref(false)
const names={understand:'理解问题',classify_policy:'规则判断',retrieve:'检索教材',assess_evidence:'依据审核',
 rewrite_query:'改写检索词',decide_strategy:'选择回答方式',draft_answer:'生成教材答案',verify_answer:'核对引用',
 draft_general:'通用解答',verify_general:'独立复核',handoff:'转交教师',clarify:'追问',publish:'发布'}
const status={completed:'已完成',handed_off:'转教师',retry:'重试',failed:'失败',ok:'执行完成'}
async function load(more=false){
 busy.value=true
 try{
  if(!more)counts.value=(await api('/admin/agent-logs/outcomes/summary')).items
  const params=new URLSearchParams({generation_id:query.value.trim()})
  if(more)params.set('before',cursor.value)
  const data=await api('/admin/agent-logs?'+params)
  items.value=more?[...items.value,...data.items]:data.items
  cursor.value=data.next
  selected.value=''
 }catch(error){report(error)}finally{busy.value=false}
}
async function show(id){
 selected.value=selected.value===id?'':id
 steps.value=[]
 if(!selected.value)return
 try{
  const data=await api('/admin/agent-logs/'+id)
  if(selected.value===id)steps.value=data.items
 }catch(error){report(error)}
}
onMounted(()=>load())
</script>
<template>
<section class="traces">
 <h3>Agent 执行记录</h3>
 <details v-if="counts.length">
  <summary>全部生成任务的转接和失败原因（含历史记录）</summary>
  <p v-for="item in counts" :key="item.status+item.reason_code">{{status[item.status]}} · {{reasons[item.reason_code]||item.reason_code}} · {{item.total}} 次</p>
 </details>
 <form class="row" @submit.prevent="load()">
  <input v-model="query" placeholder="输入完整答疑编号，留空查最近记录" aria-label="答疑编号" maxlength="32">
  <button class="pill" :disabled="busy">查询</button>
 </form>
 <p v-if="!items.length">{{busy?'正在读取…':'暂无匹配的执行记录'}}</p>
 <div v-for="r in items" :key="r.generation_id">
  <button class="entry" @click="show(r.generation_id)" :aria-expanded="selected===r.generation_id">
   {{r.created_at.replace('T',' ').slice(0,19)}} UTC · {{status[r.status]||r.status}} {{r.reason_code}}
   <code>{{r.generation_id}}</code>
  </button>
  <ol v-if="selected===r.generation_id">
   <li v-for="s in steps" :key="s.id">
    <b>{{names[s.node_name]||s.node_name}}</b> · 第 {{s.attempt}} 次 · {{s.duration_ms}} ms · {{status[s.status]||s.status}} {{s.reason_code}}
    <span v-if="s.details?.total_tokens" class="tok-pill">
     Token {{s.details.prompt_tokens}} + {{s.details.answer_tokens}} = {{s.details.total_tokens}} · ¥{{Number(s.details.estimated_total_cost_cny||0).toFixed(6)}} ({{s.details.token_source}})
    </span>
    <div v-if="s.details.chunks">命中 {{s.details.chunks.length}} 个分片</div>
    <code v-if="Object.keys(s.details).length">{{JSON.stringify(s.details)}}</code>
   </li>
  </ol>
 </div>
 <button v-if="cursor" class="pill" :disabled="busy" @click="load(true)">加载更早记录</button>
</section>
</template>
<style scoped>
.traces input{flex:1;min-width:12rem}
.entry{width:100%;padding:12px 0;text-align:left;border-bottom:1px solid #e5e7eb}
code{display:block;font-size:12px;overflow-wrap:anywhere;color:#59647c}
.tok-pill{display:inline-block;margin-left:6px;padding:1px 8px;border-radius:99px;background:#f0ecff;color:#5939cf;font-size:12px}
li{padding:6px}
</style>

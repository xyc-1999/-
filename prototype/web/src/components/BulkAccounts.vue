<script setup>
import {ref,onMounted} from 'vue'
import {api,post,report} from '../api/client'
const emit=defineEmits(['changed'])
const file=ref(),preview=ref(),results=ref([]),logs=ref([]),offset=ref(0),busy=ref(false)
const actions={register:'注册',create:'创建',edit:'编辑',enable:'启用',disable:'禁用','reset-password':'重置密码',approve:'审核通过',reject:'驳回',issue:'生成邀请码',revoke:'停用邀请码',import:'批量创建',profile:'修改班级'}
async function refresh(pos=0){
 logs.value=await api('/admin/user-logs?offset='+pos)
 offset.value=pos
}
async function submit(confirm=false){
 const f=file.value.files[0]
 if(!f)return
 const body=new FormData()
 body.append('file',f)
 busy.value=true
 try{
  const r=await post('/admin/users/import'+(confirm?'?confirm='+preview.value.token:''),body)
  if(confirm){
   results.value=r.items
   file.value.value=''
   preview.value=null
   emit('changed')
   await refresh()
  }else preview.value=r
 }catch(e){preview.value=null;report(e)}finally{busy.value=false}
}
onMounted(()=>refresh())
</script>
<template>
<section>
<h3>批量导入用户</h3>
<p><a href="/api/v1/admin/users-template" download>下载 Excel 模板</a>　每批最多 100 人，文件不超过 2 MB。</p>
<p>角色填“学生”或“教师”。学生班级可选，教师任教学科用逗号分隔。账号及编号请按文本填写。</p>
<div v-if="results.length"><strong>已导入 {{results.length}} 人。请保存以下初始密码，关闭后不再显示。</strong>
<pre>{{results.map(r=>r.username+'    '+r.initial_password).join('\n')}}</pre><button @click="results=[]">已保存，关闭</button></div>
<div v-show="!results.length">
<input type="file" ref="file" accept=".xlsx" :disabled="busy" @change="preview=null">
<button class="pill" :disabled="busy" @click="submit()">预览导入</button>
<div v-if="preview"><p v-for="r in preview.items" :key="r.line">第 {{r.line}} 行 · {{r.role}} {{r.username}} {{r.display}} {{r.number}} {{r.class_name}} {{r.subjects}} <strong style="color:#b42318">{{r.error}}</strong></p>
<button class="primary" :disabled="!preview.token||busy" @click="submit(true)">确认导入 {{preview.items.length}} 人</button>
</div></div>
</section>
<section><div class="row"><h3>用户操作日志</h3><button class="end pill" @click="refresh()">刷新日志</button></div>
<p v-for="l in logs.items" :key="l.id">{{new Date(l.created_at+'Z').toLocaleString()}} · {{l.operator_name}} · {{actions[l.action]}} · {{l.target_name}}</p>
<button v-if="offset" @click="refresh(offset-30)">上一页</button><button v-if="logs.more" @click="refresh(offset+30)">下一页</button>
</section></template>
<style scoped>pre{overflow:auto;max-height:320px}section{overflow-wrap:anywhere}</style>
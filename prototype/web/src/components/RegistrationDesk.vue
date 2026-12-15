<script setup>
import {ref,onMounted} from 'vue'
import {ElMessageBox} from 'element-plus'
import {api,post,report} from '../api/client'
import {useStore} from '../stores'
const emit=defineEmits(['changed'])
const store=useStore(),regs=ref([]),codes=ref([]),rp=ref(0),cp=ref(0),quota=ref(1),days=ref(7)
async function refresh(){
 ;[regs.value,codes.value]=await Promise.all([api('/admin/registrations?offset='+rp.value),api('/admin/invitations?offset='+cp.value)])
}
async function review(u,ok){
 let reason=''
 if(ok)await ElMessageBox.confirm('确认已核实 '+u.display_name+' 的教师身份及任教学科？','通过教师申请')
 else reason=(await ElMessageBox.prompt('请填写驳回原因','驳回教师申请',{inputPattern:/\S/,inputErrorMessage:'请填写原因'})).value
 await post('/admin/registrations/'+u.request_id+(ok?'/approve':'/reject'),{reason})
 emit('changed')
 await refresh()
}
async function issue(){
 const r=await post('/admin/invitations',{quota:quota.value,days:days.value})
 cp.value=0
 await refresh()
 await ElMessageBox.alert(r.code,'邀请码仅显示一次 · '+r.id.slice(-6),{confirmButtonText:'已保存'})
}
async function revoke(c){
 await ElMessageBox.confirm('确认停用这条邀请码？')
 await post('/admin/invitations/'+c.id+'/revoke')
 await refresh()
}
onMounted(refresh)
</script>
<template>
<section><div class="row"><h3>教师注册审核</h3><button class="end pill" @click="refresh">刷新</button></div>
<p v-if="!regs.items?.length">本页暂无待审核申请</p>
<div v-for="u in regs.items" :key="u.id">
<strong>{{u.display_name}}</strong> · {{u.username}} · 工号 {{u.number}}
<p>申请任教 {{store.names(u.subjects)}}</p>
<button class="primary" @click="review(u,true).catch(report)">通过</button><button @click="review(u,false).catch(report)">驳回</button></div>
<button v-if="rp" @click="rp-=20;refresh()">上一页</button><button v-if="regs.more" @click="rp+=20;refresh()">下一页</button>
</section>
<section><h3>学生邀请码</h3>
<form class="row multi" @submit.prevent="issue"><label>名额 <input type="number" required v-model.number="quota" min="1" max="10000"></label>
<label>有效天数 <input type="number" required v-model.number="days" min="1" max="365"></label><button class="primary">生成邀请码</button></form>
<p v-for="c in codes.items" :key="c.id">编号 {{c.id.slice(-6)}} · 已用 {{c.used}} / {{c.quota}} · {{new Date(c.expires_at+'Z').toLocaleString()}} 到期 <button v-if="c.usable" @click="revoke(c).catch(report)">停用</button><small v-else>已失效</small></p>
<button v-if="cp" @click="cp-=20;refresh()">上一页</button><button v-if="codes.more" @click="cp+=20;refresh()">下一页</button>
</section></template>
<style scoped>input{width:85px}form{margin:12px 0}section{overflow-wrap:anywhere}</style>
<script setup>
import {ref,onMounted} from 'vue'
import {ElDialog,ElMessage} from 'element-plus'
import {api} from '../api/client'
import {useStore} from '../stores'
const emit=defineEmits(['close'])
const info=ref(),store=useStore()
onMounted(async()=>info.value=await api('/me/profile'))
async function save(){
 await api('/me/profile','PATCH',{class_name:info.value.class_name})
 ElMessage.success('班级已保存')
 emit('close')
}
</script>
<template>
<ElDialog title="个人信息" :model-value="true" width="min(420px,92vw)" @close="emit('close')">
<div v-if="info">
<p>姓名　{{info.display_name}}</p><p>账号　{{info.username}}</p>
<p v-if="info.role!=='admin'">{{info.role==='student'?'学号':'工号'}}　{{info.number||'未填写'}}</p>
<p v-if="info.role==='teacher'">任教学科　{{store.names(info.subjects)}}</p>
<form v-if="info.role==='student'" @submit.prevent="save">
<label>班级（选填）<input maxlength="80" v-model.trim="info.class_name" placeholder="例如 七年级一班"></label>
<button class="primary">保存班级</button></form>
</div></ElDialog></template>
<style scoped>p{margin:10px 0;overflow-wrap:anywhere}input{display:block;border:1px solid #ddd;padding:10px;width:100%;border-radius:8px;margin:8px 0 16px}</style>
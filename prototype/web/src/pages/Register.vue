<script setup>
import {ref,onMounted} from 'vue'
import {api,post,report} from '../api/client'
import AccountFields from '../components/AccountFields.vue'
const emit=defineEmits(['back'])
const tab=ref('student'),subjects=ref([]),note=ref(''),busy=ref(false)
const empty=()=>({username:'',display_name:'',number:'',class_name:'',subjects:[],password:'',invitation:''})
const data=ref(empty()),confirm=ref('')
function select(t){tab.value=t;note.value='';data.value=empty();confirm.value=''}
onMounted(async()=>subjects.value=(await api('/auth/subjects')).items)
async function submit(){
 busy.value=true
 try{
  if(tab.value==='status'){
   const {username,password}=data.value
   const r=await post('/auth/registration-status',{username,password})
   note.value=({pending:'等待管理员审核',rejected:'已驳回',active:'已通过，可以登录',disabled:'账号已禁用'})[r.status]+(r.reason?' · '+r.reason:'')
  }else{
   if(confirm.value!==data.value.password)throw Error('两次密码不一致')
   if(tab.value==='teacher'&&!data.value.subjects.length)throw Error('请选择任教学科')
   const result=await post('/auth/register/'+tab.value,data.value)
   select('status')
   note.value=result.status==='pending'?'申请已提交，请等待管理员审核。':'注册成功，请返回登录。'
  }
 }catch(e){report(e)}finally{busy.value=false}
}
</script>
<template><div class="screen"><form @submit.prevent="submit"><h2>知问学堂</h2>
<nav><button type="button" :disabled="busy" v-for="(name,t) in {student:'学生注册',teacher:'教师注册',status:'查询进度'}" :class="{active:t===tab}" @click="select(t)">{{name}}</button></nav>
<p role="status" v-if="note">{{note}}</p>
<AccountFields v-if="tab!=='status'" :data="data" :role="tab" :subjects="subjects"/>
<label v-else>账号<input required v-model.trim="data.username"></label>
<label v-if="tab==='student'">学校邀请码<input required v-model.trim="data.invitation"></label>
<label>密码<input type="password" required v-model="data.password" :minlength="tab==='status'?1:10" maxlength="128" placeholder="至少 10 个字符"></label>
<label v-if="tab!=='status'">确认密码<input required type="password" v-model="confirm"></label>
<button class="primary" :disabled="busy">{{tab==='status'?'查询进度':tab==='teacher'?'提交审核':'注册账号'}}</button>
<button type="button" @click="emit('back')">返回登录</button>
</form></div></template>
<style scoped>
.screen{height:100dvh;overflow:auto;display:flex;background:linear-gradient(135deg,#ede9ff,#f6f9ff);padding:18px}form{margin:auto;background:white;border-radius:22px;padding:26px;width:min(100%,440px)}nav{display:flex;flex-wrap:wrap;margin:14px 0}label{display:block;margin:10px 0;font-size:14px}input{display:block;width:100%;border:1px solid #deddea;padding:10px;border-radius:9px;margin-top:4px}form>button{width:100%;margin-top:10px}p{color:#52409e;overflow-wrap:anywhere}
</style>
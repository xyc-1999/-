<script setup>
import Register from './Register.vue'
const registering=ref(false)
import {ref} from 'vue'
import {GraduationCap,Eye,EyeOff} from 'lucide-vue-next'
import {post} from '../api/client'
const props=defineProps({user:Object})
const emit=defineEmits(['login','cancel','changed'])
const name=ref(localStorage.getItem('qa.username')||''),remember=ref(!!name.value)
const password=ref(''),next=ref(''),again=ref(''),error=ref(''),busy=ref(false),visible=ref(false)
async function submit(){
 if(busy.value)return
 busy.value=true
 error.value=''
 try{
  if(props.user){
   if(next.value!==again.value)throw Error('两次输入的新密码不一致')
   await post('/auth/change-password',{current_password:password.value,new_password:next.value})
   emit('changed')
  }else{
   const user=await post('/auth/sign-in',{username:name.value.trim(),password:password.value})
   if(remember.value)localStorage.setItem('qa.username',name.value.trim())
   else localStorage.removeItem('qa.username')
   emit('login',user)
  }
 }catch(e){error.value=e.message}finally{busy.value=false}
}
</script>
<template>
<Register v-if="registering&&!user" @back="registering=false"/><div v-else class="login">
<form @submit.prevent="submit">
<div class="school"><GraduationCap :size="31"/>知问学堂</div>
<h1>{{user?(user.must_change_password?'设置新密码':'修改密码'):'登录学堂'}}</h1>
<p>{{user?user.username+' · 修改后请重新登录':'使用学校分配的账号进入学习或工作空间'}}</p>
<label v-if="!user">账号<input required autocomplete="username" v-model="name" maxlength="64" placeholder="请输入账号"></label>
<label>{{user?'当前密码':'密码'}}
<span class="field"><input required v-model="password" :type="visible?'text':'password'" autocomplete="current-password" maxlength="128" :placeholder="user?.must_change_password?'请输入初始密码':'请输入密码'">
<button type="button" :aria-label="visible?'隐藏密码':'显示密码'" @click="visible=!visible"><component :is="visible?EyeOff:Eye" :size="18"/></button></span></label>
<template v-if="user">
<label>新密码<input required type="password" autocomplete="new-password" minlength="10" maxlength="128" v-model="next" placeholder="至少 10 个字符，与原密码不同"></label>
<label>确认新密码<input required type="password" autocomplete="new-password" v-model="again" placeholder="再次输入新密码"></label>
</template>
<label v-else class="remember"><input type="checkbox" v-model="remember">记住账号</label>
<p role="alert" v-if="error">{{error}}</p>
<button class="primary" :disabled="busy">{{busy?'请稍候…':user?'保存新密码':'登录'}}</button>
<button class="secondary" type="button" v-if="user" @click="emit('cancel')">{{user.must_change_password?'退出登录':'返回'}}</button>
<button v-if="!user" type="button" class="secondary" @click="registering=true">立即注册 · 查询审核进度</button>
</form></div>
</template>
<style scoped>
.login{height:100dvh;overflow:auto;display:flex;padding:24px 16px;background:radial-gradient(ellipse at 12% 0%,#e7e2ff,transparent 56%),linear-gradient(135deg,#fafaff,#eef4ff)}
form{margin:auto;width:min(100%,418px);border:1px solid #eeeefa;border-radius:24px;background:white;padding:clamp(24px,5vw,40px);box-shadow:0 20px 60px #42338112}
.school{display:flex;align-items:center;gap:9px;font-size:19px;color:var(--purple);font-weight:bold;margin-bottom:26px}
h1{font-size:26px}p{color:#777589;font-size:14px;margin:6px 0 20px}
label{display:block;font-size:14px;margin-top:16px;font-weight:500}
input:not([type=checkbox]){display:block;width:100%;padding:12px;border:1px solid #deddea;border-radius:10px;margin-top:6px;outline-color:var(--purple)}
.field{display:block;position:relative}.field button{position:absolute;right:2px;top:6px;color:#807b96}.field input{padding-right:48px!important}
.remember{display:flex;gap:6px;align-items:center;accent-color:var(--purple)}
.primary,.secondary{width:100%;margin-top:20px;min-height:44px}
[role=alert]{color:#b42318;margin:12px 0 0}
</style>
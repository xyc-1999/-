<script setup>
import ProfileDialog from './components/ProfileDialog.vue'
const showProfile=ref(false)
import {ref,onMounted,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ElDropdown,ElDropdownMenu,ElDropdownItem,ElMessage} from 'element-plus'
import {GraduationCap,ChevronsUpDown,Menu,LogOut} from 'lucide-vue-next'
import {useStore} from './stores'
import {api,post,report,clearAuth} from './api/client'
import Login from './pages/Login.vue'
const store=useStore(),router=useRouter(),route=useRoute(),busy=ref(true),editing=ref(false)
const labels={student:'学生',teacher:'教师',admin:'管理员'}
const channel=new BroadcastChannel('qa-account')
channel.onmessage=()=>location.reload()
function reset(){
 showProfile.value=false
 clearAuth()
 store.$reset()
 editing.value=false
 for(const k of Object.keys(sessionStorage))if(/^(last:|retry:|cursor:)/.test(k))sessionStorage.removeItem(k)
 router.replace('/login')
}
window.addEventListener('expired',reset)
watch(()=>[route.path,store.user,busy.value],()=>{
 if(busy.value)return
 const path=store.user&&!store.user.must_change_password?'/'+store.user.role:'/login'
 if(route.path!==path)router.replace(path)
})
async function enter(user){
 busy.value=true
 try{
  if(user)channel.postMessage('login')
  const account=user||await api('/me')
  if(!account.must_change_password)store.subjects=(await api('/subjects')).items
  store.user=account
 }catch(e){reset();if(e.status!==401)report(e)}
 finally{busy.value=false}
}
async function exit(){
 await post('/auth/sign-out')
 reset()
 channel.postMessage('logout')
}
function changed(){
 reset()
 channel.postMessage('logout')
 ElMessage.success('密码已修改，请用新密码登录')
}
onMounted(()=>enter())
</script>
<template>
<div v-if="busy" class="center">正在连接知问学堂…</div>
<Login v-else-if="!store.user||store.user.must_change_password||editing" :key="store.user?.id||'login'" :user="store.user" @login="enter" @cancel="store.user.must_change_password?exit():editing=false" @changed="changed"/>
<template v-else>
<header><button class="mobile" v-if="store.user.role==='student'" aria-label="历史会话" @click="store.drawer=true"><Menu/></button>
<strong class="brand"><GraduationCap/>知问学堂</strong><span class="tag">{{labels[store.user.role]}}</span>
<el-dropdown trigger="click" @command="cmd=>cmd==='exit'?exit():cmd==='profile'?(showProfile=true):(editing=true)">
<button class="identity"><b>{{store.user.username[0].toUpperCase()}}</b>{{store.user.username}}<ChevronsUpDown :size="16"/></button>
<template #dropdown><el-dropdown-menu>
<el-dropdown-item command="profile">个人信息</el-dropdown-item>
<el-dropdown-item command="password">修改密码</el-dropdown-item>
<el-dropdown-item divided command="exit"><LogOut :size="15"/>退出登录</el-dropdown-item>
</el-dropdown-menu></template></el-dropdown></header>
<ProfileDialog v-if="showProfile" @close="showProfile=false"/>
<router-view v-if="route.path==='/'+store.user.role" :key="store.user.id"/>
</template></template>

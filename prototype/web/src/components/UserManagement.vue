<script setup>
import {ref,onMounted} from 'vue'
import {ElMessageBox,ElMessage} from 'element-plus'
import AccountFields from './AccountFields.vue'
import {api,post,report} from '../api/client'
import {useStore} from '../stores'
const store=useStore(),q=ref(''),role=ref(''),status=ref(''),list=ref([]),more=ref(false),pos=ref(0),form=ref(),busy=ref(false)
const roles={student:'学生',teacher:'教师',admin:'管理员'},states={active:'正常',disabled:'已禁用',pending:'待审核',rejected:'已驳回'}
async function refresh(offset=0){
 const result=await api('/admin/users?'+new URLSearchParams({q:q.value,role:role.value,status:status.value,offset}))
 list.value=result.items;more.value=result.more;pos.value=offset
}
function start(role='student'){form.value={role,username:'',display_name:'',number:'',subjects:[],class_name:''}}
async function edit(u){
 const {id,role,display_name,number,class_name,subjects}=await api('/admin/users/'+u.id)
 form.value={id,role,display_name,number,class_name,subjects}
}
async function password(r){if(r.initial_password)await ElMessageBox.alert(r.initial_password,'初始密码仅显示一次，请妥善交付',{confirmButtonText:'已保存'})}
async function save(){
 busy.value=true
 try{
  const {id,role,...data}=form.value
  const r=id?await api('/admin/users/'+id,'PATCH',data):await post('/admin/users',form.value)
  form.value=null
  await password(r)
  await refresh()
  ElMessage.success('账号已保存')
 }catch(e){report(e)}finally{busy.value=false}
}
async function action(u,key,label){
 await ElMessageBox.confirm('确认'+label+'账号 '+u.username+'？','账号管理')
 const r=await post('/admin/users/'+u.id+'/'+key)
 await password(r)
 await refresh(pos.value)
}
onMounted(()=>refresh())
</script>
<template><section class="accounts"><div class="row multi"><h3>用户管理</h3>
<button class="primary" @click="start()">新增用户</button></div>
<form v-if="form" @submit.prevent="save">
<select aria-label="新用户身份" :disabled="!!form.id" :value="form.role" @change="start($event.target.value)"><option v-for="(name,r) in roles" :value="r">{{name}}</option></select>
<AccountFields :data="form" :role="form.role" :subjects="store.subjects" :edit="!!form.id"/>
<button class="primary" :disabled="busy">保存账号</button><button type="button" @click="form=null">取消</button>
</form>
<div class="row multi filters"><input v-model="q" @keyup.enter="refresh()" placeholder="搜索姓名、账号或编号">
<select v-model="role" @change="refresh()"><option value="">全部角色</option><option v-for="(name,r) in roles" :value="r">{{name}}</option></select>
<select v-model="status" @change="refresh()"><option value="">全部状态</option><option v-for="(name,s) in states" :value="s">{{name}}</option></select>
<button class="pill" @click="refresh()">查询</button></div>
<p v-if="!list.length">暂无匹配的用户</p>
<div class="entry" v-for="u in list" :key="u.id">
<strong>{{u.display_name}} · {{u.username}}</strong>　{{roles[u.role]}} · {{states[u.status]}}　{{u.class_name}} {{u.number}}
<div><small>最近登录 {{u.last_login_at?new Date(u.last_login_at+'Z').toLocaleString():'尚未登录'}}</small></div>
<div class="row multi" v-if="['active','disabled'].includes(u.status)">
<button @click="edit(u)">编辑</button><template v-if="u.id!==store.user.id">
<button v-if="u.status==='active'" @click="action(u,'disable','禁用').catch(report)">禁用</button>
<button v-else @click="action(u,'enable','启用').catch(report)">启用</button>
<button @click="action(u,'reset-password','重置密码').catch(report)">重置密码</button></template></div>
</div>
<button v-if="pos" @click="refresh(pos-20)">上一页</button>
<button v-if="more" @click="refresh(pos+20)">下一页</button>
</section></template>
<style scoped>
.accounts{grid-column:1/-1;overflow-wrap:anywhere}.entry{padding:12px 0;border-top:1px solid var(--line)}form,.filters{margin:14px 0}form{max-width:540px;background:#f8f8ff;border-radius:14px;padding:18px}select,input{padding:8px;border:1px solid var(--line);border-radius:8px;max-width:100%}
</style>
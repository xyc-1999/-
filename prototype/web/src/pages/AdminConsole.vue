<script setup>
import AgentExecutionLogs from '../components/AgentExecutionLogs.vue'
import TokenDashboard from '../components/TokenDashboard.vue'
import BulkAccounts from '../components/BulkAccounts.vue'
import RegistrationDesk from '../components/RegistrationDesk.vue'
import UserManagement from '../components/UserManagement.vue'
import KnowledgeLibrary from '../components/KnowledgeLibrary.vue'
import {ref,onMounted,onUnmounted} from 'vue'
import {ElMessage,ElTable,ElTableColumn} from 'element-plus'
import {api,post,report} from '../api/client'
import {labels} from '../api/contracts'
import {useStore} from '../stores'
const revision=ref(0),tokenBoard=ref()
const store=useStore(),metrics=ref(),health=ref([]),subjects=ref(store.subjects.map(s=>({...s,enabled:true}))),code=ref(''),name=ref(''),log=ref(),working=ref(false)
let timer
async function refresh(){
health.value=await Promise.all(['live','ready'].map(k=>api('/health/'+k).then(r=>r.status).catch(()=> '检查失败')))
metrics.value=await api('/admin/metrics')
tokenBoard.value?.load?.()
}
async function save(s,enabled){
const fields={enabled,name:s?.name||name.value.trim(),sort_order:s?.sort_order??0}
const row=s?await api('/admin/subjects/'+encodeURIComponent(s.id),'PATCH',fields):enabled===null?await api('/admin/subjects/'+encodeURIComponent(code.value.trim()),'PATCH',{enabled:true}):await post('/admin/subjects',{...fields,code:code.value.trim()})
subjects.value=[...subjects.value.filter(x=>x.id!==row.id),row].sort((a,b)=>a.sort_order-b.sort_order)
store.subjects=subjects.value.filter(x=>x.enabled)
code.value=name.value=''
ElMessage.success('学科已更新')
}
async function exportLog(){
working.value=true;log.value=null
try{const r=await post('/admin/log-exports',{});log.value=await api('/admin/log-exports/'+r.id)}finally{working.value=false}
}
onMounted(async()=>{
timer=setInterval(()=>{if(!document.hidden)refresh().catch(report)},30000)
await refresh()

})
onUnmounted(()=>clearInterval(timer))
</script><template>
<div class="staff"><div class="row"><h2>管理工作台</h2><button class="end pill" @click="refresh">刷新状态</button></div>
<section><h3>运行状态 · 演示数据</h3>
<p>服务存活：{{health[0]==='live'?'正常':health[0]}}　服务就绪：{{health[1]==='ready'?'正常':health[1]}}</p>
<div v-if="metrics"><p v-for="(rows,k) in metrics">{{k==='generations'?'AI 任务':'教师答疑'}} · 共 {{rows.reduce((n,r)=>n+Number(r.count),0)}} 条　<span v-for="r in rows">{{labels[r.status]||r.status}} {{r.count}}　</span></p>生成失败 {{metrics.generations.find(r=>r.status==='failed')?.count||0}} 次</div>
<p class="row"><button class="pill" :disabled="working" @click="exportLog">导出脱敏日志</button><a v-if="log?.download_url" :href="log.download_url" download>下载日志</a>{{labels[log?.status]}}</p></section>
<TokenDashboard ref="tokenBoard"/>
<section><h3>学科管理</h3>
<el-table :data="subjects"><el-table-column prop="code" label="编码"/><el-table-column label="名称" min-width="135"><template #default="{row}"><input aria-label="名称" v-model="row.name" maxlength="128"/></template></el-table-column><el-table-column label="排序" width="100"><template #default="{row}"><input aria-label="排序" type="number" v-model.number="row.sort_order"/></template></el-table-column><el-table-column label="操作" width="150"><template #default="{row}"><button @click="save(row,!!row.enabled)">保存</button><button @click="save(row,!row.enabled)">{{row.enabled?'停用':'启用'}}</button></template></el-table-column></el-table>
<p class="row multi"><input placeholder="学科编码" v-model="code" maxlength="64"><input placeholder="新学科名称" v-model="name" maxlength="128"><button class="primary" :disabled="!code.trim()||!name.trim()" @click="save(null,true)">新增学科</button><button :disabled="!code.trim()" @click="save(null,null)">按编码重新启用</button></p>
</section>
<RegistrationDesk @changed="revision++"/><UserManagement :key="revision"/><BulkAccounts @changed="revision++"/><KnowledgeLibrary/><AgentExecutionLogs/></div>
</template>

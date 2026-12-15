<script setup>
import {ref,onMounted,onUnmounted} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {api,post,report} from '../api/client'
import {useStore} from '../stores'
const store=useStore(),docs=ref([]),detail=ref(),file=ref(),busy=ref(false),offset=ref(0),page=ref(0)
const blank=()=>({title:'',grade:'',edition:'',subject_id:'',document_id:''})
const form=ref(blank())
const states={queued:'等待处理',running:'解析与索引中',index_ready:'待审核',published:'已发布',unpublished:'已下架',failed:'入库失败'}
const errors={NO_TEXT_LAYER:'存在没有文本层的页面，请上传文字版 PDF',PAGE_COVERAGE:'解析页码不完整',EMPTY_OR_BINARY:'文件为空或含二进制内容',INVALID_UTF8:'请另存为 UTF-8',NO_CONTENT:'没有可用正文',PARSE_FAILED:'解析失败，请核对文件',INDEX_FAILED:'向量库写入失败',EMBEDDING_FAILED:'向量生成失败',UNCLOSED_FORMULA:'公式或代码块未闭合',FORMULA_TOO_LONG:'公式过长，请调整分片长度'}
const base='/admin/knowledge/'
let timer
async function refresh(pos=offset.value){
 const r=await api(base+'documents?offset='+pos)
 docs.value=r.items
 offset.value=pos
}
function reset(j){
 form.value=j?{title:j.title,grade:j.grade,edition:j.edition,subject_id:j.subject_id,document_id:j.document_id}:blank()
 file.value.value=''
 if(j)file.value.scrollIntoView({block:'center'})
}
async function upload(){
 const f=file.value.files[0]
 if(!f||!f.size||f.size>20*1024*1024)return ElMessage.error('请选择不超过 20 MB 的非空文件')
 const body=new FormData()
 for(const [key,value] of Object.entries(form.value))if(value)body.append(key,value.trim())
 body.append('file',f)
 busy.value=true
 try{
  await post(base+'documents',body)
  reset()
  detail.value=null
  await refresh(0)
  ElMessage.success('文件已提交，索引完成后请预览并审核')
 }catch(e){report(e)}finally{busy.value=false}
}
async function preview(j,pos=0){
 detail.value=await api(base+'jobs/'+j.job_id+'?offset='+pos)
 page.value=pos
}
async function publish(j){
 const off=j.status==='published',restore=j.status==='unpublished'&&j.latest!==j.job_id
 await ElMessageBox.confirm(off?'下架后学生将无法检索该版本。':'确认已核对分片、公式与页码？发布会替换此教材的当前版本。',off?'下架教材':'审核发布')
 await post(base+'documents/'+j.document_id+(off?'/unpublish':restore?'/rollback':'/publish')+'?job_id='+j.job_id+'&revision='+j.revision)
 detail.value=null
 await refresh()
}
onMounted(()=>{
 refresh().catch(report)
 timer=setInterval(()=>{if(!document.hidden&&docs.value.some(j=>['queued','running'].includes(j.status)))refresh().catch(report)},2500)
})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
<section class="kb">
<div class="row"><h3>教材知识库</h3><button class="end pill" @click="refresh()">刷新目录</button></div>
<p>上传有使用授权的文字版 PDF、Markdown 或 TXT，单个文件不超过 20 MB。正文分片将发送到硅基流动生成向量。</p>
<form @submit.prevent="upload">
<select v-model="form.subject_id" required aria-label="教材学科" :disabled="!!form.document_id">
<option value="">选择学科</option><option v-for="s in store.subjects" :key="s.id" :value="s.id">{{s.name}}</option>
</select>
<input v-model.trim="form.title" required placeholder="教材名称" maxlength="200">
<input v-model.trim="form.grade" required placeholder="年级" maxlength="64">
<input v-model.trim="form.edition" required placeholder="教材版本" maxlength="100">
<input ref="file" type="file" accept=".txt,.md,.pdf" required aria-label="教材文件">
<button class="primary" :disabled="busy">{{busy?'上传中…':form.document_id?'提交新版':'上传教材'}}</button>
<button type="button" v-if="form.document_id" @click="reset()">取消更新</button>
</form>
<p v-if="!docs.length">本页暂无教材</p>
<div v-for="j in docs" :key="j.job_id" class="book">
<div class="row multi"><strong>{{j.title}}</strong><span>{{j.grade}} · {{j.edition}} · {{store.subjects.find(s=>s.id===j.subject_id)?.name||j.subject_id}}</span>
<b>{{states[j.status]}} {{j.status==='running'?j.progress+'%':''}}</b>
<button v-if="j.chunk_count" class="pill" @click="preview(j)">预览 {{j.chunk_count}} 个分片</button>
<button v-if="j.status==='published'" @click="publish(j).catch(report)">下架</button>
<button v-if="j.latest===j.job_id" @click="reset(j)">上传新版</button></div>
<small>{{j.job_id}} · {{j.parser||j.suffix}} {{errors[j.last_error_code]||j.last_error_code}}</small>
<div v-if="detail?.job_id===j.job_id">
<div v-for="x in detail.chunks" :key="x.chunk_id"><h4>{{x.ordinal+1}} · {{x.chapter}} {{x.page?'第 '+x.page+'–'+x.end_page+' 页':''}}</h4><pre>{{x.body}}</pre></div>
<div class="row multi">
<button v-if="page" @click="preview(j,page-10)">上一页</button>
<button v-if="page+10<j.chunk_count" @click="preview(j,page+10)">下一页</button>
<button @click="detail=null">收起</button>
<button v-if="(j.latest===j.job_id&&j.status==='index_ready')||j.status==='unpublished'" class="primary" @click="publish(j).catch(report)">{{j.status==='unpublished'?'恢复此版本':'审核发布'}}</button>
</div></div></div>
<button v-if="offset" @click="refresh(offset-30)">上一批</button>
<button v-if="docs.length===30" @click="refresh(offset+30)">下一批</button>
</section>
</template>
<style scoped>
.kb{grid-column:1/-1;overflow-wrap:anywhere}
form{display:flex;flex-wrap:wrap;gap:10px;margin:18px 0}
form>*{min-width:0;max-width:100%}
.book{padding:16px 0;border-top:1px solid #dde5ee}
.book b{color:#146b63}
pre{white-space:pre-wrap;background:#f4f7fa;padding:14px;line-height:1.7}
</style>

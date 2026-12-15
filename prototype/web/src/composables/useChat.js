import {ref,computed,onMounted,onUnmounted,nextTick} from 'vue'
import {ElMessageBox,ElMessage} from 'element-plus'
import {api,post,report} from '../api/client'
import {ids} from '../api/contracts'
import {useEvents} from './useEvents'
import {useStore} from '../stores'
export function useChat(){
const store=useStore(),uid=store.user.id,key='last:'+uid
const current=ref(null),text=ref(''),selected=ref([]),mode=ref('stream'),messages=ref([]),panel=ref(),more=ref(),older=ref(),handoff=ref(),busy=ref(false),progress=ref(''),playing=ref(null)
const human=computed(()=>current.value?.active_handoff_id)
const generation=computed(()=>current.value?.active_generation_id)
let version=0,listVersion=0,timer,poll,request,reading=false,alive=true
const path=s=>'/sessions/'+s.id
const belongs=s=>alive&&s?.id===current.value?.id&&s?.revision===current.value?.revision
async function list(append=false){
const ticket=++listVersion
const r=await api('/sessions?limit=50'+(append?'&cursor='+more.value:''))
if(ticket!==listVersion||!alive)return
store.sessions=[...new Map([...(append?store.sessions:[]),...r.items].map(s=>[s.id,s])).values()]
more.value=r.next_cursor
}
async function bottom(){await nextTick();if(panel.value)panel.value.scrollTop=panel.value.scrollHeight}
async function history(s,prepend=false){
if(!belongs(s)||prepend&&(!older.value||reading))return
const ticket=version
if(prepend)reading=true
try{
const r=await api(path(s)+'/messages?order=desc&limit=30'+(prepend?'&cursor='+older.value:''))
if(!belongs(s)||version!==ticket)return
const box=panel.value,height=box.scrollHeight,follow=height-box.scrollTop-box.clientHeight<90
const rows=r.items.reverse()
const old=messages.value.filter(m=>!m.temp)
const merged=new Map(old.map(m=>[m.id,m]))
for(const m of rows)merged.set(m.id,m)
messages.value=[...merged.values()].sort((a,b)=>a.seq-b.seq)
if(prepend||!old.length||rows.length<30)older.value=r.next_cursor
await nextTick()
if(prepend)box.scrollTop+=box.scrollHeight-height
else if(follow||!old.length)bottom()
}finally{if(prepend)reading=false}
}
async function open(s){
version++;playing.value=null;progress.value='';handoff.value=null;older.value=null
current.value=s||null;store.drawer=false;text.value='';messages.value=[];selected.value=ids(s?.subjects)
sessionStorage[key]=s?.id||''
if(s)await sync()
}
async function sync(){
const s=current.value,ticket=++version
await list()
if(!s||ticket!==version||!belongs(s))return
const fresh=store.sessions.find(x=>x.id===s.id)
if(fresh&&fresh.revision!==s.revision)return open(fresh)
if(fresh)current.value=fresh
const h=human.value?await api('/handoffs/'+human.value):null
if(!belongs(s)||ticket!==version)return
handoff.value=h
if(!generation.value)progress.value=''
await history(s)
}
function schedule(){clearTimeout(timer);timer=setTimeout(()=>sync().catch(report),180)}
function receive({type,data:d}){
if(d.session_id!==current.value?.id)return
if(type==='session.cleared'){schedule();return}
if(d.revision!==current.value.revision)return
if(type==='message.delta'){
const p=playing.value
if(!p||p.id!==d.generation_id||p.mid!==d.message_id||p.seq>=d.seq)return
p.seq=d.seq;p.answer_kind=d.answer_kind;p.content+=d.delta
bottom()
}else if(type==='agent.status'&&generation.value===d.generation_id)progress.value='正在核对课程资料…'
else if(['message.completed','generation.cancelled','generation.failed','generation.handed_off','handoff.updated','teacher.message.created'].includes(type)){
if(d.generation_id===playing.value?.id&&playing.value){playing.value.done=true;return}
schedule()
}
}
const {restart,offline}=useEvents(uid,receive,sync)
let playback
function stream(g){
clearInterval(playback)
const p=playing.value= {id:g.generation_id,mode:g.mode,start:Date.now(),mid:g.assistant_message_id,seq:-1,content:'',shown:'',done:false}
restart(g.events_after)
playback=setInterval(()=>{
const v=playing.value
if(!v||v.id!==p.id){clearInterval(playback);return}
if(v.shown.length<v.content.length){v.shown=v.content.slice(0,v.shown.length+5);bottom()}
else if(v.done){playing.value=null;clearInterval(playback);schedule()}
},45)
}
async function ensure(title){
if(!current.value){
const s=await post('/sessions',{title:title.slice(0,60)||'教师答疑',subject_ids:selected.value})
if(!alive)return
current.value=s;sessionStorage[key]=s.id;store.sessions.unshift(s)
}
return current.value
}
async function send(retry){
const q=text.value.trim()
if(busy.value||generation.value||playing.value||(!q&&!retry))return
busy.value=true
try{
const s=await ensure(q)
if(!s)return
const scope=[...selected.value]
if(!human.value&&JSON.stringify(scope)!==JSON.stringify(ids(s.subjects))){
await api(path(s),'PATCH',{subject_ids:scope});s.subjects=scope
}
const body={expected_revision:s.revision}
if(human.value)await post(path(s)+'/messages',{...body,content:q})
else{
const url=retry?'/generations/'+retry+'/retry':path(s)+'/generations'
const data=retry?undefined:{...body,message:q,response_mode:mode.value,subject_ids:scope}
const sign=JSON.stringify([url,data])
if(request?.sign!==sign)request={sign,id:crypto.randomUUID()}
progress.value='正在提交问题…'
const g=await post(url,data,request.id)
request=null
sessionStorage['retry:'+g.assistant_message_id]=g.generation_id
if(!belongs(s))return
if(['queued','running','retry_wait'].includes(g.status)){
s.active_generation_id=g.generation_id
progress.value='正在查找课程资料…'
if(mode.value==='stream')stream(g)
}
}
if(belongs(s)){
if(!retry)text.value=''
if(playing.value){
if(!retry)messages.value.push({id:playing.value.mid+'-question',seq:Infinity,role:'user',content:q,status:'completed',temp:true})
bottom()
}else{await sync();bottom()}
}
}catch(e){progress.value='';schedule();throw e}finally{busy.value=false}
}
async function stop(){
const gid=playing.value?.id||generation.value
if(!gid)return
playing.value=null
const g=await post('/generations/'+gid+'/cancel')
if(g.status==='completed')ElMessage.info('已停止逐段展示，以下为完整答案')
await sync()
}
async function transfer(){
if(busy.value)return
busy.value=true
try{
const s=await ensure('教师答疑')
if(human.value)await post('/handoffs/'+human.value+'/cancel')
else await post(path(s)+'/handoffs',undefined,crypto.randomUUID())
playing.value=null;await sync();bottom()
}finally{busy.value=false}
}
async function remove(s,clear=false){
await ElMessageBox.confirm(clear?'清空此会话的全部消息？':'删除此会话及全部消息？','请确认',{confirmButtonText:'确认',cancelButtonText:'取消'})
if(clear)await post(path(s)+'/clear')
else await api(path(s),'DELETE')
if(belongs(s))await open()
await list()
if(clear)await open(store.sessions.find(x=>x.id===s.id))
}
onMounted(async()=>{
await list()
const last=store.sessions.find(x=>x.id===sessionStorage[key])
if(last)await open(last)
restart()
poll=setInterval(()=>{if(!document.hidden&&!busy.value&&(offline.value||generation.value||human.value)&&(!playing.value||offline.value||Date.now()-playing.value.start>15000)){playing.value=null;sync().catch(report)}},5000)
})
onUnmounted(()=>{alive=false;clearInterval(poll);clearInterval(playback);clearTimeout(timer)})
return {current,text,selected,mode,messages,panel,more,older,handoff,busy,progress,playing,human,generation,list,open,history,send,stop,transfer,remove,offline}
}

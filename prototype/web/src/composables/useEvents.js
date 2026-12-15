import {onUnmounted,ref} from 'vue'
import {base} from '../api/client'
export function frame(block){
const o={}
for(const line of block.split('\n')){
const i=line.indexOf(':')
if(i>0)o[line.slice(0,i)]=line.slice(i+1).trimStart()
}
if(o.id&&o.data)return {id:Number(o.id),type:o.event,data:JSON.parse(o.data)}
}
export function useEvents(user,receive,recover){
const key='cursor:'+user,offline=ref(false)
let controller,timer,cursor=Number(sessionStorage[key]||0),dead=false
function restart(n){
if(dead)return
clearTimeout(timer);controller?.abort()
if(n!=null)cursor=Number(n)
controller=new AbortController()
listen(controller.signal)
}
async function listen(signal){
try{
const r=await fetch(base+'/events?after='+cursor,{signal,headers:{'Last-Event-ID':String(cursor)}})
if(r.status===401){window.dispatchEvent(new Event('expired'));return}
if([410,422].includes(r.status)){offline.value=true;await recover();return}
if(!r.ok)throw Error()
offline.value=false
const reader=r.body.pipeThrough(new TextDecoderStream()).getReader()
let buffer=''
while(!signal.aborted){
const {done,value}=await reader.read()
if(done)break
buffer+=value
const parts=buffer.split('\n\n');buffer=parts.pop()
for(const block of parts){
const e=frame(block)
if(signal.aborted)return
if(e&&e.id>cursor){receive(e);cursor=e.id;sessionStorage[key]=cursor}
}
}
}catch{if(signal.aborted)return}
if(!signal.aborted){offline.value=true;timer=setTimeout(()=>{recover().catch(()=>{});restart()},3000)}
}
onUnmounted(()=>{dead=true;clearTimeout(timer);controller?.abort()})
return {restart,offline}
}

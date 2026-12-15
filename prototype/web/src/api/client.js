import {ElMessage} from 'element-plus'
import {check} from './contracts'
export const base='/api/v1'
let csrf=''
export function clearAuth(){csrf=''}
export function report(e){if(!['cancel','close','AbortError'].includes(e?.name||e))ElMessage.error({message:e.message||'操作失败',grouping:true})}
export async function api(path,method='GET',body,key){
const headers={}
if(method!=='GET')headers['X-CSRF-Token']=csrf
if(body!==undefined&&!(body instanceof FormData))headers['Content-Type']='application/json'
if(key)headers['Idempotency-Key']=key
let r
try{r=await fetch(base+path,{method,headers,body:body instanceof FormData?body:JSON.stringify(body),signal:AbortSignal.timeout(path.startsWith('/admin/users/import')?180000:25000)})}
catch{throw Error('连接中断，请检查网络并重试')}
if(r.status===204)return
const data=await r.json().catch(()=>null)
if(!r.ok){
if(r.status===401&&!['/me','/auth/sign-in'].includes(path))window.dispatchEvent(new Event('expired'))
const code=data?.error?.code
const friendly={CONFLICT:'数据冲突，请检查账号、学号或工号是否重复',INVALID_LOGIN:'账号或密码错误，或账号不可用',LOGIN_LIMIT:'尝试次数过多，请在五分钟后重试',INVALID_CURRENT_PASSWORD:'当前密码错误',INVALID_NEW_PASSWORD:'新密码至少 10 个字符，不能与账号或原密码相同',DUPLICATE_DOCUMENT:'该教材已上传，请查看原任务',VERSION_CHANGED:'教材版本已变化，请刷新目录',MILVUS_DISABLED:'当前未开启真实知识库',SUBJECT_DISABLED:'学科已停用，请重新选择',HANDOFF_NOT_FOUND:'该答疑已失效或被其他教师领取',REVISION_CONFLICT:'对话已更新，请刷新后重试'}
throw Object.assign(Error(friendly[code]||data?.error?.message||code||'请求失败 '+r.status),{status:r.status})}
if(data?.csrf_token)csrf=data.csrf_token
return check(path,data)}
export const post=(path,body,key)=>api(path,'POST',body,key)

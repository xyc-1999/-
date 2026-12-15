/** @typedef {{id:string,role:'student'|'teacher'|'admin',display_name:string,csrf_token:string}} Identity */
export function check(path,data){
if(!data||typeof data!=='object')throw Error('服务返回格式异常')
if(['/me','/auth/sign-in'].includes(path)&&(!data.csrf_token||!['student','teacher','admin'].includes(data.role)))throw Error('无法识别登录身份')
if(/^\/(subjects|sessions|handoffs)(\?|$)/.test(path)&&!data.id&&!Array.isArray(data.items))throw Error('列表格式异常')
return data}
export const labels={pending:'等待教师领取',assigned:'教师已接管',in_progress:'教师答疑中',resolved:'已解决',cancelled:'已取消',failed:'处理失败',completed:'已完成',queued:'排队中',retry_wait:'等待重试',running:'处理中',handed_off:'已转教师',draft:'草稿',published:'已发布',unpublished:'已下架',pending_review:'核对中',user:'学生',teacher:'教师',assistant:'AI 助手',system:'系统'}
export const ids=v=>Array.isArray(v)?v:JSON.parse(v||'[]')
export const time=t=>t?new Date(t).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'}):''

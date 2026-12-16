import test from 'node:test'
import assert from 'node:assert/strict'
import {chromium} from '@playwright/test'
const url='http://127.0.0.1:5173/'
test('本机演示环境：移动端、会话切换、教师接管和管理员统计', {timeout:100000}, async()=>{
const browser=await chromium.launch({channel:process.env.QA_BROWSER||'msedge'})
const sessions=[]
const errors=[]
async function pageFor(role){
 const p=await browser.newPage()
 p.setDefaultTimeout(12000)
 p.on('pageerror',e=>errors.push(e.name))
 assert.ok(process.env['QA_PASSWORD_'+role.toUpperCase()], '缺少测试账号密码环境变量 '+role)
 const login=await p.request.post(url+'api/v1/auth/sign-in',{data:{username:role,password:process.env['QA_PASSWORD_'+role.toUpperCase()]}})
 assert.equal(login.status(),200)
 await p.goto(url)
 await p.locator('.identity').waitFor()
 return p
}
let s
try{
 s=await pageFor('student2')
 await s.setViewportSize({width:375,height:812})
 await s.locator('.math').waitFor()
 assert.ok(await s.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 await s.getByLabel('历史会话').click()
 await s.getByLabel('关闭',{exact:true}).click()
 await s.locator('.math').click()
 await s.locator('textarea').press('Shift+Enter')
 assert.equal(await s.locator('article').count(),0)
 async function send(){
 const created=s.waitForResponse(r=>r.url().endsWith('/sessions')&&r.status()===201)
 await s.locator('.send').click()
 const id=(await (await created).json()).id
 sessions.push(id)
 }
 await send()
 await s.locator('article.assistant details').waitFor()
 await s.reload()
 await s.locator('article.assistant details').waitFor()
 console.log('PASS mobile, stream, citation and reload')
 await s.setViewportSize({width:1280,height:900})
 await s.locator('.new').click()
 await s.locator('.english').click()
 const question='请转接英语老师'
 await s.locator('textarea').fill(question)
 await s.locator('.mode select').selectOption('normal')
 await send()
 await s.locator('.notice').waitFor()
 const h=await s.evaluate(async id=>(await (await fetch('/api/v1/sessions')).json()).items.find(x=>x.id===id).active_handoff_id,sessions[1])
 assert.ok(h)
 const t=await pageFor('teacher')
 await t.locator('.task').filter({hasText:h.slice(-6)}).click()
 await t.getByText(question,{exact:true}).waitFor()
 await t.getByText('领取问题',{exact:true}).click()
 await t.locator('textarea').fill('请先找出句子中表示过去的时间词。')
 await t.getByText('发送回复',{exact:true}).click()
 await s.locator('article.teacher .bubble').waitFor()
 await t.getByText('标记解决',{exact:true}).click()
 await s.locator('.notice').waitFor({state:'hidden'})
 await s.locator('.session .title').filter({hasText:'判别式'}).first().click()
 await s.locator('article.assistant details').waitFor()
 assert.equal(await s.locator('article.teacher').count(),0)
 await s.locator('.session .title').filter({hasText:question}).click()
 await s.locator('article.teacher .bubble').waitFor()
 console.log('PASS handoff, reply, resolve and switching')
 const admin=await pageFor('admin')
 await admin.getByText(/生成失败.*次/).first().waitFor()
 await admin.locator('.el-table__row').first().waitFor()
 assert.deepEqual(errors,[])
 console.log('PASS admin')
}finally{
 try{for(const id of sessions){
 const me=await (await s.request.get(url+'api/v1/me')).json()
 const response=await s.request.delete(url+'api/v1/sessions/'+id,{headers:{'X-CSRF-Token':me.csrf_token}})
 assert.equal(response.status(),204)
 }}finally{await browser.close()}
}
})
test('网络重连、事件补取和清空中的迟到结果', {timeout:55000}, async()=>{
 const browser=await chromium.launch({channel:process.env.QA_BROWSER||'msedge'})
 const page=await browser.newPage()
 page.setDefaultTimeout(12000)
 let id
 try{
  const login=await page.request.post(url+'api/v1/auth/sign-in',{data:{username:'student2',password:process.env['QA_PASSWORD_'+'student2'.toUpperCase()]}})
  assert.equal(login.status(),200,'检查 QA_PASSWORD_STUDENT2 和登录状态')
  const headers={'X-CSRF-Token':(await login.json()).csrf_token}
  const root=url+'api/v1/sessions'
  const created=await page.request.post(root,{headers,data:{title:'断线测试-'+Date.now(),subject_ids:['math']}})
  id=(await created.json()).id
  const path=root+'/'+id
  const ask=async()=>await (await page.request.post(path+'/generations',{headers:{...headers,'Idempotency-Key':crypto.randomUUID()},data:{message:'如何理解一元二次方程的判别式？',expected_revision:1,response_mode:'stream'}})).json()
  const first=await ask()
  await page.addInitScript(({id,cursor})=>{
   sessionStorage['last:student2']=id
   sessionStorage['cursor:student2']=cursor
  },{id,cursor:first.events_after})
  let tries=0
  await page.route('**/events?after=*',r=>++tries===1?r.abort():r.continue())
  await page.goto(url)
  await page.locator('[role=alert]').first().waitFor()
  await page.locator('[role=alert]').first().waitFor({state:'hidden'})
  await page.locator('article.assistant details').waitFor()
  assert.ok(tries>=2)
  const second=await ask()
  assert.ok(second.generation_id)
  assert.equal((await page.request.post(path+'/clear',{headers})).status(),200)
  await page.locator('.welcome').waitFor()
  await page.waitForTimeout(1600)
  assert.equal(await page.locator('article').count(),0)
  assert.deepEqual((await (await page.request.get(path+'/messages')).json()).items,[])
  console.log('PASS reconnect, history, clear and revision')
 }finally{
  try{if(id){
   const me=await (await page.request.get(url+'api/v1/me')).json()
   await page.request.delete(url+'api/v1/sessions/'+id,{headers:{'X-CSRF-Token':me.csrf_token}})
  }}finally{await browser.close()}
 }
})
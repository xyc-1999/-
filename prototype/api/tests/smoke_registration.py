"""Run explicitly from the project root. Uses an isolated Compose project."""
from pathlib import Path
import subprocess
import uuid
import time
import httpx

def run(cmd):
    import httpx,io,secrets,uuid
    from openpyxl import load_workbook
    from argon2 import PasswordHasher
    name="qa"+uuid.uuid4().hex[:7]
    pwd=secrets.token_urlsafe(16)
    seed="from app.storage import engine,execute\nimport asyncio,sys\nasync def seed():\n async with engine.begin() as c:\n  await execute(c,\"INSERT INTO users(id,username,display_name,role,password_hash,must_change_password) VALUES(:u,:u,:u,'admin',:p,0)\",u=sys.argv[1],p=sys.stdin.read())\n await engine.dispose()\nasyncio.run(seed())"
    subprocess.run(cmd+['exec','-T','api','python','-c',seed,name],input=PasswordHasher().hash(pwd),text=True,check=True)
    url='http://127.0.0.1:18903/api/v1/'
    def client():
     return httpx.Client(base_url=url,trust_env=False,timeout=20)
    a=client()
    s=client()
    def call(c,m,path,expected=200,**kwargs):
     r=c.request(m,path,**kwargs)
     assert r.status_code==expected,(path,r.status_code,r.json().get('error',{}).get('code') if r.status_code<500 else 'server')
     return r.json()
    def login(c,u,p=pwd):
     c.headers['X-CSRF-Token']=call(c,'POST','auth/sign-in',json=dict(username=u,password=p))['csrf_token']
    login(a,name)
    def post(path,body=None):
     return call(a,'POST','admin/'+path,json=body)
    code=call(a,'POST','admin/invitations',201,json=dict(days=1,quota=1))['code']
    student=dict(username=name+'s',display_name='张同学',number=name,class_name='七一',password=pwd,invitation=code)
    call(s,'POST','auth/register/student',201,json=student)
    login(s,name+'s')
    u=call(s,'PATCH','me/profile',json={'class_name':'七二'})
    assert u['class_name']=='七二'
    call(s,'GET','admin/users',403)
    post('users/'+u['id']+'/disable')
    call(s,'GET','me',401)
    post('users/'+u['id']+'/enable')
    t=dict(username=name+'t',display_name='王老师',number=name,subjects=['math'],password=pwd)
    call(s,'POST','auth/register/teacher',201,json=t)
    r=next(x for x in call(a,'GET','admin/registrations')['items'] if x['username']==t['username'])
    post('registrations/'+r['request_id']+'/approve',{})
    login(s,t['username'])
    assert call(s,'GET','me/profile')['subjects']==['math']
    print('PASS student teacher review profile disable',flush=True)
    x=call(a,'POST','admin/users',201,json=dict(username=name+'m',display_name='李同学',role='student',number=name+'m'))
    post('users/'+x['id']+'/reset-password')
    call(a,'PATCH','admin/users/'+x['id'],json=dict(number=name+'m',display_name='李某',class_name='一班'))
    book=load_workbook(io.BytesIO(a.get('admin/users-template').content))
    book.active.append(['学生',name+'x','同学',name+'x','一班',''])
    book.active.append(['教师',name+'y','老师',name+'y','','数学,英语'])
    buf=io.BytesIO()
    book.save(buf)
    files={'file':('users.xlsx',buf.getvalue())}
    preview=call(a,'POST','admin/users/import',files=files)
    assert preview['token'],preview['items']
    assert len(call(a,'POST','admin/users/import',params={'confirm':preview['token']},files=files)['items'])==2
    assert not call(a,'POST','admin/users/import',files=files)['token']
    assert call(a,'GET','admin/user-logs')['items']
    print('PASS create edit reset Excel import duplicate logs')
    

if __name__=="__main__":
    project="eduqausers"+uuid.uuid4().hex[:10]
    path=Path(project+".yaml")
    cmd=["wsl","-d","Ubuntu-24.04","-u","root","--","docker","compose","-p",project,"-f",path.name]
    path.open("x",encoding="utf8").write(Path("compose.yaml").read_text(encoding="utf8").replace("8901:8900","18903:8900"))
    try:
        subprocess.run(cmd+["up","-d","--no-build","api"],check=True)
        for _ in range(40):
            try:
                if httpx.get("http://127.0.0.1:18903/api/v1/health/live",trust_env=False).is_success:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        run(cmd)
    finally:
        subprocess.run(cmd+["down","-v"],check=True)
        path.unlink()

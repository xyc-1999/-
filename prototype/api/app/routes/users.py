from typing import Literal
import secrets

from fastapi import APIRouter, UploadFile, Depends, Request, Response, Query
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from ..auth.password import hash_password, verify
from ..auth.session import identity
from ..services.domain import digest, fail
from ..storage import engine, execute, one, rows, uid, redis
from .admin import administrator
from .identity import Login, throttle

router = APIRouter()


class Person(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    display_name: str = Field(min_length=1, max_length=100)
    number: str = Field(default="", max_length=64)
    class_name: str = Field(default="", max_length=80)
    subjects: list[str] = Field(default_factory=list, max_length=50)


class NewUser(Person):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,64}$")


class Registration(NewUser):
    password: SecretStr = Field(min_length=10, max_length=128)
    invitation: str = Field(default="", max_length=100)


async def validate(c, data, role, existing=False):
    if role != "admin" and not data.number and not existing:
        fail(422,"请填写学号或工号")
    if role != "student" and data.class_name:
        fail(422,"仅学生可填写班级")
    if role == "teacher":
        if not data.subjects:
            fail(422,"请至少选择一个任教学科")
        active = await rows(c,"SELECT id FROM subjects WHERE enabled=1 FOR SHARE")
        if not set(data.subjects) <= {s["id"] for s in active}:
            fail(422,"任教学科不可用")
    elif data.subjects:
        fail(422,"仅教师可设置学科")


async def save_details(c, user, data, role):
    if role=="teacher":
        await execute(c,"DELETE FROM teacher_subjects WHERE teacher_id=:u",u=user)
        for subject in set(data.subjects):
            await execute(c,"INSERT INTO teacher_subjects VALUES(:u,:s)",u=user,s=subject)
    await execute(c,"DELETE FROM user_profiles WHERE user_id=:u",u=user)
    await execute(c,"INSERT INTO user_profiles VALUES(:u,:r,:n,:b)",
                  u=user,r=role,n=data.number or None,b=data.class_name)


async def create(c, data, role, encoded, pending=False, initial=False):
    await validate(c,data,role)
    user=uid()
    await execute(c,"""INSERT INTO users(id,username,display_name,role,password_hash,status,must_change_password)
        VALUES(:u,:name,:display,:r,:h,:s,:initial)""",u=user,name=data.username,display=data.display_name,
        r=role,h=encoded,s="disabled" if pending else "active",initial=initial)
    await save_details(c,user,data,role)
    return user


@router.get("/auth/subjects")
async def public_subjects():
    async with engine.connect() as c:
        return {"items":await rows(c,"SELECT id,name FROM subjects WHERE enabled=1 ORDER BY sort_order,id")}


@router.post("/auth/register/{role}",status_code=201)
async def register(role: Literal["student","teacher"], body: Registration, request: Request):
    if request.headers.get("sec-fetch-site")=="cross-site":
        fail(403,"CROSS_SITE")
    await throttle("register:"+body.username)
    password=body.password.get_secret_value()
    if len(password.strip())<10 or password==body.username:
        fail(422,"INVALID_NEW_PASSWORD")
    encoded=await hash_password(password)
    async with engine.begin() as c:
        if role=="student":
            result=await execute(c,"""UPDATE invitation_codes SET used=used+1 WHERE code_hash=:h
                AND revoked=0 AND used<quota AND expires_at>UTC_TIMESTAMP()""",h=digest(body.invitation))
            if result.rowcount!=1:
                fail(422,"邀请码无效、已过期或已用完")
        user=await create(c,body,role,encoded,pending=role=="teacher")
        await audit(c,user,"register",user)
        if role=="teacher":
            await execute(c,"INSERT INTO registration_requests(id,user_id) VALUES(:id,:u)",id=uid(),u=user)
    return {"status":"pending" if role=="teacher" else "active"}


@router.post("/auth/registration-status")
async def registration_status(body: Login):
    await throttle("status:"+body.username)
    async with engine.connect() as c:
        row=await one(c,"""SELECT u.password_hash,u.status,r.decision,r.reason FROM users u
            LEFT JOIN registration_requests r ON r.user_id=u.id WHERE u.username=:n""",n=body.username.strip())
    if not await verify(row and row["password_hash"],body.password.get_secret_value()):
        fail(400,"INVALID_LOGIN")
    return {"status":row["decision"] if row["decision"] in ("pending","rejected") else row["status"],
            "reason":row["reason"]}

management=APIRouter(prefix="/admin",dependencies=[Depends(administrator)])


class Managed(NewUser):
    role: Literal["student","teacher","admin"]


USER_SQL="""SELECT u.id,u.username,u.display_name,u.role,u.last_login_at,
    COALESCE(p.school_number,'') AS number,COALESCE(p.class_name,'') AS class_name,
    CASE WHEN r.decision IN ('pending','rejected') THEN r.decision ELSE u.status END AS status
    FROM users u LEFT JOIN user_profiles p ON p.user_id=u.id
    LEFT JOIN registration_requests r ON r.user_id=u.id """


async def details(c,user):
    row=await one(c,USER_SQL+" WHERE u.id=:u",u=user)
    if not row:
        fail(404,"账号不存在")
    row["subjects"]=[s["subject_id"] for s in await rows(c,
        "SELECT subject_id FROM teacher_subjects WHERE teacher_id=:u",u=user)]
    return row


@management.get("/users")
async def listing(q:str="",role:str="",status:str="",offset:int=Query(0,ge=0)):
    async with engine.connect() as c:
        items=await rows(c,"SELECT * FROM ("+USER_SQL+""") t WHERE (:r='' OR role=:r)
            AND (:s='' OR status=:s) AND (username LIKE :q OR display_name LIKE :q OR number LIKE :q)
            ORDER BY username LIMIT 21 OFFSET :o""",r=role,s=status,q="%"+q.strip()+"%",o=offset)
        return {"items":items[:20],"more":len(items)>20}


@management.get("/users/{user}")
async def get_user(user:str):
    async with engine.connect() as c:
        return await details(c,user)


@management.post("/users",status_code=201)
async def add(body:Managed,response:Response,actor:str=Depends(administrator)):
    password=secrets.token_urlsafe(15)
    encoded=await hash_password(password)
    async with engine.begin() as c:
        user=await create(c,body,body.role,encoded,initial=True)
        await audit(c,actor,"create",user)
    response.headers["Cache-Control"]="no-store"
    return {"id":user,"initial_password":password}


async def lock_user(c,user):
    if not await one(c,"SELECT id FROM users WHERE id=:u FOR UPDATE",u=user):
        fail(404,"账号不存在")
    row=await details(c,user)
    if row["status"] in ("pending","rejected"):
        fail(409,"请在注册审核中处理该申请")
    return row


@management.patch("/users/{user}")
async def edit(user:str,body:Person,actor:str=Depends(administrator)):
    async with engine.begin() as c:
        old=await lock_user(c,user)
        await validate(c,body,old["role"],existing=not old["number"])
        await execute(c,"UPDATE users SET display_name=:n WHERE id=:u",n=body.display_name,u=user)
        await save_details(c,user,body,old["role"])
        await audit(c,actor,"edit",user)
    return {"id":user}


@management.post("/users/{user}/{action}")
async def manage(user:str,action:Literal["disable","enable","reset-password"],response:Response,
                 actor:str=Depends(administrator)):
    if user==actor:
        fail(409,"请在个人菜单修改自己的密码，不能停用本人账号")
    result={"id":user}
    async with engine.begin() as c:
        await lock_user(c,user)
        if action=="reset-password":
            password=secrets.token_urlsafe(15)
            await execute(c,"UPDATE users SET password_hash=:h,must_change_password=1 WHERE id=:u",
                          h=await hash_password(password),u=user)
            result["initial_password"]=password
        else:
            await execute(c,"UPDATE users SET status=:s WHERE id=:u",u=user,
                          s="active" if action=="enable" else "disabled")
        await audit(c,actor,action,user)
        if action!="enable":
            await execute(c,"DELETE FROM account_sessions WHERE user_id=:u",u=user)
    response.headers["Cache-Control"]="no-store"
    return result


class Review(BaseModel):
    reason: str = Field(default="",max_length=300)


@management.get("/registrations")
async def requests(offset:int=Query(0,ge=0)):
    async with engine.connect() as c:
        pending=await rows(c,"""SELECT id,user_id FROM registration_requests WHERE decision='pending'
            ORDER BY created_at LIMIT 21 OFFSET :o""",o=offset)
        return {"items":[{**await details(c,r["user_id"]),"request_id":r["id"]} for r in pending[:20]],
                "more":len(pending)>20}


@management.post("/registrations/{rid}/{decision}")
async def review(rid:str,decision:Literal["approve","reject"],body:Review,actor:str=Depends(administrator)):
    approved=decision=="approve"
    if not approved and not body.reason.strip():
        fail(422,"请填写驳回原因")
    async with engine.begin() as c:
        r=await one(c,"SELECT user_id FROM registration_requests WHERE id=:r AND decision='pending' FOR UPDATE",r=rid)
        if not r:
            fail(409,"该申请已处理")
        user=r["user_id"]
        await audit(c,actor,decision,user)
        state="approved" if approved else "rejected"
        await execute(c,"""UPDATE registration_requests SET decision=:s,reason=:m,reviewed_at=UTC_TIMESTAMP(),reviewer=:a
            WHERE id=:r""",s=state,m=body.reason.strip() if not approved else "",a=actor,r=rid)
        if approved:
            info=await details(c,user)
            await validate(c,Person(display_name=info["display_name"],number=info["number"],subjects=info["subjects"]),"teacher")
            await execute(c,"UPDATE users SET status='active' WHERE id=:u AND role='teacher'",u=user)
    return {"status":state}


class Invitation(BaseModel):
    quota:int=Field(ge=1,le=10000)
    days:int=Field(ge=1,le=365)


@management.post("/invitations",status_code=201)
async def issue(body:Invitation,response:Response,actor:str=Depends(administrator)):
    code=secrets.token_hex(8)
    key=uid()
    async with engine.begin() as c:
        await execute(c,"""INSERT INTO invitation_codes(id,code_hash,quota,expires_at,issuer)
            VALUES(:id,:h,:q,TIMESTAMPADD(DAY,:d,UTC_TIMESTAMP()),:a)""",id=key,h=digest(code),
                      q=body.quota,d=body.days,a=actor)
        await audit(c,actor,"issue",key)
    response.headers["Cache-Control"]="no-store"
    return {"id":key,"code":code}


@management.get("/invitations")
async def codes(offset:int=Query(0,ge=0)):
    async with engine.connect() as c:
        data=await rows(c,"""SELECT id,quota,used,expires_at,
            (revoked=0 AND expires_at>UTC_TIMESTAMP() AND used<quota) usable FROM invitation_codes
            ORDER BY created_at DESC LIMIT 21 OFFSET :o""",o=offset)
        return {"items":data[:20],"more":len(data)>20}


@management.post("/invitations/{key}/revoke")
async def revoke(key:str,actor:str=Depends(administrator)):
    async with engine.begin() as c:
        res=await execute(c,"UPDATE invitation_codes SET revoked=1 WHERE id=:id AND revoked=0",id=key)
        if not res.rowcount:
            fail(409,"邀请码已失效")
        await audit(c,actor,"revoke",key)
    return {"revoked":True}


@router.get("/me/profile")
async def personal(actor:dict=Depends(identity)):
    async with engine.connect() as c:
        return await details(c,actor["id"])


class ClassInfo(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    class_name:str=Field(max_length=80)


@router.patch("/me/profile")
async def set_class(body:ClassInfo,actor:dict=Depends(identity)):
    if actor["role"]!="student":
        fail(403,"FORBIDDEN")
    async with engine.begin() as c:
        await execute(c,"""INSERT INTO user_profiles(user_id,kind,class_name) VALUES(:u,'student',:b)
            ON DUPLICATE KEY UPDATE class_name=:b""",u=actor["id"],b=body.class_name)
        await audit(c,actor["id"],"profile",actor["id"])
        return await details(c,actor["id"])


async def audit(c, actor, action, target):
    await execute(c,"INSERT INTO user_operation_logs(actor,action,target) VALUES(:a,:s,:u)",
                  a=actor,s=action,u=target)


@management.get("/user-logs")
async def logs(offset:int=Query(0,ge=0)):
    async with engine.connect() as c:
        items=await rows(c,"""SELECT l.id,l.created_at,l.action,COALESCE(u.username,l.actor) operator_name,
            COALESCE(t.username,l.target) target_name FROM user_operation_logs l
            LEFT JOIN users u ON u.id=l.actor LEFT JOIN users t ON t.id=l.target
            ORDER BY l.id DESC LIMIT 31 OFFSET :o""",o=offset)
        return {"items":items[:30],"more":len(items)>30}


HEADERS=["角色","登录账号","姓名","学号或工号","班级","任教学科"]


@management.get("/users-template")
async def template():
    from openpyxl import Workbook
    from io import BytesIO
    book=Workbook()
    sheet=book.active
    sheet.title="用户"
    sheet.append(HEADERS)
    sheet.freeze_panes="A2"
    for col in "ABCDEF":
        sheet.column_dimensions[col].width=22
        sheet.column_dimensions[col].number_format="@"
    out=BytesIO()
    book.save(out)
    return Response(out.getvalue(),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":"attachment; filename=users.xlsx"})


def spreadsheet(raw):
    from io import BytesIO
    from zipfile import ZipFile
    from openpyxl import load_workbook
    with ZipFile(BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist())>16*1024**2:
            raise ValueError()
    book=load_workbook(BytesIO(raw),read_only=True,keep_links=False)
    try:
        sheet=book.active
        if len(book.sheetnames)!=1 or (sheet.max_column or 0)>6:
            raise ValueError()
        data=[]
        for i,row in enumerate(sheet.iter_rows(max_col=6,max_row=102),1):
            if any(cell.data_type=="f" for cell in row):
                raise ValueError()
            values=[str(cell.value).strip() if cell.value is not None else "" for cell in row]
            if i==1 and values!=HEADERS:
                raise ValueError()
            if i>1 and any(values):
                data.append((i,values))
        if not data or len(data)>100 or (sheet.max_row or 0)>101:
            raise ValueError()
        return data
    finally:
        book.close()


@management.post("/users/import")
async def import_users(file:UploadFile,response:Response,confirm:str="",actor:str=Depends(administrator)):
    import asyncio
    from fastapi import HTTPException
    from pydantic import ValidationError
    import json
    raw=await file.read(2*1024**2+1)
    if len(raw)>2*1024**2:
        fail(413,"文件不能超过 2 MB")
    try:
        records=await asyncio.to_thread(spreadsheet,raw)
    except Exception:
        fail(422,"请使用单页 xlsx 模板，填写 1–100 行，不含公式")
    seen=set()
    numbers=set()
    preview=[]
    valid=[]
    async with engine.connect() as c:
        subjects=await rows(c,"SELECT id,name FROM subjects WHERE enabled=1")
        mapping={s["name"]:s["id"] for s in subjects}
        for line,(role,name,display,no,cls,courses) in records:
            error=""
            try:
                ids=[mapping[s.strip()] for s in courses.replace("，",",").split(",") if s.strip()]
                kind={"学生":"student","教师":"teacher"}[role]
                data=Managed(role=kind,username=name,display_name=display,number=no,class_name=cls,subjects=ids)
                await validate(c,data,kind)
                if name in seen or await one(c,"SELECT id FROM users WHERE username=:n",n=name):
                    error="账号重复"
                if (kind,no.casefold()) in numbers or await one(c,
                    "SELECT user_id FROM user_profiles WHERE kind=:k AND school_number=:n",k=kind,n=no):
                    error="学号或工号重复"
                seen.add(name)
                numbers.add((kind,no.casefold()))
                valid.append(data)
            except (ValidationError,KeyError):
                error="角色、账号、姓名或学科不符合要求"
            except HTTPException as exc:
                error=exc.detail
            preview.append(dict(line=line,username=name,display=display,role=role,number=no,
                                class_name=cls,subjects=courses,error=error))
    token=digest(actor+json.dumps([p.model_dump() for p in valid],sort_keys=True))
    errors=any(row["error"] for row in preview)
    if not confirm:
        if not errors:
            await redis.set("qa:import:"+token,actor,ex=600)
        return {"items":preview,"token":None if errors else token}
    if errors or token!=confirm or not await redis.getdel("qa:import:"+token):
        fail(409,"预览已变化或过期，请重新预览")
    result=[]
    for data in valid:
        password=secrets.token_urlsafe(15)
        result.append(dict(username=data.username,initial_password=password))
    hashes=[await hash_password(x["initial_password"]) for x in result]
    async with engine.begin() as c:
        for data,h in zip(valid,hashes,strict=True):
            user=await create(c,data,data.role,h,initial=True)
            await audit(c,actor,"import",user)
    response.headers["Cache-Control"]="no-store"
    return {"items":result}

router.include_router(management)

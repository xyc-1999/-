"""本地真实联测。生成测试资料，最后下架。"""
from smoke_backend import check,signin
import time,uuid,io
from reportlab.pdfgen.canvas import Canvas


def run():
    admin=signin('admin')
    user=signin('student2')
    base='admin/knowledge/'
    def upload(filename,body,doc=None):
        data=dict(title="联测样章 · 几何",subject_id="math",grade="七年级",edition="测试版")
        if doc:
            data['document_id']=doc
        r=check(admin.post(base+'documents',data=data,files={'file':(filename,body)}),202)
        for _ in range(100):
            j=check(admin.get(base+'jobs/'+r['job_id']))
            if j['status'] not in ('queued','running'):
                print(filename,j['status'],j['last_error_code'],j['chunk_count'],flush=True)
                return j
            time.sleep(1)
        raise TimeoutError()

    def ask(expected):
        path='sessions/'+check(user.post('sessions'),201)['id']
        try:
            g=check(user.post(path+'/generations',json=dict(message="请严格依据教材回答，三角形的面积公式是什么？",expected_revision=1,
                response_mode='stream',subject_ids=['math']),headers={'Idempotency-Key':uuid.uuid4().hex}),202)
            for _ in range(75):
                g=check(user.get('generations/'+g['generation_id']))
                if g['status'] not in ('queued','running','retry_wait'):
                    break
                time.sleep(1)
            m=next(x for x in check(user.get(path+'/messages'))['items'] if x['id']==g['assistant_message_id'])
            print(g['status'],g['reason_code'],bool(m['citations']),flush=True)
            if expected:
                assert g['status']=='completed' and m['citations'][0]['version']==expected
            else:
                assert g['status']=='handed_off' and not g['answer'] and g['reason_code']=='no_matching_knowledge'
        finally:
            user.delete(path)

    check(user.get(base+'documents'),403)
    tag=uuid.uuid4().hex[:8]
    pdf=io.BytesIO()
    c=Canvas(pdf)
    for line in ['Example 1. Find the area of a triangle.', 'Solution: Area = base x height / 2.']:
        c.drawString(45,700,line+' '+tag)
        c.showPage()
    c.save()
    p=upload('test.pdf',pdf.getvalue())
    assert p['status']=='index_ready' and p['chunks'][0]['end_page']==2
    j=upload('sample.md',('# 三角形'+tag+'\n三角形的面积等于底乘以对应的高再除以二。\n$$\nS=bh/2\n$$').encode())
    assert j['status']=='index_ready'
    path=base+'documents/'+j['document_id']
    params={'job_id':j['job_id']}
    ask(None)
    check(admin.post(path+'/publish',params=params))
    try:
        ask(j['job_id'])
        bad=upload('empty.txt',b'   ',j['document_id'])
        assert bad['status']=='failed' and bad['active']==j['job_id']
        check(admin.post(path+'/publish',params={'job_id':bad['job_id']}),409)
    finally:
        check(admin.post(path+'/unpublish',params=params))
    ask(None)
    check(admin.post(path+'/rollback',params=dict(job_id=j['job_id'],revision=2)))
    check(admin.post(path+'/unpublish',params=params))


if __name__=='__main__':
    run()

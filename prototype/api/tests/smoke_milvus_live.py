"""手动联测，使用本机 Milvus 临时集合和固定样例。"""
import asyncio,uuid,httpx,json
import smoke_siliconflow as s
from pymilvus import MilvusClient

if __name__ == "__main__":
    e=s.dotenv_values(s.root / '.env')
    k=e.get('SILICONFLOW_API_KEY') or e['MODEL_API_KEY']
    headers={'Authorization':'Bearer '+k}
    base='https://api.siliconflow.cn/v1/'
    tool={'type':'function','function':{'name':'retrieve','description':'检索教材','parameters':{'type':'object','properties':{'query':{'type':'string'}},'required':['query']}}}
    r=httpx.post(base+'chat/completions',headers=headers,json={'model':'Qwen/Qwen2.5-7B-Instruct','messages':[{'role':'user','content':'请调用retrieve检索一元二次方程判别式'}],'tools':[tool],'temperature':0,'max_tokens':120},timeout=20)
    calls=r.json().get('choices',[{'message':{}}])[0]['message'].get('tool_calls') or []
    assert (calls and calls[0]['function']['name']=='retrieve' and json.loads(calls[0]['function']['arguments']).get('query'))
    c=MilvusClient(uri='http://127.0.0.1:19530',timeout=10)
    name='edu_agent_'+uuid.uuid4().hex
    def vectors(items):
     r=httpx.post(base+'embeddings',headers=headers,json={'model':e['EMBEDDING_MODEL'],'input':items,'dimensions':1024},timeout=20)
     r.raise_for_status()
     return [x['embedding'] for x in sorted(r.json()['data'],key=lambda x:x['index'])]
    class Search(s.MockRetrieval):
     async def search(self,query,scope):
      hits=c.search(collection_name=name,data=await asyncio.to_thread(vectors,[query]),limit=1,timeout=8)[0]
      return [s.SAMPLE] if hits and hits[0]['id']==1 and 'math' in scope else []

    c.create_collection(collection_name=name,dimension=1024,metric_type='COSINE',consistency_level='Strong')
    try:
     c.insert(collection_name=name,data=[{'id':1,'vector':vectors([s.SAMPLE.text])[0]}])
     asyncio.run(s.run(Search(), 'insufficient_evidence'))
    finally:
     c.drop_collection(collection_name=name)
     print('cleaned',not c.has_collection(collection_name=name))
     c.close()
"""Host-gated, fixed local MCP self-healing gate companion."""
import argparse,json,sys
from supervisor import PLAN,run
from gate import verify
TOOLS=[{'name':'self_heal_plan','description':'Read the fixed single-submit recovery plan','inputSchema':{'type':'object','properties':{},'additionalProperties':False}},{'name':'self_heal_gate','description':'Execute fixed synthetic local experiment and return evidence; requires host approval, once per session','inputSchema':{'type':'object','properties':{},'additionalProperties':False}}]
class Session:
 def __init__(self,binary=None,allow=False):self.binary=binary;self.allow=allow;self.initialized=False;self.used=False
 def handle(self,x):
  if not isinstance(x,dict) or x.get('jsonrpc')!='2.0':return {'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Invalid Request'}}
  if 'id' not in x:return None
  base={'jsonrpc':'2.0','id':x['id']};method=x.get('method');p=x.get('params',{})
  def ok(r):return {**base,'result':r}
  def err(code,msg):return {**base,'error':{'code':code,'message':msg}}
  if not isinstance(p,dict):return err(-32602,'Invalid params')
  if method=='initialize':self.initialized=True;return ok({'protocolVersion':'2025-11-25','capabilities':{'tools':{'listChanged':False}},'serverInfo':{'name':'aws-emulator-self-heal-lab','version':'0.1.0'}})
  if method=='ping':return ok({})
  if not self.initialized:return err(-32002,'Initialize first')
  if method=='tools/list':return ok({'tools':TOOLS})
  if method!='tools/call':return err(-32601,'Method not found')
  if p.get('arguments',{})!={}:return err(-32602,'No caller arguments accepted')
  name=p.get('name');bad=False
  if name=='self_heal_plan':result=PLAN
  elif name=='self_heal_gate':
   if not self.allow or not self.binary:return err(-32003,'Host approval required')
   if self.used:return err(-32004,'One run per session')
   self.used=True
   r=None
   try:r=run(self.binary);result={'gate':verify(r),'report':r}
   except Exception as e:
    result={'gate':{'decision':'HOLD','deploymentAuthorized':False,'error':str(e)[:500]}}
    if r is not None:result['report']=r
    bad=True
  else:return err(-32602,'Unknown tool')
  return ok({'content':[{'type':'text','text':json.dumps(result,separators=(',',':'))}],'structuredContent':result,'isError':bad})
def main():
 p=argparse.ArgumentParser();p.add_argument('--engine');p.add_argument('--allow-local-run',action='store_true');a=p.parse_args();s=Session(a.engine,a.allow_local_run)
 for line in sys.stdin:
  try:
   if len(line)>65536:raise ValueError()
   r=s.handle(json.loads(line))
  except Exception:r={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}}
  if r is not None:print(json.dumps(r,separators=(',',':')),flush=True)
if __name__=='__main__':main()

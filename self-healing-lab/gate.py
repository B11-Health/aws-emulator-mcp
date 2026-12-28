"""Repeatable fixed-contract gate. Report-only validation is structural, not execution attestation."""
import hashlib,json,pathlib,re,sys
from supervisor import BINARY_SHA,VERSION,SOURCE,PLAN,digest,run
ROOT=pathlib.Path(__file__).resolve().parent
EXPECTED={
 'synthetic account authenticated':'000000000000','table initially absent':False,'queue initially absent':False,'queue endpoint exact loopback':True,
 'one caller submission':1,'order persisted':'{"amount":"25","eventId":"order-01"}','outbox persisted atomically':'PENDING','no queue event before recovery':0,
 'first crashed dispatcher retained claim':'CLAIMED','first lease epoch':1,'unexpired lease is not stolen':'idle','no event after crash before send':0,
 'expired lease reclaimed':2,'send crash leaves claimed outbox':'CLAIMED','first actual queue event observed':1,'stale first owner fenced by newer epoch':'ConditionalCheckFailedException','new owner remains intact':True,
 'four processes observed the recoverable row concurrently':4,'only one concurrent claimant sent':1,'other three conditional claims rejected':3,'third lease epoch':3,'outbox recovered to sent':'SENT','stale second owner cannot finalize':'ConditionalCheckFailedException','two distinct physical messages observed':2,
 'business effect committed before consumer crash':1,'dedup ledger persisted atomically':'{"amount":"25","eventId":"order-01"}','restarted consumer acknowledged first delivery':'acknowledged','restarted consumer acknowledged duplicate delivery':'acknowledged','business fulfillment effect exactly one in test':1,'queue drained observation one':0,'queue drained observation two':0,'future dispatcher sees no unfinished work':'idle','caller never retried':1,
 'four expected durable records':['effect#order-01','ledger#order-01','order#order-01','outbox#order-01']}
TRACE=[('intake','after-intake',73,None),('dispatch','after-claim',73,None),('dispatch','none',0,None),('dispatch','after-send',73,None)]+[('dispatch','none',0,'concurrent-claim')]*4+[('consume','after-effect',73,None),('consume','none',0,None),('consume','none',0,None),('dispatch','none',0,None)]
def require(ok,why):
 if not ok:raise ValueError(why)
def verify(r):
 require(r.get('schema')==1 and r.get('contract')=='single-submission-self-heal-v1' and r.get('status')=='PASS','incomplete or failed run')
 require(r.get('engine')==VERSION and r.get('binarySha256')==BINARY_SHA,'engine identity mismatch')
 require(r.get('sdk')=={'boto3':'1.44.20','botocore':'1.44.23'},'SDK mismatch')
 require(r.get('plan')==PLAN,'wrong contract plan');require(r.get('callerSubmissions')==1 and type(r.get('callerSubmissions')) is int,'caller retry hidden')
 require(re.fullmatch('[a-f0-9]{16}',r.get('runId','')) is not None,'invalid run ID')
 require(all(r.get(k) is True for k in ('accountVerified','engineStopped','allWorkersStopped','isolatedHomeRemoved')),'containment not verified')
 require(r.get('sourceSha256')=={n:digest(ROOT/n) for n in SOURCE},'source bytes mismatch')
 checks=r.get('checks',[]);require([x.get('name') for x in checks]==list(EXPECTED),'missing/reordered/duplicate checks')
 for x in checks:
  v=EXPECTED[x['name']];require(x.get('pass') is True and type(x.get('expected')) is type(v) and type(x.get('observed')) is type(v) and x['expected']==v and x['observed']==v,'inconsistent evidence: '+x['name'])
 trace=r.get('workerTrace',[]);require([(x.get('action'),x.get('point'),x.get('exit'),x.get('group')) for x in trace]==TRACE,'worker trace mismatch');require(all(x.get('expectedExit')==x.get('exit') for x in trace),'unexpected exit')
 require(trace[0].get('result') is None and all(x.get('result') is None for x in trace if x['exit']==73),'crash falsely reported completed')
 concurrent=[x.get('result',{}).get('outcome') for x in trace if x['group']=='concurrent-claim'];require(sorted(concurrent)==['contended','contended','contended','sent'],'concurrency outcome mismatch')
 require(r.get('cleanup')==[{'resource':'queue','absent':True},{'resource':'table','absent':True}],'cleanup mismatch')
 return {'decision':'ELIGIBLE_LOCAL_CONTRACT','executionAttested':False,'deploymentAuthorized':False,'runId':r['runId'],'checks':len(EXPECTED),'callerSubmissions':1,'workerCrashExits':4,'concurrentDispatchers':4,'successfulConcurrentClaims':1,'physicalMessagesObserved':2,'durableBusinessEffects':1,'cleanupChecks':2,'scope':'fixed synthetic local contract; structurally matched observations only'}
def main():
 if len(sys.argv)!=3 or sys.argv[1] not in ('run','verify'):raise ValueError('usage gate.py run EXACT_BINARY | gate.py verify REPORT.json')
 if sys.argv[1]=='run':
  r=run(sys.argv[2])
  try:v=verify(r)
  except Exception as e:print(json.dumps({'gate':{'decision':'HOLD','deploymentAuthorized':False,'error':str(e)[:500]},'report':r},indent=2));sys.exit(1)
  print(json.dumps({'gate':v,'report':r},indent=2))
 else:
  p=pathlib.Path(sys.argv[2]);require(p.stat().st_size<=100_000,'oversize report');v=verify(json.loads(p.read_text()));print(json.dumps(v,indent=2))
if __name__=='__main__':
 try:main()
 except Exception as e:print(json.dumps({'decision':'HOLD','deploymentAuthorized':False,'error':str(e)[:500]}));sys.exit(1)

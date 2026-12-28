"""Local-only crash/restart supervisor; all recovery dispatch workers receive only a namespace."""
import datetime,hashlib,json,os,pathlib,secrets,shutil,subprocess,sys,tempfile,time,urllib.parse
import boto3,botocore
from botocore.exceptions import ClientError
from prior_app import clients,get,order_body
from worker import finalize,now_ms
ROOT=pathlib.Path(__file__).resolve().parent
VERSION='Version: 1.0.1413\nRelease date: 2026.12.27\nCommit: 47cd440f2852ade117ac2b7ea026572c55edcd26'
BINARY_SHA='6b6eeaa57d768cf00e6ca67a57562b63d5369eda7b37684ea621c96ceba43507'
SOURCE=('worker.py','supervisor.py','prior_app.py')
PLAN={'name':'self-healing-order','callerSubmissions':1,'recoveryInputs':'namespace only; scan discovers pending/expired outbox','faultPoints':['after-intake','after-claim','after-send','after-effect'],'concurrentDispatchers':4,'invariant':'one durable fulfillment effect; duplicate delivery permitted','scope':'fixed synthetic local contract; not deployment authority'}
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def run(binary):
 if not __debug__:raise RuntimeError('optimized interpreter forbidden')
 binary=pathlib.Path(binary).resolve();assert digest(binary)==BINARY_SHA,'unapproved binary';assert subprocess.check_output([binary,'-v'],text=True,timeout=5).strip()==VERSION,'wrong version'
 runid=secrets.token_hex(8);home=pathlib.Path(tempfile.mkdtemp(prefix='selfheal-'+runid+'-'));os.chmod(home,0o700);ns='selfheal-'+secrets.token_hex(6)
 env={k:v for k,v in os.environ.items() if not k.startswith(('AWS_','LAB_')) and k.lower() not in ('http_proxy','https_proxy','all_proxy')};env.update(HOME=str(home),LAB_HOME=str(home),EMULATOR_TELEMETRY='off',AWS_EC2_METADATA_DISABLED='true',NO_PROXY='127.0.0.1,localhost')
 old=os.environ.copy();os.environ.clear();os.environ.update(env)
 rep={'schema':1,'contract':'single-submission-self-heal-v1','plan':PLAN,'runId':runid,'recordedUtc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'engine':VERSION,'binarySha256':BINARY_SHA,'sdk':{'boto3':boto3.__version__,'botocore':botocore.__version__},'sourceSha256':{f:digest(ROOT/f) for f in SOURCE},'checks':[],'workerTrace':[],'cleanup':[],'status':'HOLD','engineStopped':False,'isolatedHomeRemoved':False,'callerSubmissions':0}
 p=None;children=[];made_table=made_queue=False;log=home/'engine.log'
 def check(name,actual,expected):
  passed=type(actual)==type(expected) and actual==expected;rep['checks'].append({'name':name,'observed':actual,'expected':expected,'pass':passed});assert passed,name
 def child(action,point='none',barrier=None):
  e=env.copy()
  if barrier:e['LAB_BARRIER']=str(barrier)
  proc=subprocess.Popen([sys.executable,'-B',str(ROOT/'worker.py'),action,ns,point],env=e,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True);children.append(proc)
  if action=='intake':rep['callerSubmissions']+=1
  return proc
 def result(proc,action,point,expected,group=None):
  out,err=proc.communicate(timeout=20);data=json.loads(out.strip()) if out.strip() else None;entry={'action':action,'point':point,'exit':proc.returncode,'expectedExit':expected,'result':data,'group':group};rep['workerTrace'].append(entry)
  assert proc.returncode==expected,f'{action} {point} unexpectedly exited {proc.returncode}: {err[-400:]}'
  return data
 def worker(action,point='none',expected=0):return result(child(action,point),action,point,expected)
 try:
  with log.open('w') as l:p=subprocess.Popen([binary,'-b','127.0.0.1','-p','0','-t','off','--idle-timeout','180'],env=env,stdout=l,stderr=subprocess.STDOUT)
  endpoint=None
  for _ in range(160):
   assert p.poll() is None,'engine startup failed'
   for line in log.read_text().splitlines():
    try:f=json.loads(line).get('fields',{})
    except ValueError:continue
    if f.get('endpoint_url'):endpoint=f['endpoint_url'];break
   if endpoint:break
   time.sleep(.1)
  assert endpoint;u=urllib.parse.urlsplit(endpoint);assert u.scheme=='https' and u.hostname=='127.0.0.1' and u.port
  env['LAB_ENDPOINT']=endpoint;os.environ['LAB_ENDPOINT']=endpoint;c=clients();ddb,sqs=c['dynamodb'],c['sqs'];check('synthetic account authenticated',c['sts'].get_caller_identity()['Account'],'000000000000');rep['accountVerified']=True
  q=endpoint+'/000000000000/'+ns;check('table initially absent',ns in ddb.list_tables()['TableNames'],False);check('queue initially absent',bool(sqs.list_queues(QueueNamePrefix=ns).get('QueueUrls')),False)
  ddb.create_table(TableName=ns,AttributeDefinitions=[{'AttributeName':'pk','AttributeType':'S'}],KeySchema=[{'AttributeName':'pk','KeyType':'HASH'}],BillingMode='PAY_PER_REQUEST');made_table=True;ddb.get_waiter('table_exists').wait(TableName=ns,WaiterConfig={'Delay':1,'MaxAttempts':10})
  ret=sqs.create_queue(QueueName=ns)['QueueUrl'];made_queue=True;check('queue endpoint exact loopback',ret==q,True)
  def item(prefix):return get(ddb,ns,prefix+'#order-01')
  def state():return item('outbox')['state']['S']
  def epoch():return int(item('outbox')['epoch']['N'])
  def effect():return int((item('effect') or {'applied':{'N':'0'}})['applied']['N'])
  def messages():return sqs.receive_message(QueueUrl=q,MaxNumberOfMessages=10,VisibilityTimeout=0,WaitTimeSeconds=1).get('Messages',[])
  def distinct():
   ids=set()
   for _ in range(3):
    for m in messages():assert m['Body']==order_body('order-01','25');ids.add(m['MessageId'])
   return len(ids)
  def expire(lease):
   wait=max(0,(int(lease['leaseUntil']['N'])-now_ms())/1000)+.1
   assert wait<6;time.sleep(wait)
  def fence(lease):
   try:finalize(ddb,ns,'outbox#order-01',lease['owner']['S'],int(lease['epoch']['N']))
   except ClientError as e:return e.response['Error']['Code']
   return 'UNEXPECTED_SUCCESS'
  # Exactly one caller submission; abrupt process exit immediately after atomic commit.
  worker('intake','after-intake',73);check('one caller submission',rep['callerSubmissions'],1);check('order persisted',item('order')['body']['S'],order_body('order-01','25'));check('outbox persisted atomically',state(),'PENDING');check('no queue event before recovery',len(messages()),0)
  # A dispatch process independently scans, takes lease, then dies before sending.
  worker('dispatch','after-claim',73);lease1=item('outbox');check('first crashed dispatcher retained claim',state(),'CLAIMED');check('first lease epoch',epoch(),1)
  check('unexpired lease is not stolen',worker('dispatch')['outcome'],'idle');check('no event after crash before send',len(messages()),0)
  expire(lease1)
  # New worker discovers stale lease, sends, then dies before recording sent.
  worker('dispatch','after-send',73);lease2=item('outbox');check('expired lease reclaimed',epoch(),2);check('send crash leaves claimed outbox',state(),'CLAIMED');check('first actual queue event observed',len(messages()),1)
  check('stale first owner fenced by newer epoch',fence(lease1),'ConditionalCheckFailedException');check('new owner remains intact',item('outbox')['owner']['S']==lease2['owner']['S'],True)
  expire(lease2)
  barrier=home/'claim-barrier';barrier.mkdir();pool=[child('dispatch',barrier=barrier) for _ in range(4)]
  deadline=time.monotonic()+10
  while len(list(barrier.glob('*.ready')))<4:
   assert all(x.poll() is None for x in pool),'contending workers exited before barrier';assert time.monotonic()<deadline,'barrier timeout';time.sleep(.02)
  check('four processes observed the recoverable row concurrently',len(list(barrier.glob('*.ready'))),4);(barrier/'release').write_text('go')
  observed=[result(x,'dispatch','none',0,'concurrent-claim')['outcome'] for x in pool]
  check('only one concurrent claimant sent',observed.count('sent'),1);check('other three conditional claims rejected',observed.count('contended'),3);check('third lease epoch',epoch(),3);check('outbox recovered to sent',state(),'SENT');check('stale second owner cannot finalize',fence(lease2),'ConditionalCheckFailedException');check('two distinct physical messages observed',distinct(),2)
  # A consumer dies after its transaction, before acknowledging the queue message.
  worker('consume','after-effect',73);check('business effect committed before consumer crash',effect(),1);check('dedup ledger persisted atomically',item('ledger')['body']['S'],order_body('order-01','25'))
  check('restarted consumer acknowledged first delivery',worker('consume')['outcome'],'acknowledged');check('restarted consumer acknowledged duplicate delivery',worker('consume')['outcome'],'acknowledged');check('business fulfillment effect exactly one in test',effect(),1);check('queue drained observation one',len(messages()),0);check('queue drained observation two',len(messages()),0);check('future dispatcher sees no unfinished work',worker('dispatch')['outcome'],'idle');check('caller never retried',rep['callerSubmissions'],1)
  check('four expected durable records',sorted(x['pk']['S'] for x in ddb.scan(TableName=ns,ConsistentRead=True)['Items']),['effect#order-01','ledger#order-01','order#order-01','outbox#order-01']);rep['status']='PASS'
 except Exception as e:rep['error']=str(e)[:800]
 finally:
  for proc in children:
   if proc.poll() is None:proc.kill();proc.wait();rep['status']='HOLD'
  rep['allWorkersStopped']=all(x.poll() is not None for x in children)
  for which in ('queue','table'):
   try:
    if which=='queue' and made_queue:sqs.delete_queue(QueueUrl=q);ok=not bool(sqs.list_queues(QueueNamePrefix=ns).get('QueueUrls'))
    elif which=='table' and made_table:ddb.delete_table(TableName=ns);ddb.get_waiter('table_not_exists').wait(TableName=ns,WaiterConfig={'Delay':1,'MaxAttempts':10});ok=ns not in ddb.list_tables()['TableNames']
    else:ok=False
    rep['cleanup'].append({'resource':which,'absent':ok})
    if not ok:rep['status']='HOLD'
   except Exception as e:rep['cleanup'].append({'resource':which,'absent':False,'error':str(e)[:220]});rep['status']='HOLD'
  if p is not None:
   if p.poll() is None:p.terminate()
   try:p.wait(timeout=10)
   except subprocess.TimeoutExpired:p.kill();p.wait();rep['status']='HOLD'
   rep['engineStopped']=p.poll() is not None
  os.environ.clear();os.environ.update(old)
  if rep['engineStopped'] or p is None:shutil.rmtree(home);rep['isolatedHomeRemoved']=True
 return rep
if __name__=='__main__':
 try:r=run(sys.argv[1]);print(json.dumps(r,indent=2));sys.exit(r['status']!='PASS')
 except Exception as e:print(json.dumps({'status':'HOLD','error':str(e)}));sys.exit(2)

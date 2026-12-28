"""Fixed-scope order intake, scanning leased outbox, idempotent consumer. No real AWS."""
import json,os,pathlib,secrets,sys,time
from botocore.exceptions import ClientError
from prior_app import clients,get,key,record,order_body,consume
LEASE_MS=3500

def reject(e):return e.response['Error']['Code']=='ConditionalCheckFailedException'
def now_ms():return time.time_ns()//1_000_000
def crash(at,chosen):
 if at==chosen:os._exit(73)
def claim(ddb,table,pk,owner,now):
 return ddb.update_item(TableName=table,Key=key(pk),UpdateExpression='SET #s=:claimed, #o=:owner, #l=:until ADD #e :one',ConditionExpression='#s=:pending OR (#s=:claimed AND #l <= :now)',ExpressionAttributeNames={'#s':'state','#o':'owner','#l':'leaseUntil','#e':'epoch'},ExpressionAttributeValues={':claimed':{'S':'CLAIMED'},':pending':{'S':'PENDING'},':owner':{'S':owner},':until':{'N':str(now+LEASE_MS)},':now':{'N':str(now)},':one':{'N':'1'}},ReturnValues='ALL_NEW')['Attributes']
def finalize(ddb,table,pk,owner,epoch):
 return ddb.update_item(TableName=table,Key=key(pk),UpdateExpression='SET #s=:sent REMOVE #l',ConditionExpression='#s=:claimed AND #o=:owner AND #e=:epoch',ExpressionAttributeNames={'#s':'state','#o':'owner','#l':'leaseUntil','#e':'epoch'},ExpressionAttributeValues={':sent':{'S':'SENT'},':claimed':{'S':'CLAIMED'},':owner':{'S':owner},':epoch':{'N':str(epoch)}})
def intake(ddb,table,order,amount,at):
 body=order_body(order,amount)
 ddb.transact_write_items(TransactItems=[{'Put':{'TableName':table,'Item':record('order#'+order,body=body),'ConditionExpression':'attribute_not_exists(pk)'}},{'Put':{'TableName':table,'Item':record('outbox#'+order,body=body,state='PENDING'),'ConditionExpression':'attribute_not_exists(pk)'}}]);crash('after-intake',at);return {'outcome':'accepted'}
def candidates(ddb,table):
 # Explicitly bounded scan; production design should use a sharded pending-work index.
 p=None
 for _ in range(10):
  kw={'TableName':table,'FilterExpression':'begins_with(pk,:prefix)','ExpressionAttributeValues':{':prefix':{'S':'outbox#'}},'ConsistentRead':True,'Limit':100}
  if p:kw['ExclusiveStartKey']=p
  r=ddb.scan(**kw)
  yield from r.get('Items',[])
  p=r.get('LastEvaluatedKey')
  if not p:return
 raise RuntimeError('bounded scan exhausted')
def barrier(owner):
 path=os.environ.get('LAB_BARRIER')
 if not path:return
 root=pathlib.Path(path);home=pathlib.Path(os.environ['LAB_HOME']).resolve();assert root.resolve().is_relative_to(home)
 (root/(owner+'.ready')).write_text('ready')
 end=time.monotonic()+10
 while not (root/'release').exists():
  if time.monotonic()>end:raise RuntimeError('barrier timeout')
  time.sleep(.01)
def dispatch(ddb,sqs,table,q,at):
 owner='worker-'+secrets.token_hex(7);t=now_ms();eligible=[i for i in candidates(ddb,table) if i['state']['S']=='PENDING' or (i['state']['S']=='CLAIMED' and int(i['leaseUntil']['N'])<=t)]
 if not eligible:return {'outcome':'idle','discovery':'scan'}
 pk=eligible[0]['pk']['S'];barrier(owner)
 try:item=claim(ddb,table,pk,owner,now_ms())
 except ClientError as e:
  if reject(e):return {'outcome':'contended','discovery':'scan'}
  raise
 epoch=int(item['epoch']['N']);crash('after-claim',at)
 sqs.send_message(QueueUrl=q,MessageBody=item['body']['S']);crash('after-send',at)
 finalize(ddb,table,pk,owner,epoch);return {'outcome':'sent','discovery':'scan','epoch':epoch}
def main():
 if not __debug__:raise RuntimeError('optimized interpreter forbidden')
 if len(sys.argv)!=4:raise ValueError('usage worker.py ACTION NAMESPACE CRASH_POINT')
 action,table,at=sys.argv[1:];assert table.startswith('selfheal-') and len(table)<=60
 c=clients();assert c['sts'].get_caller_identity()['Account']=='000000000000';ddb,sqs=c['dynamodb'],c['sqs'];q=os.environ['LAB_ENDPOINT']+'/000000000000/'+table
 if action=='intake':result=intake(ddb,table,'order-01','25',at)
 elif action=='dispatch':result=dispatch(ddb,sqs,table,q,at)
 elif action=='consume':result={'outcome':consume('fixed',ddb,sqs,table,q,'after-effect' if at=='after-effect' else 'none')}
 else:raise ValueError('unsupported action')
 print(json.dumps(result),flush=True)
if __name__=='__main__':main()

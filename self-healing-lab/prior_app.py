"""Trusted synthetic order handler. Worker has an explicit, loopback-only SDK session."""
import json, os, sys, configparser, pathlib, urllib.parse
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

class Conflict(Exception): pass

def clients():
    endpoint=os.environ['LAB_ENDPOINT']; u=urllib.parse.urlsplit(endpoint)
    if u.scheme!='https' or u.hostname!='127.0.0.1' or not u.port or u.path: raise RuntimeError('Refuse non-loopback endpoint')
    home=pathlib.Path(os.environ['LAB_HOME']).resolve(); cred=home/'.aws'/'emulator'/str(u.port)/'emulator_credentials'; ca=cred.with_name('ca.pem')
    if not cred.is_file() or not ca.is_file(): raise RuntimeError('No isolated endpoint credentials')
    cp=configparser.ConfigParser();cp.read(cred); sec=cp['default'] if 'default' in cp else cp[cp.sections()[0]]
    key=sec['aws_access_key_id']; assert key.startswith('EMULATOR')
    ses=boto3.Session(region_name='us-east-1',aws_access_key_id=key,aws_secret_access_key=sec['aws_secret_access_key'],aws_session_token=sec.get('aws_session_token'))
    def guard(request,**_):
        v=urllib.parse.urlsplit(request.url)
        if (v.scheme,v.hostname,v.port)!=('https','127.0.0.1',u.port):raise RuntimeError('Blocked network destination')
    def client(s):
        cl=ses.client(s,endpoint_url=endpoint,verify=str(ca),config=Config(retries={'max_attempts':0},proxies={},connect_timeout=3,read_timeout=8));cl.meta.events.register('before-send.*.*',guard);return cl
    return {s:client(s) for s in ('sts','dynamodb','sqs')}

def record(pk,**k): return {'pk':{'S':pk},**{name:{'S':value} for name,value in k.items()}}
def key(pk):return {'pk':{'S':pk}}
def get(ddb,t,pk):return ddb.get_item(TableName=t,Key=key(pk),ConsistentRead=True).get('Item')
def crash(point,requested):
    if point==requested:os._exit(73) # real abrupt subprocess exit, no finally/action after this point

def order_body(order,amount):return json.dumps({'eventId':order,'amount':amount},sort_keys=True,separators=(',',':'))
def conditional(e):return e.response['Error']['Code'] in ('ConditionalCheckFailedException','TransactionCanceledException')
def submit(mode,ddb,sqs,t,q,order,amount,at):
    body=order_body(order,amount)
    if mode=='broken':
        try:ddb.put_item(TableName=t,Item=record('order#'+order,body=body),ConditionExpression='attribute_not_exists(pk)')
        except ClientError as e:
            if conditional(e):return 'duplicate ignored'
            raise
        crash('after-commit',at)
        sqs.send_message(QueueUrl=q,MessageBody=body);return 'submitted'
    try:ddb.transact_write_items(TransactItems=[{'Put':{'TableName':t,'Item':record('order#'+order,body=body),'ConditionExpression':'attribute_not_exists(pk)'}},{'Put':{'TableName':t,'Item':record('outbox#'+order,body=body,state='PENDING'),'ConditionExpression':'attribute_not_exists(pk)'}}])
    except ClientError as e:
        if not conditional(e):raise
        old=get(ddb,t,'order#'+order); out=get(ddb,t,'outbox#'+order)
        if not old or not out:raise
        if old['body']['S']!=body or out['body']['S']!=body:raise Conflict('same id, different payload')
        return 'duplicate verified'
    crash('after-commit',at);return 'committed order and durable outbox'

def dispatch(ddb,sqs,t,q,order,at):
    out=get(ddb,t,'outbox#'+order)
    if not out: raise RuntimeError('no durable outbox')
    if out['state']['S']=='SENT':return 'already sent'
    sqs.send_message(QueueUrl=q,MessageBody=out['body']['S']);crash('after-send',at)
    ddb.update_item(TableName=t,Key=key('outbox#'+order),UpdateExpression='SET #st = :sent',ExpressionAttributeNames={'#st':'state'},ExpressionAttributeValues={':sent':{'S':'SENT'}})
    return 'sent and marked'

def consume(mode,ddb,sqs,t,q,at):
    messages=sqs.receive_message(QueueUrl=q,MaxNumberOfMessages=1,VisibilityTimeout=0,WaitTimeSeconds=1).get('Messages',[])
    if not messages:return 'empty'
    m=messages[0]; event=json.loads(m['Body']); oid=event['eventId']
    effect=key('effect#'+oid); upd={'TableName':t,'Key':effect,'UpdateExpression':'ADD applied :one','ExpressionAttributeValues':{':one':{'N':'1'}}}
    if mode=='broken':ddb.update_item(**upd)
    else:
        try:ddb.transact_write_items(TransactItems=[{'Put':{'TableName':t,'Item':record('ledger#'+oid,body=m['Body']),'ConditionExpression':'attribute_not_exists(pk)'}},{'Update':upd}])
        except ClientError as e:
            if not conditional(e):raise
            ledger=get(ddb,t,'ledger#'+oid)
            if not ledger or ledger['body']['S']!=m['Body']:raise
    crash('after-effect',at)
    sqs.delete_message(QueueUrl=q,ReceiptHandle=m['ReceiptHandle']);return 'acknowledged'

def main():
    if len(sys.argv)!=7:raise ValueError('expected mode/action/order/amount/point/namespace')
    mode,action,order,amount,point,namespace=sys.argv[1:];assert mode in ('broken','fixed') and namespace.startswith('reliability-')
    c=clients(); assert c['sts'].get_caller_identity()['Account']=='000000000000'; ddb,sqs=c['dynamodb'],c['sqs'];q=os.environ['LAB_ENDPOINT']+'/000000000000/'+namespace
    if action=='submit':r=submit(mode,ddb,sqs,namespace,q,order,amount,point)
    elif action=='dispatch' and mode=='fixed':r=dispatch(ddb,sqs,namespace,q,order,point)
    elif action=='consume':r=consume(mode,ddb,sqs,namespace,q,point)
    else: raise ValueError('unknown action')
    print(r,flush=True)
if __name__=='__main__':
    if not __debug__:raise RuntimeError('optimized interpreter unsupported')
    try:main()
    except Conflict:print('conflicting payload rejected',flush=True);sys.exit(42)

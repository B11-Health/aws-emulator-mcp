"""Real Botocore request-model tests through Stubber. No network or AWS."""
import importlib.util,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"examples/portable-order-blueprint"))
from order_core import handle
from test_portable_order import event,body
SDK=importlib.util.find_spec("boto3") is not None and importlib.util.find_spec("botocore") is not None
if SDK:
    import boto3,botocore
    from botocore.stub import Stubber
    from botocore.config import Config
    from botocore.exceptions import ReadTimeoutError
    import lambda_entry as entry

@unittest.skipUnless(SDK,"optional cached AWS SDK unavailable")
class SDKTests(unittest.TestCase):
    def setUp(self):
        # Stubber intercepts operations before transport. Any attempted
        # socket connection fails this test, including unexpected metadata.
        self.network=patch("socket.socket.connect",side_effect=AssertionError("network forbidden"))
        self.network.start();self.addCleanup(self.network.stop)
        self.client=boto3.client("dynamodb",region_name="us-east-1",endpoint_url="https://127.0.0.1:1",
            aws_access_key_id="synthetic-test",aws_secret_access_key="synthetic-test",
            config=Config(connect_timeout=1,read_timeout=1,proxies={},retries={"total_max_attempts":1}))
        self.addCleanup(self.client.close)
        self.stub=Stubber(self.client);self.stub.activate();self.addCleanup(self.stub.deactivate)
        self.store=entry.DynamoStore(self.client,"synthetic-orders")
    def expected(self):
        return {"TableName":"synthetic-orders","Item":{"id":{"S":"order-1"},"quantity":{"N":"2"},"total":{"N":"850"}},
            "ConditionExpression":"attribute_not_exists(#id)","ExpressionAttributeNames":{"#id":"id"},
            "ReturnValues":"NONE","ReturnValuesOnConditionCheckFailure":"NONE"}
    def test_exact_sdk_request_and_success(self):
        self.stub.add_response("put_item",{"ResponseMetadata":{"HTTPStatusCode":200}},self.expected())
        r=handle(event(),self.store)
        self.assertEqual(r["statusCode"],201)
        self.assertEqual(body(r),{"id":"order-1","quantity":2,"total_cents":850})
        self.stub.assert_no_pending_responses()
    def test_conditional_conflict_no_record_disclosure(self):
        self.stub.add_client_error("put_item","ConditionalCheckFailedException","synthetic conflict",400,
            expected_params=self.expected())
        r=handle(event(),self.store)
        self.assertEqual((r["statusCode"],body(r)),(409,{"error":"duplicate order"}))
        self.stub.assert_no_pending_responses()
    def test_access_denied_throttled_missing_table_and_internal_error(self):
        for code,status in (("AccessDeniedException",400),("ProvisionedThroughputExceededException",400),("ResourceNotFoundException",400),("InternalServerError",500)):
            self.stub.add_client_error("put_item",code,"private internal detail",status,expected_params=self.expected())
            r=handle(event(),self.store)
            self.assertEqual(r["statusCode"],503)
            self.assertEqual(body(r)["outcome"],"unknown")
            self.assertNotIn("private internal",r["body"])
            self.stub.assert_no_pending_responses()
    def test_transport_failure_unknown(self):
        with patch.object(self.client,"put_item",side_effect=ReadTimeoutError(endpoint_url="https://127.0.0.1:1")) as call:
            r=handle(event(),self.store)
            self.assertEqual((r["statusCode"],body(r)["outcome"]),(503,"unknown"))
            call.assert_called_once_with(**self.expected())
    def test_invalid_input_never_initializes_sdk(self):
        with patch.object(entry,"store",side_effect=AssertionError("unexpected SDK initialization")) as factory:
            self.assertEqual(entry.lambda_handler(event(qty=-1),None)["statusCode"],400)
            factory.assert_not_called()
    def test_lambda_boundary_calls_exact_store(self):
        self.stub.add_response("put_item",{"ResponseMetadata":{"HTTPStatusCode":200}},self.expected())
        with patch.object(entry,"store",return_value=self.store):
            self.assertEqual(entry.lambda_handler(event(),None)["statusCode"],201)
        self.stub.assert_no_pending_responses()
    def test_packaged_handler_with_pinned_sdk(self):
        import tempfile,subprocess
        sys.path.insert(0,str(ROOT/"scripts"))
        import build_portable_order as pack
        with tempfile.TemporaryDirectory() as tmp:
            z=Path(tmp)/"source-only.zip";z.write_bytes(pack.candidate()["source-only.zip"])
            code="""import sys,json,socket
from unittest.mock import patch
sys.path.insert(0,sys.argv[1])
import lambda_entry as e,order_core
import boto3
from botocore.stub import Stubber
assert e.__file__.startswith(sys.argv[1]) and order_core.__file__.startswith(sys.argv[1])
event=json.loads(sys.argv[2]);expected=json.loads(sys.argv[3])
with patch.object(socket.socket,'connect',side_effect=AssertionError('network forbidden')):
    client=boto3.client('dynamodb',region_name='us-east-1',endpoint_url='https://127.0.0.1:1',aws_access_key_id='synthetic-test',aws_secret_access_key='synthetic-test')
    with Stubber(client) as stub:
        stub.add_response('put_item',{'ResponseMetadata':{'HTTPStatusCode':200}},expected)
        with patch.object(e,'store',return_value=e.DynamoStore(client,'synthetic-orders')):
            result=e.lambda_handler(event,None)
        stub.assert_no_pending_responses()
    client.close()
print(json.dumps(result))
"""
            r=subprocess.run([sys.executable,"-I","-B","-c",code,str(z),__import__("json").dumps(event()),__import__("json").dumps(self.expected())],capture_output=True,text=True,timeout=10)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            self.assertEqual(__import__("json").loads(r.stdout)["statusCode"],201)
    def test_unexpected_success_metadata_unknown(self):
        self.stub.add_response("put_item",{"ResponseMetadata":{"HTTPStatusCode":202}},self.expected())
        self.assertEqual(handle(event(),self.store)["statusCode"],503)
        self.stub.assert_no_pending_responses()
if __name__=="__main__":unittest.main()

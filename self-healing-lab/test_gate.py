import json,pathlib,unittest
from unittest.mock import patch
from gate import verify
from self_heal_mcp import Session
P=pathlib.Path(__file__).with_name('evidence-mcp.json')
class Gate(unittest.TestCase):
 def record(self):return json.loads(P.read_text())
 def test_pass(self):self.assertEqual(verify(self.record())['decision'],'ELIGIBLE_LOCAL_CONTRACT')
 def reject(self,f):
  r=self.record();f(r)
  with self.assertRaises((ValueError,KeyError,TypeError)):verify(r)
 def test_replayed_submit(self):self.reject(lambda r:r.update(callerSubmissions=2))
 def test_unknown_engine(self):self.reject(lambda r:r.update(binarySha256='0'*64))
 def test_source_drift(self):self.reject(lambda r:r['sourceSha256'].update({'worker.py':'0'*64}))
 def test_missing_case(self):self.reject(lambda r:r['checks'].pop())
 def test_wrong_but_matched_expected(self):self.reject(lambda r:r['checks'][0].update(observed='123',expected='123'))
 def test_false_success(self):self.reject(lambda r:r['checks'][-1].update({'pass':False}))
 def test_cleanup(self):self.reject(lambda r:r['cleanup'][0].update(absent=False))
 def test_worker_leak(self):self.reject(lambda r:r.update(allWorkersStopped=False))
 def test_two_claimants(self):self.reject(lambda r:next(x for x in r['workerTrace'] if x['group']=='concurrent-claim' and x['result']['outcome']=='contended')['result'].update(outcome='sent'))
 def test_forged_crash(self):self.reject(lambda r:r['workerTrace'][0].update(exit=0,expectedExit=0))
class MCP(unittest.TestCase):
 def call(self,s,method,p=None):return s.handle({'jsonrpc':'2.0','id':1,'method':method,'params':p or {}})
 def session(self,allow=False):s=Session('bin',allow);self.call(s,'initialize');return s
 def test_no_approval(self):self.assertEqual(self.call(self.session(),'tools/call',{'name':'self_heal_gate'})['error']['code'],-32003)
 def test_read_plan(self):self.assertEqual(self.call(self.session(),'tools/call',{'name':'self_heal_plan'})['result']['structuredContent']['callerSubmissions'],1)
 def test_no_args(self):self.assertEqual(self.call(self.session(True),'tools/call',{'name':'self_heal_gate','arguments':{'endpoint':'not allowed'}})['error']['code'],-32602)
 def test_hold_preserves_observation(self):
  s=self.session(True)
  with patch('self_heal_mcp.run',return_value={'status':'HOLD','runId':'failed-fixture'}):
   output=self.call(s,'tools/call',{'name':'self_heal_gate'})['result'];self.assertTrue(output['isError']);self.assertEqual(output['structuredContent']['report']['runId'],'failed-fixture')
 def test_single_run(self):
  s=self.session(True)
  with patch('self_heal_mcp.run',return_value=json.loads(P.read_text())) as f:
   self.assertFalse(self.call(s,'tools/call',{'name':'self_heal_gate'})['result']['isError']);self.assertEqual(self.call(s,'tools/call',{'name':'self_heal_gate'})['error']['code'],-32004);f.assert_called_once()
if __name__=='__main__':unittest.main()

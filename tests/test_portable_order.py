"""Offline contract tests, including real local SQLite transactions."""
import copy,json,sys,tempfile,threading,unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
LAB=ROOT/"examples/portable-order-blueprint"
sys.path.insert(0,str(LAB))
from order_core import handle,StorageUnavailable
from local_store import SQLiteStore

def event(order_id="order-1",qty=2):
    return {"version":"2.0","routeKey":"POST /orders","isBase64Encoded":False,
        "requestContext":{"http":{"method":"POST"}},"headers":{"content-type":"application/json"},
        "body":json.dumps({"id":order_id,"quantity":qty})}
def body(result):return json.loads(result["body"])

class NoWrites:
    def create(self,order):raise AssertionError("invalid input reached storage")

class CoreTests(unittest.TestCase):
    def test_invalid_quantities(self):
        for qty in (0,-1,11,True,False,2.0,"2",None,[],{}):
            self.assertEqual(handle(event(qty=qty),NoWrites())["statusCode"],400)
    def test_invalid_ids(self):
        for id in ("","_first","a/b","a b","a\n","x"*65,"\u00e9",None,1,True):
            self.assertEqual(handle(event(order_id=id),NoWrites())["statusCode"],400)
    def test_strict_json(self):
        for raw in ('{"id":"x","quantity":2,"quantity":9}','{"id":"x","quantity":NaN}',
                    '{"id":"x","quantity":Infinity}','{"id":"x","quantity":2,"price":0}',
                    '{"id":"x"}','[]','null','{','x'*4097,'['*1500+']'*1500,'\ud800'):
            e=event();e["body"]=raw
            self.assertEqual(handle(e,NoWrites())["statusCode"],400)
    def test_event_boundary(self):
        for field,value in (("version","1.0"),("routeKey","GET /orders"),("isBase64Encoded",True),
                            ("isBase64Encoded",0),("headers",{}),("headers",{"content-type":"text/plain"}),
                            ("headers",{"content-type":"application/json","Content-Type":"application/json"}),
                            ("requestContext",{"http":{"method":"GET"}})):
            e=event();e[field]=value
            self.assertEqual(handle(e,NoWrites())["statusCode"],400)
        self.assertEqual(handle(None,NoWrites())["statusCode"],400)
    def test_no_sensitive_data_in_error(self):
        class Bad:
            def create(self,order):raise StorageUnavailable("internal detail")
        r=handle(event(),Bad())
        self.assertEqual(r["statusCode"],503)
        self.assertEqual(body(r),{"error":"storage unavailable","outcome":"unknown","retry":"same order id"})
        self.assertEqual(r["headers"]["retry-after"],"1")
        self.assertNotIn("internal detail",r["body"])

class LocalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=SQLiteStore(Path(self.tmp.name)/"orders.db");self.store.initialize()
    def test_exact_state_after_valid_duplicate_invalid(self):
        r=handle(event(),self.store)
        self.assertEqual((r["statusCode"],body(r)),(201,{"id":"order-1","quantity":2,"total_cents":850}))
        self.assertEqual(handle(event(qty=9),self.store)["statusCode"],409)
        self.assertEqual(handle(event("invalid",-1),self.store)["statusCode"],400)
        self.assertEqual(self.store.snapshot(),[["order-1",2,850]])
        self.assertEqual(handle(event("order-2",3),self.store)["statusCode"],201)
        self.assertEqual(self.store.snapshot(),[["order-1",2,850],["order-2",3,1275]])
    def test_simulated_lost_reply_after_actual_commit(self):
        actual=self.store
        class LostReply:
            def create(self,order):
                actual.create(order)
                raise StorageUnavailable("injected lost acknowledgement after commit")
        r=handle(event(),LostReply())
        self.assertEqual(r["statusCode"],503)
        self.assertEqual(body(r)["outcome"],"unknown")
        self.assertEqual(actual.snapshot(),[["order-1",2,850]])
        self.assertEqual(handle(event(),actual)["statusCode"],409)
        self.assertEqual(actual.snapshot(),[["order-1",2,850]])
    def test_concurrent_local_contention(self):
        # Real SQLite storage, simultaneous start barrier; not AWS concurrency.
        barrier=threading.Barrier(8)
        def worker(i):
            barrier.wait(timeout=5)
            return i,handle(event("shared",i+1),self.store)
        with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(worker,range(8)))
        winners=[i for i,r in results if r["statusCode"]==201]
        self.assertEqual(len(winners),1)
        self.assertEqual(sum(r["statusCode"]==409 for i,r in results),7)
        qty=winners[0]+1
        self.assertEqual(self.store.snapshot(),[["shared",qty,qty*425]])
    def test_no_reinitialize_existing_storage(self):
        handle(event(),self.store)
        with self.assertRaises(FileExistsError):self.store.initialize()
        self.assertEqual(self.store.snapshot(),[["order-1",2,850]])
    def test_missing_local_storage_unknown(self):
        s=SQLiteStore(Path(self.tmp.name)/"missing.db")
        self.assertEqual(handle(event(),s)["statusCode"],503)
        self.assertFalse(s.path.exists())
if __name__=="__main__":unittest.main()

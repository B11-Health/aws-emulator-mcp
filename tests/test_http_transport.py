"""Real localhost HTTP transport regression suite (no AWS calls)."""
import json
import http.client
import socket
from unittest.mock import patch
from pathlib import Path
import sys
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from aws_emulator_mcp.http_transport import create_server
from aws_emulator_mcp import server as m

class HttpTransportTests(unittest.TestCase):
    def setUp(self):
        self.token="t"*48
        self.server=create_server(port=0,token=self.token)
        self.port=self.server.server_port
        self.url=f"http://127.0.0.1:{self.port}/mcp"
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def post(self,payload,extra=None,auth=True,method="POST"):
        headers={"Content-Type":"application/json",
                 "Accept":"application/json, text/event-stream"}
        if auth:headers["Authorization"]="Bearer "+self.token
        if extra:headers.update(extra)
        if isinstance(payload,dict):payload=json.dumps(payload).encode()
        request=Request(self.url,data=payload,method=method,headers=headers)
        try:
            with urlopen(request,timeout=3) as response:
                data=response.read()
                return response.status,json.loads(data) if data else None,dict(response.headers)
        except HTTPError as error:
            data=error.read()
            return error.code,json.loads(data) if data else None,dict(error.headers)

    def test_unauthorized(self):
        status,body,_=self.post({"jsonrpc":"2.0","id":1,"method":"tools/list"},auth=False)
        self.assertEqual(status,401)

    def test_invalid_origin_rejected(self):
        status,body,_=self.post({"jsonrpc":"2.0","id":1,"method":"tools/list"},
                               {"Origin":"https://example.invalid"})
        self.assertEqual(status,403)

    def test_invalid_host_rejected(self):
        status,body,_=self.post({"jsonrpc":"2.0","id":1,"method":"tools/list"},
                               {"Host":"evil.example"})
        self.assertEqual(status,403)

    def test_get_not_supported(self):
        req=Request(self.url,headers={"Authorization":"Bearer "+self.token},method="GET")
        with self.assertRaises(HTTPError) as cm:urlopen(req,timeout=3)
        self.assertEqual(cm.exception.code,405)

    def test_legacy_tools_list(self):
        status,body,headers=self.post({"jsonrpc":"2.0","id":1,"method":"tools/list"})
        self.assertEqual(status,200)
        self.assertEqual(len(body["result"]["tools"]),29)
        self.assertEqual(headers.get("Cache-Control"),"no-store")

    def test_modern_tools_list(self):
        params={"_meta":{m.META_VERSION:"2026-07-28",m.META_CAPS:{}}}
        status,body,_=self.post({"jsonrpc":"2.0","id":1,"method":"tools/list","params":params},
                {"MCP-Protocol-Version":"2026-07-28","Mcp-Method":"tools/list"})
        self.assertEqual(status,200,body)
        self.assertEqual(body["result"]["resultType"],"complete")
        self.assertEqual(len(body["result"]["tools"]),29)

    def test_modern_requires_version_header(self):
        params={"_meta":{m.META_VERSION:"2026-07-28",m.META_CAPS:{}}}
        status,body,_=self.post({"jsonrpc":"2.0","id":1,"method":"tools/list","params":params})
        self.assertEqual(status,400)
        self.assertEqual(body["error"]["code"],-32602)

    def test_method_header_mismatch(self):
        status,body,_=self.post({"jsonrpc":"2.0","id":1,"method":"tools/list"},
                               {"Mcp-Method":"tools/call"})
        self.assertEqual(status,400)

    def test_invalid_json_response(self):
        status,body,_=self.post(b"broken JSON")
        self.assertEqual(status,400)
        self.assertEqual(body["error"]["code"],-32700)

    def test_notifications_are_202(self):
        status,body,_=self.post({"jsonrpc":"2.0","method":"notifications/initialized"})
        self.assertEqual(status,202)
        self.assertIsNone(body)

    def test_requires_both_mcp_accept_types(self):
        status,body,_=self.post({"jsonrpc":"2.0","id":1,"method":"tools/list"},
                               {"Accept":"application/json"})
        self.assertEqual(status,406)

    def test_rejected_content_headers_do_not_dispatch_large_body(self):
        # A fully framed request must receive its rejection even when
        # the body is larger than a typical TCP receive buffer.
        for extra,status in (({"Accept":"application/json"},406),({"Content-Type":"text/plain"},415)):
            with patch.object(m,"handle",side_effect=AssertionError("rejected body dispatched")) as handle:
                actual,body,_=self.post(b"x"*(m.MAX_LINE_BYTES-1),extra)
                self.assertEqual(actual,status)
                self.assertIn("error",body)
                handle.assert_not_called()

    def raw_post(self,headers,body=b"",half_close=False):
        c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=8)
        try:
            c.putrequest("POST","/mcp")
            c.putheader("Authorization","Bearer "+self.token)
            c.putheader("Accept","application/json, text/event-stream")
            c.putheader("Content-Type","application/json")
            for key,value in headers:c.putheader(key,value)
            c.endheaders(body)
            if half_close:c.sock.shutdown(socket.SHUT_WR)
            response=c.getresponse()
            return response.status,json.loads(response.read())
        finally:c.close()

    def test_ambiguous_framing_rejected_without_dispatch(self):
        for headers,status in (
            ([("Content-Length","0"),("Content-Length","0")],400),
            ([("Transfer-Encoding","chunked"),("Content-Length","0")],400),
            ([("Content-Length","9"*100)],413),
            ([("Content-Length","-1")],400),
            ([],411)):
            with patch.object(m,"handle",side_effect=AssertionError("invalid frame dispatched")) as handle:
                actual,body=self.raw_post(headers)
                self.assertEqual(actual,status)
                self.assertIn("error",body)
                handle.assert_not_called()

    def test_incomplete_body_rejected_without_dispatch(self):
        with patch.object(m,"handle",side_effect=AssertionError("incomplete frame dispatched")) as handle:
            actual,body=self.raw_post([("Content-Length","10")],b"{}",half_close=True)
            self.assertEqual(actual,400)
            self.assertEqual(body["error"],"Incomplete request body")
            handle.assert_not_called()

    def test_stalled_authenticated_body_has_bounded_wait(self):
        import time
        with patch.object(m,"handle",side_effect=AssertionError("partial body dispatched")) as handle:
            start=time.monotonic()
            actual,body=self.raw_post([("Content-Length","10")],b"{}")
            self.assertEqual(actual,408)
            self.assertEqual(body["error"],"Request body timeout")
            self.assertLess(time.monotonic()-start,8)
            handle.assert_not_called()

    def test_bearer_required_at_startup(self):
        with self.assertRaises(ValueError):create_server(port=0,token="short")

    def test_modern_header_without_meta_is_rejected(self):
        status,body,_=self.post({"jsonrpc":"2.0","id":1,"method":"tools/list"},
                               {"MCP-Protocol-Version":"2026-07-28"})
        self.assertEqual(status,400)
        self.assertEqual(body["error"]["code"],-32602)

    def test_tool_name_header_mismatch(self):
        status,body,_=self.post({"jsonrpc":"2.0","id":1,"method":"tools/call",
                                 "params":{"name":"emulator_health","arguments":{}}},
                               {"Mcp-Name":"emulator_stop"})
        self.assertEqual(status,400)
        self.assertEqual(body["error"]["code"],-32602)


    def test_modern_requires_method_header(self):
        meta={"_meta":{m.META_VERSION:"2026-07-28",m.META_CAPS:{}}}
        code,body,_=self.post({"jsonrpc":"2.0","id":4,"method":"tools/list","params":meta},
            {"MCP-Protocol-Version":"2026-07-28"})
        self.assertEqual(code,400)
        self.assertEqual(body["error"]["code"],-32020)

    def test_modern_requires_name_header_for_tool(self):
        meta={"_meta":{m.META_VERSION:"2026-07-28",m.META_CAPS:{}},
              "name":"emulator_health","arguments":{}}
        code,body,_=self.post({"jsonrpc":"2.0","id":5,"method":"tools/call","params":meta},
            {"MCP-Protocol-Version":"2026-07-28","Mcp-Method":"tools/call"})
        self.assertEqual(code,400)
        self.assertEqual(body["error"]["code"],-32020)

    def test_modern_accepts_named_tool_call(self):
        meta={"_meta":{m.META_VERSION:"2026-07-28",m.META_CAPS:{}},
              "name":"emulator_status","arguments":{}}
        code,body,_=self.post({"jsonrpc":"2.0","id":6,"method":"tools/call","params":meta},
            {"MCP-Protocol-Version":"2026-07-28","Mcp-Method":"tools/call",
             "Mcp-Name":"emulator_status"})
        self.assertEqual(code,200)
        self.assertFalse(body["result"]["isError"])

if __name__=="__main__":unittest.main()

"""Local order development CLI, using the exact portable request handler."""
import argparse,json
from pathlib import Path
from order_core import handle
from local_store import SQLiteStore

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,required=True)
    commands=parser.add_subparsers(dest="command",required=True)
    commands.add_parser("init")
    submit=commands.add_parser("submit");submit.add_argument("--id",required=True);submit.add_argument("--quantity",type=int,required=True)
    commands.add_parser("inspect")
    a=parser.parse_args()
    store=SQLiteStore(a.db)
    if a.command=="init":store.initialize();print(json.dumps({"status":"initialized","backend":"local SQLite"}))
    elif a.command=="inspect":print(json.dumps(store.snapshot()))
    else:
        event={"version":"2.0","routeKey":"POST /orders","isBase64Encoded":False,
            "requestContext":{"http":{"method":"POST"}},"headers":{"content-type":"application/json"},
            "body":json.dumps({"id":a.id,"quantity":a.quantity})}
        print(json.dumps(handle(event,store)))
if __name__=="__main__":main()

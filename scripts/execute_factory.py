"""Explicit local-only launcher for fixed application factory contracts.

Requires a trusted checkout, local SDK/binary and Linux namespace support.
A digest match is not authenticated user authorization. Never an MCP execution tool.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import application_factory as f

BINARY=Path("/home/codeg/.local/bin/aws-emulator")
PYTHON=Path("/home/codeg/.local/share/aws-emulator-mcp-agent-benchmark/venv/bin/python")
UNSHARE=Path("/usr/bin/unshare")

def binary_hash():
    with BINARY.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def execute(contract,approved,out):
    f.require(sys.platform.startswith("linux"),"execution requires Linux/WSL")
    raw=f.read(contract)
    c=f.validate_contract(raw,approved)
    f.require(f.time_value(c["issuedAt"])<=f.utc()<=f.time_value(c["expiresAt"]),"contract is not in its launch window")
    f.require(PYTHON.is_file() and UNSHARE.is_file(),"pinned local runtime unavailable")
    before=binary_hash()
    f.require(before==c["emulatorBinarySha256"],"unexpected emulator binary")
    parent=f.safe.checked_directory(out.parent)
    out=parent/out.name
    f.require(out.name not in ("",".",".."),"invalid output directory")
    out.mkdir(mode=0o700) # exclusive; no overwrite
    evidence=out/"evidence";evidence.mkdir(mode=0o700)
    with (out/"contract.json").open("xb") as fp:fp.write(raw)
    sources=f.source_bytes(c["recipe"])
    f.require({name:f.sha(data) for name,data in sources.items()}==c["runnerSources"],"runner source changed after approval")
    with tempfile.TemporaryDirectory(prefix="mcp-factory-source-") as temp:
        root=Path(temp)
        for name,data in sources.items():
            dest=root/name;dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open("xb") as fp:fp.write(data)
        case,runner,_=f.RECIPES[c["recipe"]]
        args=[str(UNSHARE),"-Urnpf","--kill-child","--mount-proc","--",str(PYTHON),"-I","-B",str(root/runner)]
        if case=="stream_readback":args.append(case)
        args.append(str(evidence))
        start=f.utc()
        f.require(f.time_value(c["issuedAt"])<=start<=f.time_value(c["expiresAt"]),"approval expired before launch")
        proc=subprocess.Popen(args,env={"HOME":temp,"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"},
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        status="completed"
        try:proc.wait(timeout=c["launchPolicy"]["maxSeconds"])
        except subprocess.TimeoutExpired:
            status="timeout"
            os.killpg(proc.pid,signal.SIGKILL)
            proc.wait(timeout=3)
        end=f.utc()
    after=binary_hash()
    names=list(evidence.iterdir())
    name=digest=None
    if len(names)==1 and re.fullmatch(r"ecosys-[a-f0-9]{24}\.json",names[0].name):
        name=names[0].name;digest=f.sha(f.read(names[0]))
    receipt=dict(schemaVersion=1,contractSha256=approved,started=f.stamp(start),finished=f.stamp(end),
        returnCode=proc.returncode,launchStatus=status,reportFile=name,reportSha256=digest,binaryBefore=before,binaryAfter=after)
    f.write_new(out/"receipt.json",receipt)
    # Independent offline verification can also be invoked later.
    return f.verify_bundle(out,approved)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--contract",type=Path,required=True)
    ap.add_argument("--approve-sha256",required=True)
    ap.add_argument("--out-dir",type=Path,required=True)
    a=ap.parse_args()
    try:
        print(json.dumps(execute(a.contract,a.approve_sha256,a.out_dir),indent=2));return 0
    except (ValueError,RuntimeError,TypeError,KeyError,OSError,OverflowError,subprocess.SubprocessError) as exc:
        print(json.dumps({"status":"HOLD","error":str(exc)}));return 2
if __name__=="__main__":sys.exit(main())

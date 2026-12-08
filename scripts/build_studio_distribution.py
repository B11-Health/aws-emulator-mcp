"""Build a portable Studio preview from a committed Git snapshot, not live state."""
import argparse,hashlib,io,json,os,subprocess,sys,tarfile,zipfile
from pathlib import Path,PurePosixPath
ROOT=Path(__file__).resolve().parents[1]
MAX_FILE=8*1024*1024
MAX_TOTAL=32*1024*1024
METADATA="bundle-manifest.json"
WRAPPERS={"plugin.json","mcp.json","Start Studio.cmd","start-studio.sh","START-HERE.txt"}
ALLOWED_ROOT={"LICENSE","README.md","SECURITY.md"}
DOCS={"docs/STUDIO_QUICKSTART.md","docs/STUDIO_DISTRIBUTION.md","docs/DESKTOP_INSTALL.md"}
# Preserve raw archival/source-pin bytes and the review engine's dependencies.
def include(name):
    if name in ALLOWED_ROOT or name in DOCS:return True
    if name.startswith("examples/") or name.startswith("docs/evidence/"):return True
    if name.startswith("src/aws_emulator_mcp/"):return True
    return name.startswith("scripts/") and name.count("/")==1 and name.endswith(".py")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def canonical(value):return (json.dumps(value,sort_keys=True,indent=2,allow_nan=False)+"\n").encode()
def git(*args):return subprocess.check_output(["git","-C",str(ROOT),*args],timeout=40)
def safe_name(name):
    p=PurePosixPath(name)
    need(bool(name) and not p.is_absolute() and all(x not in ("..",".","") for x in name.split("/")) and "\\" not in name and ":" not in name and not any(ord(x)<32 for x in name),"Unsafe package path")
def snapshot(revision):
    commit=git("rev-parse","--verify","--end-of-options",revision+"^{commit}").decode().strip()
    need(len(commit)==40 and all(x in "0123456789abcdef" for x in commit),"Invalid commit")
    raw=git("archive","--format=tar",commit,"scripts","src","examples","docs/evidence","docs/STUDIO_QUICKSTART.md","docs/STUDIO_DISTRIBUTION.md","docs/DESKTOP_INSTALL.md","LICENSE","README.md","SECURITY.md","packaging/studio-preview")
    files={}
    with tarfile.open(fileobj=io.BytesIO(raw),mode="r:") as tar:
        for m in tar:
            if m.isdir():continue
            name=m.name
            if name.startswith("packaging/studio-preview/"):
                name=name.split("/",2)[2]
                if name not in WRAPPERS:continue
            elif not include(name):continue
            safe_name(name);need(m.isfile() and m.size<=MAX_FILE,"Unexpected package member "+name)
            need(name.casefold() not in {k.casefold() for k in files},"Duplicate package member")
            files[name]=tar.extractfile(m).read()
    need(WRAPPERS<=set(files) and "scripts/studio_quickstart.py" in files and "scripts/studio_chat_mcp.py" in files,"Missing starter files")
    need(sum(map(len,files.values()))<=MAX_TOTAL,"Package too large")
    # Only fixed, reviewed source paths; no workspace state is included.
    need(not any(Path(k).suffix.lower() in (".sqlite",".db",".log",".key") or "__pycache__" in k for k in files),"Runtime state in package")
    manifest={"schemaVersion":1,"kind":"STUDIO_DEVELOPER_PREVIEW","sourceCommit":commit,"scope":"Offline review workspace and local MCP; no emulator, live model, or public plugin installation",
              "files":{k:sha(v) for k,v in sorted(files.items())}}
    files[METADATA]=canonical(manifest)
    return files
def zip_bytes(files):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for name,raw in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.create_system=3
            info.external_attr=((0o100755 if name=="start-studio.sh" else 0o100644)<<16)
            z.writestr(info,raw,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    return buf.getvalue()
def verify(path):
    with zipfile.ZipFile(path) as z:
        infos=z.infolist()
        need(len(infos)<=1000 and sum(x.file_size for x in infos)<=MAX_TOTAL,"Package exceeds limits")
        names=set()
        for i in infos:
            safe_name(i.filename)
            need(i.filename.casefold() not in names and i.file_size<=MAX_FILE and ((i.external_attr>>16)&0o170000)==0o100000,"Invalid ZIP member")
            names.add(i.filename.casefold())
        m=json.loads(z.read(METADATA))
        need(m.get("schemaVersion")==1 and m.get("kind")=="STUDIO_DEVELOPER_PREVIEW","Wrong manifest")
        need(set(z.namelist())==set(m["files"])|{METADATA},"Inventory differs")
        for name,digest in m["files"].items():need(sha(z.read(name))==digest,"Digest differs: "+name)
        need(WRAPPERS<=set(m["files"]),"Missing wrapper")
    return {"status":"PASS","scope":"Internal package consistency, not publisher authentication","sourceCommit":m["sourceCommit"],"files":len(m["files"]),"sha256":sha(path.read_bytes())}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("build","verify"));p.add_argument("--file",type=Path,required=True);p.add_argument("--revision",default="HEAD")
    a=p.parse_args()
    try:
        if a.action=="build":
            data=zip_bytes(snapshot(a.revision))
            with a.file.open("xb") as f:f.write(data)
        print(json.dumps(verify(a.file),indent=2));return 0
    except (ValueError,OSError,RuntimeError,KeyError,subprocess.SubprocessError,tarfile.TarError,zipfile.BadZipFile) as exc:
        print("Package stopped: "+str(exc),file=sys.stderr);return 2
if __name__=="__main__":raise SystemExit(main())

"""Export only installed package models. No SDK clients, network or credentials."""
import gzip
import hashlib
import json
import sys
from pathlib import Path

import botocore
from botocore.loaders import Loader
from botocore.model import ServiceModel

def main():
    out = Path(sys.argv[1])
    loader = Loader(extra_search_paths=[str(Path(botocore.__file__).parent / "data")],
                    include_default_search_paths=False)
    rows = []
    for key in sorted(loader.list_available_services("service-2")):
        data = loader.load_service_model(key, "service-2")
        model = ServiceModel(data, service_name=key)
        ops = sorted(model.operation_names)
        rows.append({"id": key, "name": model.metadata.get("serviceFullName", model.service_id),
                     "apiVersion": model.api_version, "operations": ops,
                     "modelSha256": hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()})
    product = {"schemaVersion": "1.0.0", "botocore": botocore.__version__, "services": rows}
    encoded = json.dumps(product, ensure_ascii=True, separators=(",", ":")).encode()
    with out.open("xb") as dest:
        dest.write(gzip.compress(encoded, compresslevel=9, mtime=0))
    print(len(rows), sum(len(row["operations"]) for row in rows), hashlib.sha256(out.read_bytes()).hexdigest())

if __name__ == "__main__":
    main()

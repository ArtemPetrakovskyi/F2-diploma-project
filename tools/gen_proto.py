"""Генерація Python-модулів protobuf з контрактів docs/api (API-First, 2.5).

    python tools/gen_proto.py          # перегенерувати src/mcunc/v1 і src/buf/validate
    python tools/gen_proto.py --check  # CI: згенерований код збігається з комітом

Потрібен пакет grpcio-tools. validate.proto (protovalidate v1.1.0, Apache-2.0) — у tools/proto.
"""

from __future__ import annotations

import argparse
import filecmp
import shutil
import sys
import tempfile
from pathlib import Path

from grpc_tools import protoc

ROOT = Path(__file__).resolve().parents[1]
PROTOS = ["buf/validate/validate.proto", "mcunc/v1/types.proto", "mcunc/v1/compute_engine.proto",
          "mcunc/v1/chunk_executor.proto"]
OUTPUTS = ["buf/validate/validate_pb2.py", "buf/validate/validate_pb2.pyi", "mcunc/v1/types_pb2.py",
           "mcunc/v1/types_pb2.pyi", "mcunc/v1/compute_engine_pb2.py", "mcunc/v1/compute_engine_pb2.pyi",
           "mcunc/v1/chunk_executor_pb2.py", "mcunc/v1/chunk_executor_pb2.pyi"]


def generate(out: Path) -> None:
    include = str(Path(protoc.__file__).parent / "_proto")
    args = ["protoc", f"-I{ROOT / 'tools' / 'proto'}", f"-I{ROOT / 'docs' / 'api'}", f"-I{include}",
            f"--python_out={out}", f"--pyi_out={out}"]
    sources = [str(ROOT / "tools" / "proto" / PROTOS[0])] + [str(ROOT / "docs" / "api" / p) for p in PROTOS[1:]]
    if protoc.main(args + sources) != 0:
        raise SystemExit("protoc failed")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        generate(Path(tmp))
        changed = [o for o in OUTPUTS if not (ROOT / "src" / o).exists()
                   or not filecmp.cmp(Path(tmp) / o, ROOT / "src" / o, shallow=False)]
        if args.check:
            if changed:
                print("Згенерований код застарів:", ", ".join(changed))
                return 1
            print("protobuf: згенерований код актуальний")
            return 0
        for o in OUTPUTS:
            (ROOT / "src" / o).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(tmp) / o, ROOT / "src" / o)
        print("Оновлено:", ", ".join(changed) or "без змін")
    return 0


if __name__ == "__main__":
    sys.exit(main())

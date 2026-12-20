"""Run after protoc. Keep canonical descriptor paths and RPC names intact."""
from pathlib import Path

if __name__ == "__main__":
    for module in (Path(__file__).parent / "sc/game/telemetry/v1").glob("*_pb2*.py"):
        source = module.read_text(encoding="utf-8")
        source = source.replace("from sc.game.telemetry.v1 import ", "from . import ")
        source = source.replace("DESCRIPTOR, 'sc.game.telemetry.v1.", "DESCRIPTOR, 'proto.sc.game.telemetry.v1.")
        module.write_text(source, encoding="utf-8", newline="\n")

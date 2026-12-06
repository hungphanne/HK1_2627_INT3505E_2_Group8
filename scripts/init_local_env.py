"""Generate throwaway development credentials without printing them."""
import argparse
import secrets
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--output", type=Path, default=Path(".env"))
parser.add_argument("--gateway-port", type=int, default=8080,
                    metavar="PORT")
args = parser.parse_args()
if not 1 <= args.gateway_port <= 65535:
    parser.error("--gateway-port must be between 1 and 65535")
template = Path(__file__).resolve().parents[1] / ".env.example"
with args.output.open("x", encoding="utf-8") as output:
    for line in template.read_text(encoding="utf-8").splitlines():
        key, value = line.split("=", 1)
        if key == "GATEWAY_PORT":
            value = str(args.gateway_port)
        elif key == "GEMINI_API_KEY":
            value = ""
        else:
            value = value or secrets.token_hex(32)
        output.write(f"{key}={value}\n")
print(f"Wrote local environment file: {args.output}")

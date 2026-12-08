"""One-command launcher for NexTrace.

    python3 run.py                          set up if needed, then start the server
    python3 run.py --admin you@example.com  make that account the report admin, then start
    python3 run.py --demo                   add labelled sample incidents to the map, then start
    python3 run.py --clear-demo             remove the sample incidents, then start
    python3 run.py --setup                  set up only
    python3 run.py --test                   set up, then run the tests
    python3 run.py --port 8000              use another port

On Windows use `py run.py`. Each setup step is skipped when already done:
virtual environment and requirements, .env with locally generated keys, source
data, trained model.
"""

import argparse
import base64
import hashlib
import os
import secrets
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
VENV_PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
REQUIREMENTS = ROOT / "requirements.txt"
REQ_STAMP = VENV / ".requirements.sha256"
ENV_FILE = ROOT / ".env"
ENV_EXAMPLE = ROOT / ".env.example"
TRAINING_DATA = ROOT / "data" / "processed" / "training_data.csv"
PINCODE_DATA = ROOT / "data" / "processed" / "pincode_directory.json"
MODEL_FILES = [
    ROOT / "model" / "artifacts" / name
    for name in ("model.pkl", "label_mappings.json", "city_metadata.json", "model_metrics.json")
]
MIN_PYTHON = (3, 11)
HOST = "127.0.0.1"
DEFAULT_PORT = 5000

# Generated on this machine the first time; never committed (.env is gitignored).
GENERATED_KEYS = {
    "NEXTRACE_SECRET_KEY": lambda: secrets.token_hex(32),
    "NEXTRACE_PHONE_KEY": lambda: base64.urlsafe_b64encode(os.urandom(32)).decode(),
}
# Filled in by you when you want the matching feature.
OPTIONAL_KEYS = (
    "NEXTRACE_ADMIN_EMAILS",
    "TEXTBEE_API_KEY",
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_FROM_NUMBER",
    "GOOGLE_MAPS_API_KEY",
)


def step(message: str) -> None:
    print(f"\n==> {message}", flush=True)


def run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        sys.exit(f"Command failed (exit {result.returncode}): {' '.join(cmd)}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Set up and run NexTrace.")
    parser.add_argument("--admin", metavar="EMAIL", help="allow this account to add verified crime reports")
    demo = parser.add_mutually_exclusive_group()
    demo.add_argument("--demo", action="store_true", help="add labelled sample incidents to the crime map")
    demo.add_argument("--clear-demo", action="store_true", help="remove the sample incidents")
    parser.add_argument("--setup", action="store_true", help="set up only, do not start the server")
    parser.add_argument("--test", action="store_true", help="set up, then run the tests")
    parser.add_argument("--port", type=int, help=f"server port (default {DEFAULT_PORT}, or the next free one)")
    return parser.parse_args()


def ensure_venv() -> None:
    step("Python environment")
    if not VENV_PY.exists():
        print("creating .venv")
        run([sys.executable, "-m", "venv", str(VENV)])
    digest = hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()
    if REQ_STAMP.exists() and REQ_STAMP.read_text() == digest:
        print("requirements already installed")
        return
    print("installing requirements.txt (first run can take a few minutes)")
    run([str(VENV_PY), "-m", "pip", "install", "--quiet", "--upgrade", "pip"])
    run([str(VENV_PY), "-m", "pip", "install", "--quiet", "--prefer-binary", "-r", str(REQUIREMENTS)])
    REQ_STAMP.write_text(digest)


def _read_env() -> dict[str, int]:
    """name -> line number, for the assignments present in .env."""
    lines = ENV_FILE.read_text().splitlines()
    return {l.split("=", 1)[0].strip(): i for i, l in enumerate(lines) if "=" in l and not l.lstrip().startswith("#")}


def _set_env(name: str, value: str) -> None:
    lines = ENV_FILE.read_text().splitlines()
    position = _read_env().get(name)
    if position is None:
        lines.append(f"{name}={value}")
    else:
        lines[position] = f"{name}={value}"
    ENV_FILE.write_text("\n".join(lines) + "\n")


def _get_env(name: str) -> str:
    position = _read_env().get(name)
    if position is None:
        return ""
    return ENV_FILE.read_text().splitlines()[position].split("=", 1)[1].strip()


def ensure_env_file(admin: str | None) -> None:
    step("Configuration (.env)")
    if not ENV_FILE.exists():
        shutil.copyfile(ENV_EXAMPLE, ENV_FILE)
        print("created .env from .env.example")
    for name, make in GENERATED_KEYS.items():
        if not _get_env(name):
            _set_env(name, make())
            print(f"generated {name}")
    for name in OPTIONAL_KEYS:
        if name not in _read_env():
            _set_env(name, "")
    if admin:
        current = [e.strip().lower() for e in _get_env("NEXTRACE_ADMIN_EMAILS").split(",") if e.strip()]
        email = admin.strip().lower()
        if email not in current:
            _set_env("NEXTRACE_ADMIN_EMAILS", ",".join([*current, email]))
        print(f"admin account: {email} (sign up with this email, then open /admin/reports)")
    twilio = all(_get_env(n) for n in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"))
    if not (_get_env("TEXTBEE_API_KEY") or twilio):
        print("SMS: off (add TEXTBEE_API_KEY to .env to send real SMS for free; steps in README)")
    if not _get_env("GOOGLE_MAPS_API_KEY"):
        print("Maps: using OpenStreetMap (add GOOGLE_MAPS_API_KEY to .env to use Google Maps)")


def ensure_data() -> None:
    step("Data and model")
    if TRAINING_DATA.exists() and PINCODE_DATA.exists():
        print("source data already built")
    else:
        print("building data (downloads missing source files, needs internet once)")
        if not PINCODE_DATA.exists():
            run([str(VENV_PY), "etl/pincodes.py"])
        if not TRAINING_DATA.exists():
            run([str(VENV_PY), "etl/run_pipeline.py"])
    if all(p.exists() for p in MODEL_FILES):
        print("model already trained")
    else:
        print("training model")
        run([str(VENV_PY), "model/train.py"])


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex((HOST, port)) == 0


def choose_port(requested: int | None) -> int:
    if requested is not None:
        if _port_in_use(requested):
            sys.exit(f"Port {requested} is already in use.")
        return requested
    for port in range(DEFAULT_PORT, DEFAULT_PORT + 20):
        if not _port_in_use(port):
            return port
    sys.exit("No free port found; pass --port.")


def main() -> None:
    if sys.version_info < MIN_PYTHON:
        sys.exit(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ is required (found {sys.version.split()[0]}).")
    args = parse_args()

    ensure_venv()
    ensure_env_file(args.admin)
    ensure_data()

    flask = [str(VENV_PY), "-m", "flask", "--app", "app"]
    if args.test:
        step("Running tests")
        run([str(VENV_PY), "-m", "pytest", "-q"])
        return
    if args.demo or args.clear_demo:
        step("Sample incidents")
        run([*flask, "seed-sample-incidents" if args.demo else "clear-sample-incidents"])
    if args.setup:
        step("Setup complete. Start the app with: python3 run.py")
        return

    port = choose_port(args.port)
    step(f"Starting NexTrace at http://{HOST}:{port}  (Ctrl+C to stop)")
    run([*flask, "run", "--host", HOST, "--port", str(port)])


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")

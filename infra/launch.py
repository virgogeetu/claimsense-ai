"""Run app.py with the project's virtualenv Python, whichever `python` the CDK CLI found first.

cdk.json runs `python launch.py`. On many machines that `python` is the system interpreter, which doesn't have
aws-cdk-lib installed; this hands over to ../.venv (Windows or Linux/macOS layout) when it exists. Stdlib only.
"""
import os
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
venv = here.parent / ".venv"
candidates = [venv / "Scripts" / "python.exe", venv / "bin" / "python"]
python = next((str(p) for p in candidates if p.exists()), sys.executable)
sys.exit(subprocess.call([python, str(here / "app.py"), *sys.argv[1:]], cwd=here, env=os.environ.copy()))

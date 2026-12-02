import os
import subprocess
import sys
from pathlib import Path

def main():
    os.environ.setdefault("PYTHONUTF8","1")
    os.environ.setdefault("PYTHONIOENCODING","utf-8")
    os.environ["PYTHONDONTWRITEBYTECODE"]="1"
    suites = [[str(p)] for p in sorted(Path("tests").glob("test_*.py")) if p.name != "test_appraise.py"]
    source = "."
    subprocess.run([sys.executable, "-m", "coverage", "erase"],check=True)
    for suite in suites:
        subprocess.run([sys.executable, "-m", "coverage", "run", "--append", "--source="+source, *suite],check=True)
    subprocess.run([sys.executable, "-m", "coverage", "report", "--omit=*/tests/*,*/.venv/*,*/run_checks.py"],check=True)

if __name__ == "__main__":
    main()

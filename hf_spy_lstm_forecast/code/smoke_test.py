#!/usr/bin/env python3
"""Smoke test: runs the package inference on a SYNTHETIC close sequence, CPU only.

Exits 0 and prints PASS if the model loads from the package and produces a finite prediction.
No data download, no repo access beyond this package.
"""
import subprocess, sys
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent
synthetic = " ".join(str(600 + i * 0.5) for i in range(70))   # 70 synthetic closes, oldest first

r = subprocess.run([sys.executable, str(PKG / "code" / "infer_one_day.py"), "--closes"] + synthetic.split(),
                   capture_output=True, text=True)
print(r.stdout.strip())
if r.returncode != 0:
    print(r.stderr[-500:])
    print("FAIL")
    sys.exit(1)
out = r.stdout
assert "predicted next close" in out and "nan" not in out.lower(), "unexpected output"
print("PASS")

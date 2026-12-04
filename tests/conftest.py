import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for folder in ("combined_application/app", "benchmark", "individual_tests"):
    sys.path.insert(0, str(ROOT / folder))

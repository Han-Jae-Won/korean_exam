import os
import sys
import tempfile
from pathlib import Path

os.environ["EXAM_DATA"] = tempfile.mkdtemp()
for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "LLM_PROFILE"):
    os.environ.pop(k, None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

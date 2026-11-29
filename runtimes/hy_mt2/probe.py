import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))

import torch_probe  # noqa: E402

torch_probe.run(["transformers", "accelerate", "bitsandbytes"])

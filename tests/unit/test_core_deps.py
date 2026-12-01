import tomllib
from pathlib import Path

FORBIDDEN = (
    "torch", "transformers", "ctranslate2", "faster-whisper", "qwen", "omnivoice",
    "bitsandbytes", "llama-cpp", "onnxruntime",
)  # fmt: skip
REPO = Path(__file__).resolve().parents[2]


def test_core_dependencies_have_no_ai_libs() -> None:
    deps: list[str] = tomllib.loads((REPO / "pyproject.toml").read_text("utf-8"))["project"][
        "dependencies"
    ]
    assert not [d for d in deps if any(f in d.lower() for f in FORBIDDEN)]
    assert any(d.startswith("sqlalchemy") for d in deps)
    assert any(d.startswith("alembic") for d in deps)

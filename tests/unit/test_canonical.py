from pathlib import Path

from babelith.util.canonical import canonical_json
from babelith.util.hashing import config_hash, sha256_file, sha256_hex
from babelith.util.paths import default_workspace


def test_canonical_json_is_order_independent():
    assert canonical_json({"b": 1, "a": "ç"}) == canonical_json({"a": "ç", "b": 1})
    assert canonical_json({"a": "ç"}) == '{"a":"ç"}'.encode()


def test_config_hash_matches_canonical_sha():
    assert config_hash({"b": 1, "a": 2}) == sha256_hex(b'{"a":2,"b":1}')


def test_sha256_file_streams(tmp_path: Path):
    p = tmp_path / "aula 明.bin"
    p.write_bytes(b"x" * 10)
    assert sha256_file(p, chunk_size=3) == sha256_hex(b"x" * 10)


def test_default_workspace_env_override(tmp_path: Path):
    assert default_workspace({"BABELITH_WORKSPACE": str(tmp_path)}) == tmp_path
    assert default_workspace({"LOCALAPPDATA": "C:/X"}) == Path("C:/X/BABELITH")

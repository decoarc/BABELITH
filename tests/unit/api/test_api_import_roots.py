import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from babelith.api.state import ApiState
from babelith.config.settings import load_settings


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "aulas 明 🎨 ação"
    (r / "módulo 1").mkdir(parents=True)
    (r / "módulo 2").mkdir()
    (r / "módulo 1" / "01 introdução.mp4").write_bytes(b"x" * 10)
    (r / "02 cores.MKV").write_bytes(b"x" * 20)
    (r / "notas.txt").write_text("não é mídia", "utf-8")
    return r


def _add(client: TestClient, path: Path | str) -> int:
    r = client.post("/api/v1/import-roots", json={"path": str(path)})
    assert r.status_code == 200, r.text
    return next(x["index"] for x in r.json() if x["path"] == str(path))


def test_add_list_remove_root(client: TestClient, api_state: ApiState, root: Path) -> None:
    idx = _add(client, root)
    assert client.get("/api/v1/import-roots").json() == [
        {"index": idx, "path": str(root), "exists": True}
    ]
    assert load_settings(api_state.ctx.ws).ui.import_roots == [str(root)]  # persisted
    assert api_state.ctx.settings.ui.import_roots == [str(root)]  # live
    assert client.delete(f"/api/v1/import-roots/{idx}").status_code == 200
    assert client.get("/api/v1/import-roots").json() == []
    assert client.delete("/api/v1/import-roots/0").status_code == 404


@pytest.mark.parametrize("bad", ["relativa/pasta", "Z:/nao/existe/明", ""])
def test_bad_roots_are_refused(client: TestClient, bad: str) -> None:
    r = client.post("/api/v1/import-roots", json={"path": bad})
    assert (r.status_code, r.json()["code"]) == (400, "BAD_ROOT")


def test_file_is_not_a_root(client: TestClient, root: Path) -> None:
    r = client.post("/api/v1/import-roots", json={"path": str(root / "02 cores.MKV")})
    assert r.json()["code"] == "BAD_ROOT"


def test_root_inside_workspace_is_refused(client: TestClient, api_state: ApiState) -> None:
    for p in (api_state.ctx.ws.root, api_state.ctx.ws.exports_dir):
        assert (
            client.post("/api/v1/import-roots", json={"path": str(p)}).json()["code"] == "BAD_ROOT"
        )


def test_quoted_path_from_explorer_is_accepted(client: TestClient, root: Path) -> None:
    r = client.post("/api/v1/import-roots", json={"path": f'"{root}"'})
    assert r.status_code == 200, r.text
    assert [x["path"] for x in r.json()] == [str(root)]


def test_root_containing_workspace_is_refused(client: TestClient, api_state: ApiState) -> None:
    parent = api_state.ctx.ws.root.parent
    r = client.post("/api/v1/import-roots", json={"path": str(parent)})
    assert (r.status_code, r.json()["code"]) == (400, "BAD_ROOT")


def test_duplicate_root_is_refused(client: TestClient, root: Path) -> None:
    _add(client, root)
    r = client.post("/api/v1/import-roots", json={"path": str(root).upper()})
    assert r.json()["code"] == "BAD_ROOT"


def test_browse_lists_one_level_with_unicode(client: TestClient, root: Path) -> None:
    idx = _add(client, root)
    top = client.get(f"/api/v1/import-roots/{idx}/browse").json()
    assert top["rel"] == ""
    assert top["dirs"] == ["módulo 1", "módulo 2"]
    assert top["media"] == [{"name": "02 cores.MKV", "size": 20}]
    sub = client.get(f"/api/v1/import-roots/{idx}/browse", params={"rel": "módulo 1"}).json()
    assert sub["media"] == [{"name": "01 introdução.mp4", "size": 10}]


@pytest.mark.parametrize(
    "rel", ["..", "../x", "C:\\Windows", "/etc", "a/../../b", "\\\\server\\share", "módulo 1/.."]
)
def test_browse_rejects_escapes(client: TestClient, root: Path, rel: str) -> None:
    idx = _add(client, root)
    r = client.get(f"/api/v1/import-roots/{idx}/browse", params={"rel": rel})
    assert (r.status_code, r.json()["code"]) == (400, "BAD_PATH")


def test_browse_unknown_root_is_404(client: TestClient) -> None:
    assert client.get("/api/v1/import-roots/7/browse").status_code == 404


def test_browse_refuses_junction(client: TestClient, root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "fora"
    outside.mkdir()
    link = root / "atalho"
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                       capture_output=True, check=False)  # fmt: skip
    if r.returncode != 0:
        pytest.skip("sem permissão para criar junction")
    idx = _add(client, root)
    top = client.get(f"/api/v1/import-roots/{idx}/browse").json()
    assert "atalho" not in top["dirs"]
    r2 = client.get(f"/api/v1/import-roots/{idx}/browse", params={"rel": "atalho"})
    assert r2.json()["code"] == "BAD_PATH"


def test_preview_lists_media_recursively(client: TestClient, root: Path) -> None:
    idx = _add(client, root)
    r = client.post("/api/v1/imports/preview", json={"root_index": idx, "rel": ""}).json()
    assert [m["rel_path"] for m in r["items"]] == ["02 cores.MKV", "módulo 1/01 introdução.mp4"]
    assert r["total"] == 2
    flat = client.post("/api/v1/imports/preview",
                       json={"root_index": idx, "rel": "", "recursive": False}).json()  # fmt: skip
    assert flat["total"] == 1

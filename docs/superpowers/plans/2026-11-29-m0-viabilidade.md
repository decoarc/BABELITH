# BABELITH M0 — Viabilidade: Plano de Implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar o M0 da spec: `babelith doctor`, harness de benchmark, avaliação build vs integrate, comparação de candidatos (ASR, tradução, adaptação, TTS) e prova end-to-end de 10 min por idioma até MKV, com relatório e decisão de gate.

**Architecture:** Núcleo Python 3.12 (`src/babelith`) sem dependências de IA, com funções puras testáveis (métricas, checagens, timeline, mux) que sobrevivem ao M1+. Cada engine roda em um runtime isolado (`runtimes/<nome>/`, projeto `uv` próprio), invocado como subprocesso com request/response em arquivos JSON. Scripts `scripts/m0/*.py` orquestram as comparações e gravam registros de benchmark. No M0, um subprocesso por chamada é suficiente; o runtime persistente JSONL e o Job Object (ADR 017) ficam para o M1.

**Tech Stack:** Python 3.12 (CPython gerenciado por uv, não o Python do MSYS2), uv, Pydantic 2, Typer, PyYAML, psutil, httpx, numpy, soundfile, jiwer, opencc-python-reimplemented, num2words, pytest, Ruff, Pyright; FFmpeg/FFprobe; runtimes: faster-whisper, Qwen3-ASR, Hy-MT2 (Transformers), llama.cpp `llama-server`, OmniVoice, Qwen3-TTS.

**Spec:** `SPEC.md` (raiz do repositório; vai para `docs/SPEC.md` no M1). Seções relevantes: §2, §5.1–5.5.1, §5.6, §6, §12, §13 (linha M0), §17 pendências.

## Global Constraints

- Python do núcleo 3.12; runtimes de engine podem usar versões próprias, documentadas e fixadas (`uv.lock` por runtime).
- Zero APIs pagas, chaves ou serviços remotos; LLM somente em loopback (`127.0.0.1`/`localhost`/`::1`).
- Nenhum download de modelo, voz ou binário sem aprovação explícita do usuário, mostrando origem, revisão e tamanho antes. Runtimes rodam com `HF_HUB_OFFLINE=1` e `TRANSFORMERS_OFFLINE=1`; download é comando separado.
- Uma única engine GPU ativa por vez; confirmar liberação de VRAM antes da próxima.
- Timestamps inteiros em ms; intervalos semiabertos `[start_ms, end_ms)`.
- FFmpeg sempre por lista de argumentos (sem shell), com `-nostdin`; nunca `-y`; usar `-n`; saída final por arquivo temporário no mesmo diretório + `os.replace`, recusando destino existente.
- Originais nunca escritos; mídia, pesos, corpus e saídas ficam no workspace (`%LOCALAPPDATA%/BABELITH` ou `BABELITH_WORKSPACE`), fora do Git.
- Registros de benchmark não contêm texto de aula nem caminhos de mídia; só IDs e hashes.
- Métrica indisponível = `null` + motivo em `na_reasons`, nunca zero. Gate `NOT_RUN` ≠ `PASS`.
- RTF = wall-clock s / duração original s, incluindo load/unload e I/O no total; load registrado separadamente (`cold_start_s`).
- Testes unitários/integração não exigem GPU nem pesos; marcas `gpu`, `models`, `slow`, `manual`, `ffmpeg`; pulados são reportados.
- Verificação **sem** `rtk`: `uv run pytest`, `uv run ruff check`, `uv run ruff format --check`, `uv run pyright`; conferir exit code (`; echo "exit=$?"`). Git com `rtk git ...`.
- Exit codes da CLI: 0 sucesso, 2 entrada inválida, 3 dependência indisponível, 4 execução falhou/precisa intervenção.
- Defaults numéricos a medir (não validados): compressão > 2.4, `no_speech_prob` > 0.6 com `avg_logprob` < -1.0, pausa de sentença 700 ms, sentença máx. 15 000 ms, fala 5.5 sílabas/s, margem 0.95, tolerância 1.05, tolerância de duração do mux 100 ms.

## Review Focus

1. **Caminhos Windows com espaços, acentos e CJK** (`aula 1 — 明暗交界线 ação.mkv`) em FFprobe, extração, mux e invocação de runtime: devem funcionar como um caminho ASCII. O teste fica nas Tasks 6 e 14.
2. **Runtime que trava, morre sem escrever o resultado ou polui o stdout**: o harness deve devolver um erro tipado com o final do stderr, nunca travar nem aceitar saída parcial. Teste na Task 4.
3. **Amostra sem fala ou com silêncio longo**: ASR com lista vazia é resultado válido, a SRT vazia é escrita, a timeline sai só com silêncio e nada é sintetizado. Testes nas Tasks 7 e 14.
4. **VRAM não liberada entre engines** (processo órfão, ou o ~1,1 GB já ocupado por outro programa): o e2e espera a liberação relativa ao baseline e falha com diagnóstico em vez de sofrer OOM na engine seguinte. Teste na Task 5.
5. **Mandarim em script tradicional ou misto e sem pontuação**: as métricas e a segmentação em sentenças não podem penalizar 細節 contra 细节 nem gerar uma sentença de 5 min. Testes nas Tasks 8 e 10.

---

### Task 0: Pré-condições do ambiente (manual, com o usuário)

**Files:** nenhum.

- [ ] **Step 1: Mover o repositório para fora do OneDrive.** O usuário move `C:\Users\ander\OneDrive\Documents\DEV\BABELITH` para `C:\dev\babelith` (spec §2). O repo ainda não tem commits, então a cópia simples da pasta (incluindo `.git`) basta. Abrir a sessão seguinte no novo caminho.
- [ ] **Step 2: Instalar o FFmpeg** (ausente hoje), com aprovação do usuário: `winget install --id Gyan.FFmpeg -e`. Reabrir o shell.
  Verificar: `ffmpeg -hide_banner -version` e `ffprobe -hide_banner -version` imprimem a versão.
- [ ] **Step 3: Fixar o Python do uv.** O `python` do PATH é o MSYS2/mingw, incompatível com wheels CUDA. Rodar `uv python install 3.12`.
  Verificar: `uv python find 3.12` aponta para um CPython gerenciado pelo uv, não `C:\msys64\...`.
- [ ] **Step 4: Medir o disco livre** do volume do workspace e anotar para a Task 16 (spec §17c).

### Task 1: Scaffold do projeto e CLI mínima

**Files:**
- Create: `pyproject.toml`, `.python-version` (`3.12`), `.gitignore`, `README.md`, `src/babelith/__init__.py`, `src/babelith/cli.py`, `tests/conftest.py`, `tests/unit/test_cli.py`

**Interfaces:**
- Produces: pacote `babelith`, `babelith.__version__ = "0.0.1"`, `babelith.cli.app` (Typer), script `babelith` em `[project.scripts]`.

- [ ] **Step 1: Criar o `pyproject.toml`.** Build `hatchling`, layout `src/`, `requires-python = ">=3.12,<3.13"`. Deps: `pydantic>=2`, `typer`, `pyyaml`, `psutil`, `httpx`, `numpy`, `soundfile`, `jiwer`, `opencc-python-reimplemented`, `num2words`. Grupo dev: `pytest`, `ruff`, `pyright`. Pytest: `markers = gpu, models, slow, manual, ffmpeg` e `addopts = "-m 'not gpu and not models and not manual' -rs"`. Ruff com line-length 100; Pyright `strict` em `src/`.
- [ ] **Step 2: Criar o `.gitignore`** com `.venv/`, `runtimes/*/.venv/`, `workspace/`, `*.wav`, `*.mkv`, `*.mp4`, `*.gguf`, `*.safetensors`, `__pycache__/`, `.pytest_cache/`.
- [ ] **Step 3: Escrever o teste que falha**

```python
from typer.testing import CliRunner
from babelith.cli import app

def test_version_prints_package_version():
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == "0.0.1"
```

- [ ] **Step 4:** `uv sync` e `uv run pytest tests/unit/test_cli.py -v`. Esperado: FAIL (módulo inexistente).
- [ ] **Step 5:** Implementar `app` com o comando `version`.
- [ ] **Step 6:** `uv run pytest -v; echo "exit=$?"` → exit=0; `uv run ruff check; echo "exit=$?"` → 0; `uv run pyright; echo "exit=$?"` → 0.
- [ ] **Step 7: Commit**

```bash
rtk git add pyproject.toml uv.lock .python-version .gitignore README.md src tests SPEC.md docs/superpowers
rtk git commit -m "chore: scaffold babelith core package and CLI"
```

### Task 2: Utilitários de hash/paths e registro de benchmark

**Files:**
- Create: `src/babelith/util/{__init__,canonical,hashing,paths}.py`, `src/babelith/bench/{__init__,records,corpus}.py`
- Test: `tests/unit/test_canonical.py`, `tests/unit/test_records.py`, `tests/unit/test_corpus.py`

**Interfaces:**
- Produces:
  - `canonical_json(obj: Any) -> bytes` (chaves ordenadas, sem espaços, UTF-8, `ensure_ascii=False`)
  - `sha256_hex(data: bytes) -> str`
  - `config_hash(config: Mapping[str, Any]) -> str`
  - `sha256_file(path: Path, chunk_size: int = 1 << 20) -> str`
  - `default_workspace(env: Mapping[str, str] | None = None) -> Path`: `BABELITH_WORKSPACE` ou `%LOCALAPPDATA%/BABELITH`
  - `RunRecord` (Pydantic, `extra="forbid"`). Campos: `run_id, corpus_hash, sample_id, duration_s, locale, stage, engine_id, model_revision, config_hash, cold_start_s, wall_s, rtf, peak_vram_mb, peak_ram_mb, disk_peak_bytes, metrics: dict[str, float | int | str | None], errors: list[str], notes: str, na_reasons: dict[str, str], created_at`. Todo campo numérico opcional exige uma chave em `na_reasons` quando é `None`.
  - `new_run_id() -> str` (`m0-<UTC yyyymmddThhmmss>-<6 hex>`)
  - `compute_rtf(wall_s: float, duration_s: float) -> float`
  - `append_record(record: RunRecord, jsonl_path: Path, csv_path: Path) -> None`: cria o cabeçalho do CSV se ausente; `metrics`/`na_reasons`/`errors` são serializados como JSON na célula
  - `CorpusSample(id, path, locale, kind: Literal["en_10min","zh_10min","hard_10min","long"], split: Literal["tune","eval"], reference: Path | None)`, `Corpus(samples)`, `Corpus.get(sample_id) -> CorpusSample`, `load_corpus(path: Path) -> Corpus` (YAML), `corpus_hash(corpus: Corpus, hashes: Mapping[str, str]) -> str` = `sha256_hex(canonical_json(sorted hashes)))`

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_canonical_json_is_order_independent():
    assert canonical_json({"b": 1, "a": "ç"}) == canonical_json({"a": "ç", "b": 1})
    assert canonical_json({"a": "ç"}) == '{"a":"ç"}'.encode()

def test_rtf_and_invalid_duration():
    assert compute_rtf(90.0, 180.0) == 0.5
    with pytest.raises(ValueError):
        compute_rtf(1.0, 0.0)

def test_missing_metric_requires_reason():
    with pytest.raises(ValidationError):
        make_record(peak_vram_mb=None, na_reasons={})
    rec = make_record(peak_vram_mb=None, na_reasons={"peak_vram_mb": "nvidia-smi ausente"})
    assert rec.peak_vram_mb is None

def test_append_record_writes_jsonl_and_csv(tmp_path):
    append_record(make_record(), tmp_path / "r.jsonl", tmp_path / "r.csv")
    append_record(make_record(), tmp_path / "r.jsonl", tmp_path / "r.csv")
    assert len((tmp_path / "r.jsonl").read_text("utf-8").splitlines()) == 2
    assert len((tmp_path / "r.csv").read_text("utf-8").splitlines()) == 3  # header + 2

def test_default_workspace_env_override(tmp_path):
    assert default_workspace({"BABELITH_WORKSPACE": str(tmp_path)}) == tmp_path
    assert default_workspace({"LOCALAPPDATA": "C:/X"}) == Path("C:/X/BABELITH")

def test_corpus_hash_independent_of_order():
    assert corpus_hash(c, {"a": "1", "b": "2"}) == corpus_hash(c, {"b": "2", "a": "1"})
```

(`make_record(**overrides)` é um helper do próprio arquivo de teste que preenche um `RunRecord` válido.)

- [ ] **Step 2:** `uv run pytest tests/unit -v`. Esperado: FAIL (import).
- [ ] **Step 3:** Implementar os módulos com as assinaturas acima. A regra de `na_reasons` vai num `model_validator(mode="after")`.
- [ ] **Step 4:** `uv run pytest -v; echo "exit=$?"` → 0; `uv run pyright; echo "exit=$?"` → 0.
- [ ] **Step 5: Commit:** `rtk git add src tests && rtk git commit -m "feat: hashing utils and benchmark run records"`

### Task 3: `babelith doctor` (checagens de ambiente)

**Files:**
- Create: `src/babelith/doctor/{__init__,models,checks,run}.py`
- Modify: `src/babelith/cli.py` (comando `doctor`)
- Test: `tests/unit/test_doctor_checks.py`, `tests/unit/test_cli_doctor.py`

**Interfaces:**
- Consumes: `default_workspace`.
- Produces:
  - `CheckStatus` (StrEnum `PASS|WARN|FAIL|NOT_RUN`)
  - `CheckResult(id: str, status, code: str | None, message: str, data: dict[str, Any])`
  - `DoctorReport(schema_version: Literal[1], created_at, checks: list[CheckResult])` com a property `overall` (`FAIL` > `WARN` > `PASS`; `NOT_RUN` não conta como PASS no texto)
  - `check_python() -> CheckResult`
  - `check_binary(name: str, runner: Callable[[list[str]], subprocess.CompletedProcess[str]] = _run) -> CheckResult`: executa `[name, "-hide_banner", "-version"]` e extrai a versão e a linha `configuration:`; se ausente, `FAIL`/`DEPENDENCY_MISSING`
  - `check_disk(path: Path, warn_below_gb: float = 30.0) -> CheckResult`
  - `check_sync_folders(paths: Mapping[str, Path], env: Mapping[str, str]) -> CheckResult`: `WARN`/`SYNC_FOLDER` se algum caminho estiver sob `env["OneDrive"|"OneDriveConsumer"|"OneDriveCommercial"]` ou tiver componente `OneDrive*`, `Dropbox`, `Google Drive`, `My Drive`
  - `check_nvidia_smi(runner=_run) -> CheckResult`: consulta `name,driver_version,memory.total,memory.used`; se ausente, `WARN`/`GPU_NOT_FOUND`
  - `run_doctor(workspace: Path, repo_root: Path, include_runtimes: bool) -> DoctorReport`
  - CLI: `babelith doctor [--json] [--runtimes]`; exit 3 se houver algum `FAIL`, senão 0

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_sync_folder_detected():
    env = {"OneDrive": r"C:\Users\ander\OneDrive"}
    r = check_sync_folders({"repo": Path(r"C:\Users\ander\OneDrive\Documents\DEV\BABELITH")}, env)
    assert r.status is CheckStatus.WARN and r.code == "SYNC_FOLDER"
    assert check_sync_folders({"repo": Path(r"C:\dev\babelith")}, env).status is CheckStatus.PASS

def test_missing_ffmpeg_fails_with_code():
    def runner(cmd): raise FileNotFoundError(cmd[0])
    r = check_binary("ffmpeg", runner=runner)
    assert r.status is CheckStatus.FAIL and r.code == "DEPENDENCY_MISSING"

def test_ffmpeg_version_parsed():
    out = "ffmpeg version 8.0-full_build-www.gyan.dev Copyright\nconfiguration: --enable-gpl\n"
    r = check_binary("ffmpeg", runner=lambda c: subprocess.CompletedProcess(c, 0, out, ""))
    assert r.data["version"] == "8.0-full_build-www.gyan.dev"
    assert r.data["configuration"] == "--enable-gpl"

def test_nvidia_smi_parsed():
    out = "NVIDIA GeForce RTX 4070 Laptop GPU, 610.62, 8188, 1174\n"
    r = check_nvidia_smi(runner=lambda c: subprocess.CompletedProcess(c, 0, out, ""))
    assert r.data == {"name": "NVIDIA GeForce RTX 4070 Laptop GPU", "driver": "610.62",
                      "memory_total_mb": 8188, "memory_used_mb": 1174}

def test_doctor_json_exit_code_3_on_fail(monkeypatch): ...
    # monkeypatch run_doctor para retornar um FAIL; invoke ["doctor","--json"]
    # assert exit_code == 3 e json.loads(stdout)["checks"][0]["status"] == "FAIL"
```

- [ ] **Step 2:** Rodar → FAIL.
- [ ] **Step 3:** Implementar. A checagem de pastas sincronizadas cobre `repo`, `workspace` e `models`. A saída humana sai em tabela PT-BR; `--json` emite `DoctorReport.model_dump_json()`.
- [ ] **Step 4:** Testes, ruff e pyright → exit 0. Depois rodar de verdade `uv run babelith doctor`. Esperado: FFmpeg PASS (após a Task 0), GPU PASS com `memory_used_mb` e nenhum `SYNC_FOLDER` (se o repo foi movido).
- [ ] **Step 5: Commit:** `feat: babelith doctor environment checks`

### Task 4: Invocação de runtimes isolados + probe de GPU no doctor

**Files:**
- Create: `runtimes/_common/rt_common.py` (stdlib apenas), `src/babelith/runtimes/{__init__,invoke}.py`, `src/babelith/doctor/runtime_check.py`
- Create (fakes de teste): `tests/fixtures/runtimes/fake/{ok.py,noisy.py,hang.py,crash.py,noout.py}`
- Modify: `src/babelith/doctor/run.py` (inclui runtimes com `--runtimes`)
- Test: `tests/integration/test_invoke.py`, `tests/unit/test_runtime_check.py`

**Interfaces:**
- Produces:
  - `rt_common.protect_stdout() -> None`: chamada antes de importar bibliotecas de IA; faz `sys.stdout = sys.stderr` e redireciona o fd 1 para o fd 2
  - `rt_common.read_request(path: Path) -> dict`
  - `rt_common.write_result(path: Path, obj: dict) -> None` (escreve `.tmp`, depois `os.replace`)
  - `rt_common.Stopwatch` (context manager, `.elapsed_s`)
  - Contrato de script de runtime: `python <script> --request <req.json> --out <out.json>`; os scripts fazem `sys.path.insert(0, <runtimes/_common>)`
  - `RuntimeInvocationError` (base), `RuntimeTimeout`, `RuntimeCrashed(returncode, stderr_tail)`, `RuntimeOutputInvalid(reason)`
  - `RuntimeResult(output: dict[str, Any], wall_s: float, stderr_log: Path, pid: int)`
  - `build_runtime_env(workspace: Path, base_env: Mapping[str, str]) -> dict[str, str]`: adiciona `HF_HOME=<ws>/models/hf`, `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`
  - `run_runtime(runtime: str, script: str, request: Mapping[str, Any], work_dir: Path, workspace: Path, timeout_s: float, runtimes_root: Path, launcher: Sequence[str] | None = None, on_start: Callable[[int], None] | None = None) -> RuntimeResult`. O launcher padrão é `["uv", "run", "--project", str(runtimes_root / runtime), "--frozen", "python"]`; o stderr vai para `work_dir/stderr.log`; no timeout, mata a árvore via `psutil` (filhos primeiro); `on_start(pid)` serve para o sampler da Task 5
  - `check_runtime(name: str, runtimes_root: Path, workspace: Path, timeout_s: float = 180) -> CheckResult`: executa `probe.py`. Sem `uv.lock`/`.venv`, dá `NOT_RUN` ("runtime não provisionado"); com `kernel_ok`, dá `PASS` e `data` = saída do probe; caso contrário, `FAIL`/`ENGINE_INCOMPATIBLE`
  - Saída esperada de `probe.py`: `{"kernel_ok": bool, "device": str|None, "library_versions": {..}, "cuda_runtime": str|None, "cudnn": str|None, "elapsed_s": float, "error": str|None}`

- [ ] **Step 1: Escrever os testes que falham** (launcher = `[sys.executable]`, scripts fake)

```python
def test_ok_runtime_returns_output(tmp_path): # ok.py copia request["x"] para out
    r = run_runtime("fake", "ok.py", {"x": "明暗 ação"}, tmp_path, tmp_path, 30, FAKES, launcher=[sys.executable])
    assert r.output == {"x": "明暗 ação"}

def test_stdout_pollution_does_not_break_protocol(tmp_path): # noisy.py: print() antes e depois de protect_stdout
    assert run_runtime("fake", "noisy.py", {}, tmp_path, tmp_path, 30, FAKES, launcher=[sys.executable]).output == {"ok": True}

def test_hang_times_out_and_kills_tree(tmp_path): # hang.py inicia um filho que dorme 600 s
    with pytest.raises(RuntimeTimeout):
        run_runtime("fake", "hang.py", {}, tmp_path, tmp_path, 2, FAKES, launcher=[sys.executable])
    assert not any(p.cmdline()[-1:] == ["child-sleeper"] for p in psutil.process_iter())

def test_crash_reports_stderr_tail(tmp_path): # crash.py escreve "boom" no stderr e sai com 3
    with pytest.raises(RuntimeCrashed) as e: ...
    assert e.value.returncode == 3 and "boom" in e.value.stderr_tail

def test_exit_zero_without_output_is_invalid(tmp_path):
    with pytest.raises(RuntimeOutputInvalid): ...  # noout.py

def test_runtime_env_is_offline(tmp_path):
    env = build_runtime_env(tmp_path, {})
    assert env["HF_HUB_OFFLINE"] == "1" and env["TRANSFORMERS_OFFLINE"] == "1"
    assert env["HF_HOME"] == str(tmp_path / "models" / "hf")

def test_unprovisioned_runtime_is_not_run(tmp_path):
    (tmp_path / "x").mkdir(); (tmp_path / "x" / "probe.py").write_text("")
    assert check_runtime("x", tmp_path, tmp_path).status is CheckStatus.NOT_RUN
```

- [ ] **Step 2:** Rodar → FAIL.
- [ ] **Step 3:** Implementar `rt_common.py`, `invoke.py` e `runtime_check.py`. Mapear `FileNotFoundError` do launcher para `RuntimeCrashed(returncode=-1, stderr_tail="launcher não encontrado")`.
- [ ] **Step 4:** `uv run pytest -v; echo "exit=$?"` → 0 (inclui `tests/integration`).
- [ ] **Step 5: Commit:** `feat: isolated runtime invocation and doctor runtime probe`

### Task 5: Amostragem de recursos e liberação de VRAM

**Files:**
- Create: `src/babelith/bench/sampler.py`
- Test: `tests/unit/test_sampler.py`

**Interfaces:**
- Produces:
  - `nvidia_smi_memory_used_mb() -> int | None`. Mede a memória da GPU inteira; a limitação ("inclui outros consumidores") vai em `notes`
  - `process_tree_rss_mb(pid: int) -> int | None`: soma o RSS do processo e dos filhos via psutil
  - `SamplerResult(peak_vram_mb: int | None, peak_ram_mb: int | None, baseline_vram_mb: int | None, samples: int, interval_s: float)`
  - `ResourceSampler(gpu_query: Callable[[], int | None] = nvidia_smi_memory_used_mb, rss_query: Callable[[], int | None] | None = None, interval_s: float = 0.5)`: context manager em thread; `.attach_pid(pid)` define o `rss_query`; `.result: SamplerResult`. `baseline_vram_mb` é a primeira leitura antes de `attach_pid`
  - `wait_for_vram_release(gpu_query, baseline_mb: int, tolerance_mb: int = 300, timeout_s: float = 30.0, poll_s: float = 0.5) -> bool`

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_sampler_records_peaks():
    vals = iter([1174, 3000, 5200, 4000] + [4000] * 100)
    with ResourceSampler(gpu_query=lambda: next(vals), rss_query=lambda: 900, interval_s=0.01) as s:
        time.sleep(0.1)
    assert s.result.peak_vram_mb == 5200 and s.result.baseline_vram_mb == 1174
    assert s.result.peak_ram_mb == 900

def test_sampler_without_gpu_reports_none():
    with ResourceSampler(gpu_query=lambda: None, interval_s=0.01) as s: time.sleep(0.03)
    assert s.result.peak_vram_mb is None

def test_vram_release_relative_to_baseline():
    seq = iter([5000, 3000, 1400])
    assert wait_for_vram_release(lambda: next(seq), baseline_mb=1174, tolerance_mb=300, timeout_s=5, poll_s=0.01)

def test_vram_never_released_returns_false():
    assert not wait_for_vram_release(lambda: 5000, 1174, timeout_s=0.05, poll_s=0.01)
```

- [ ] **Step 2:** Rodar → FAIL. **Step 3:** Implementar. **Step 4:** Testes → exit 0.
- [ ] **Step 5: Commit:** `feat: resource sampler and VRAM release wait`

### Task 6: Mídia: probe, seleção de faixa e extração

**Files:**
- Create: `src/babelith/media/{__init__,ffprobe,extract}.py`, `tests/fixtures/media.py` (gera fixtures via FFmpeg em `tmp_path_factory`)
- Test: `tests/integration/test_media.py`

**Interfaces:**
- Produces:
  - `StreamInfo(index: int, codec_type: str, codec_name: str, language: str | None, default: bool, channels: int | None, sample_rate: int | None, start_time_ms: int | None)`
  - `ProbeResult(duration_ms: int, format_name: str, streams: list[StreamInfo], raw: dict)`
  - `probe(path: Path) -> ProbeResult`: `ffprobe -v error -print_format json -show_format -show_streams`
  - `NoAudioStream(Exception)` com `code = "NO_AUDIO_STREAM"`
  - `select_audio_stream(p: ProbeResult, override: int | None = None) -> StreamInfo`: a primeira faixa de áudio `default`, senão a primeira de áudio
  - `build_extract_args(src: Path, dst: Path, stream_index: int, sample_rate: int, channels: int, start_ms: int | None = None, duration_ms: int | None = None) -> list[str]`: gera `pcm_s16le`, com `-map 0:<stream_index>`, `-n` e `-nostdin`
  - `extract_audio(src, dst, stream_index, sample_rate, channels, start_ms=None, duration_ms=None) -> Path`: recusa `dst` existente e `src == dst`
  - Fixtures pytest (marcadas `ffmpeg`, puladas se o FFmpeg faltar): `sine_wav` (3 s, 440 Hz), `silence_wav` (5 s), `video_with_audio` (testsrc 3 s H.264 + AAC, nome `aula 1 — 明暗交界线 ação.mp4`), `video_no_audio`

- [ ] **Step 1: Escrever os testes que falham**

```python
@pytest.mark.ffmpeg
def test_probe_unicode_path(video_with_audio):
    p = probe(video_with_audio)
    assert abs(p.duration_ms - 3000) <= 50
    assert select_audio_stream(p).codec_type == "audio"

@pytest.mark.ffmpeg
def test_no_audio_stream(video_no_audio):
    with pytest.raises(NoAudioStream):
        select_audio_stream(probe(video_no_audio))

@pytest.mark.ffmpeg
def test_extract_16k_mono(video_with_audio, tmp_path):
    out = extract_audio(video_with_audio, tmp_path / "a ç 明.wav", 1, 16000, 1)
    info = soundfile.info(out)
    assert (info.samplerate, info.channels) == (16000, 1)
    assert abs(info.frames - 48000) <= 160

@pytest.mark.ffmpeg
def test_extract_refuses_existing(video_with_audio, tmp_path):
    (tmp_path / "x.wav").write_bytes(b"")
    with pytest.raises(FileExistsError):
        extract_audio(video_with_audio, tmp_path / "x.wav", 1, 16000, 1)

def test_extract_args_have_no_overwrite_and_map():
    args = build_extract_args(Path("in.mkv"), Path("o.wav"), 2, 16000, 1, start_ms=1500, duration_ms=2000)
    assert "-y" not in args and "-n" in args and ["-map", "0:2"] == args[args.index("-map"):args.index("-map") + 2]
    assert ["-ss", "1.500"] == args[args.index("-ss"):args.index("-ss") + 2]
```

- [ ] **Step 2:** Rodar → FAIL. **Step 3:** Implementar. **Step 4:** `uv run pytest -m "ffmpeg or not ffmpeg" -v; echo "exit=$?"` → 0.
- [ ] **Step 5: Commit:** `feat: ffprobe parsing and audio extraction`

### Task 7: Contrato ASR, SRT e detectores de alucinação

**Files:**
- Create: `src/babelith/asr/{__init__,schema,hallucination}.py`, `src/babelith/subtitles/{__init__,srt}.py`, `config/asr/phantom_phrases.yaml`
- Test: `tests/unit/test_asr_schema.py`, `tests/unit/test_srt.py`, `tests/unit/test_hallucination.py`

**Interfaces:**
- Produces:
  - `ASRWord(start_ms: int, end_ms: int, word: str, probability: float | None)`
  - `ASRSegment(start_ms: int, end_ms: int, text: str, avg_logprob: float | None, compression_ratio: float | None, no_speech_prob: float | None, words: list[ASRWord] | None)`: valida `0 <= start_ms <= end_ms`
  - `ASRResult(schema_version: Literal[1], engine_id, engine_version, model_id, model_revision, device, compute_type: str | None, params: dict, language_detected: str | None, language_probability: float | None, audio_duration_ms: int, timing_granularity: Literal["segment","word","char"], load_s: float, infer_s: float, segments: list[ASRSegment])`: `extra="forbid"`, segmentos ordenados e dentro de `audio_duration_ms`
  - `Cue(start_ms: int, end_ms: int, text: str)`, `format_srt_timestamp(ms: int) -> str`, `render_srt(cues: Sequence[Cue]) -> str`, `write_srt(cues, path: Path) -> None`: UTF-8 sem BOM, `\n`; rejeita cue com `end <= start` ou fora de ordem
  - `HallucinationFlag` (StrEnum `COMPRESSION`, `REPEAT`, `PHANTOM`, `LOW_CONFIDENCE_NO_SPEECH`, `TEXT_IN_SILENCE`)
  - `HallucinationThresholds(compression_ratio: float = 2.4, no_speech_prob: float = 0.6, avg_logprob: float = -1.0, min_speech_overlap: float = 0.2, repeat_min: int = 3)`
  - `compression_ratio(text: str) -> float` (= `len(utf8) / len(zlib.compress(utf8))`)
  - `has_repeated_ngram(text: str, locale: str, min_repeats: int = 3) -> bool`: n-grama de 3 palavras, ou 4 caracteres para `zh*`, repetido consecutivamente
  - `load_phantom_phrases(path: Path) -> dict[str, list[str]]`
  - `flag_segments(segments: Sequence[ASRSegment], locale: str, phantoms: Mapping[str, Sequence[str]], speech_intervals: Sequence[tuple[int, int]] | None = None, t: HallucinationThresholds = HallucinationThresholds()) -> dict[int, list[HallucinationFlag]]`: índice do segmento → flags; segmentos sem flag não aparecem; as frases-fantasma são buscadas pelo prefixo de idioma do locale (`pt-BR` → `pt`, `zh-CN` → `zh`); `TEXT_IN_SILENCE` só é avaliado quando `speech_intervals` não é `None` (sobreposição com fala < `min_speech_overlap`)
- `phantom_phrases.yaml`: `en: [thanks for watching, please subscribe]`, `pt: [obrigado por assistir, inscreva-se no canal]`, `zh: [请订阅, 谢谢观看, 字幕由]`, comparados por substring após minúsculas e NFKC.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_srt_timestamp_format():
    assert format_srt_timestamp(3_723_004) == "01:02:03,004"

def test_render_srt_unicode_and_empty():
    assert render_srt([]) == ""
    assert render_srt([Cue(0, 1500, "先看大形")]) == "1\n00:00:00,000 --> 00:00:01,500\n先看大形\n\n"

def test_srt_rejects_out_of_order():
    with pytest.raises(ValueError):
        render_srt([Cue(2000, 3000, "b"), Cue(0, 1000, "a")])

def test_empty_asr_result_is_valid():
    assert ASRResult.model_validate({**BASE, "segments": []}).segments == []

def test_asr_segment_out_of_bounds_rejected():
    with pytest.raises(ValidationError):
        ASRResult.model_validate({**BASE, "audio_duration_ms": 1000, "segments": [seg(500, 1500)]})

def test_repetition_loop_flagged():
    text = "and then you paint and then you paint and then you paint and then you paint"
    assert has_repeated_ngram(text, "en")
    assert not has_repeated_ngram("first the big shapes then the details", "en")
    assert has_repeated_ngram("画细节画细节画细节画细节", "zh-CN")

def test_flags():
    phantoms = {"pt": ["obrigado por assistir"]}
    segs = [seg(0, 2000, "Obrigado por assistir!"), seg(10_000, 12_000, "texto", no_speech_prob=0.9, avg_logprob=-1.5),
            seg(20_000, 22_000, "fala normal")]
    flags = flag_segments(segs, "pt-BR", phantoms, speech_intervals=[(0, 2000), (20_000, 22_000)])
    assert flags[0] == [HallucinationFlag.PHANTOM]
    assert set(flags[1]) == {HallucinationFlag.LOW_CONFIDENCE_NO_SPEECH, HallucinationFlag.TEXT_IN_SILENCE}
    assert 2 not in flags
```

(`BASE` e `seg(...)` são helpers do arquivo de teste.)

- [ ] **Step 2:** Rodar → FAIL. **Step 3:** Implementar. **Step 4:** Testes, ruff e pyright → exit 0.
- [ ] **Step 5: Commit:** `feat: ASR result contract, SRT writer and hallucination detectors`

### Task 8: Métricas de texto, glossário e checagens de preservação

**Files:**
- Create: `src/babelith/quality/{__init__,text_metrics,checks}.py`, `src/babelith/glossary.py`, `src/babelith/bench/asr_scoring.py`, `config/glossaries/digital-painting-en-zh-ptbr.yaml` (exemplo da spec §5.3)
- Test: `tests/unit/test_text_metrics.py`, `tests/unit/test_checks.py`, `tests/unit/test_glossary.py`, `tests/unit/test_asr_scoring.py`

**Interfaces:**
- Produces:
  - `normalize_text(text: str, locale: str) -> str`: NFKC, minúsculas, remove pontuação Unicode (`P*`) e colapsa espaços; para `zh*`, converte para simplificado via OpenCC `t2s` e remove todos os espaços
  - `wer(ref: str, hyp: str, locale: str) -> float`, `cer(ref: str, hyp: str, locale: str) -> float` (via jiwer, após `normalize_text`)
  - `error_rate(ref, hyp, locale) -> tuple[Literal["wer","cer"], float]`: CER para `zh*`, WER para os demais
  - `GlossaryEntry(source, source_locale, preferred, notes: str | None = None)`, `Glossary(id, version, locale, entries)` com a property `content_hash`, e `load_glossary(path: Path) -> Glossary`
  - `Violation(code: Literal["NUMBER_MISSING","NUMBER_ADDED","NEGATION_MISSING","GLOSSARY_MISSING","GLOSSARY_ADDED"], detail: str)`
  - `extract_numbers(text: str) -> Counter[str]`: regex `\d+(?:[.,]\d+)?`, vírgula normalizada para ponto
  - `PT_NEGATIONS = frozenset({"não","nunca","nem","sem","nenhum","nenhuma","jamais","ninguém","nada"})`
  - `check_preservation(reference: str, candidate: str, glossary: Glossary | None) -> list[Violation]`: compara o multiset de números (faltando/sobrando), a contagem de negações (`candidate >= reference`) e os termos `preferred` (os presentes em `reference` devem estar em `candidate`; um termo do glossário em `candidate` que não está em `reference` dá `GLOSSARY_ADDED`), sem diferenciar maiúsculas
  - `RefWindow(start_ms, end_ms, text)`, `load_reference(path: Path) -> list[RefWindow]` (YAML `windows:`), `hyp_text_in_window(segments: Sequence[ASRSegment], start_ms: int, end_ms: int) -> str`: concatena, em ordem, os segmentos cujo ponto médio cai em `[start, end)`

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_wer_basic():
    assert wer("o gato preto", "o gato branco", "pt-BR") == pytest.approx(1 / 3)

def test_cer_ignores_script_and_punctuation():
    assert cer("先看大形，再画细节。", "先看大形再畫細節", "zh-CN") == 0.0
    assert cer("先看大形", "先看大型", "zh-CN") == pytest.approx(0.25)

def test_number_violation():
    v = check_preservation("Use 3 camadas e 2 pincéis", "Use 3 camadas e dois pincéis", None)
    assert [x.code for x in v] == ["NUMBER_MISSING"]

def test_decimal_comma_equivalence():
    assert check_preservation("opacidade 2,5", "opacidade 2.5", None) == []

def test_negation_missing():
    v = check_preservation("Não misture as cores agora.", "Misture as cores depois.", None)
    assert [x.code for x in v] == ["NEGATION_MISSING"]

def test_glossary_rules(glossary):
    ok = check_preservation("Ajuste a temperatura de cor.", "Ajuste a temperatura de cor.", glossary)
    assert ok == []
    v = check_preservation("Ajuste a temperatura de cor.", "Ajuste o tom.", glossary)
    assert [x.code for x in v] == ["GLOSSARY_MISSING"]

def test_hyp_text_in_window_uses_midpoint():
    segs = [seg(0, 1000, "a"), seg(900, 2100, "b"), seg(2500, 4000, "c")]
    assert hyp_text_in_window(segs, 1000, 3000) == "b"
```

- [ ] **Step 2:** Rodar → FAIL. **Step 3:** Implementar. **Step 4:** Testes → exit 0.
- [ ] **Step 5: Commit:** `feat: WER/CER, glossary loader and preservation checks`

### Task 9: Avaliação build vs integrate (manual, pode correr em paralelo às Tasks 10+)

**Files:**
- Create: `docs/benchmarks/M0-build-vs-integrate.md`

- [ ] **Step 1: Criar o documento** com uma tabela por ferramenta (pyVideoTrans, VideoLingo, SoniTranslate). Colunas: versão/commit, licença do código, os seis critérios da spec §12.1 (SIM/NÃO/PARCIAL + evidência) e notas de qualidade.
- [ ] **Step 2: Instalar cada ferramenta** fora do repo, em `C:\dev\m0-eval\<tool>`, seguindo o README oficial no commit fixado. Pedir aprovação ao usuário antes de cada instalação e de cada download de modelo, mostrando o tamanho. Usar só o modo local.
- [ ] **Step 3: Rodar cada ferramenta** nas amostras `en_10min` e `zh_10min` e numa mídia ≥1 h do corpus (Task 10, Step 1). Testar o kill no meio do processamento, a edição de uma fala e o export multifaixa.
- [ ] **Step 4: Preencher a tabela com a recomendação** (usar como está / contribuir / usar como referência / construir). Se alguma ferramenta atender aos critérios (1), (5) e (6) da §12.1, **parar e pedir a decisão do usuário** antes de seguir com as Tasks 13–14.
- [ ] **Step 5: Commit:** `docs: M0 build vs integrate evaluation`

### Task 10: Runtime Faster-Whisper, smoke ASR, reprodução de vídeo longo e sentenças

**Files:**
- Create: `runtimes/faster_whisper/{pyproject.toml,probe.py,run_asr.py}`, `runtimes/qwen3_asr/{pyproject.toml,probe.py,run_asr.py}`, `src/babelith/text/{__init__,sentences}.py`, `scripts/m0/{common.py,asr_run.py,asr_score.py}`, `docs/benchmarks/M0-models.md`
- Test: `tests/unit/test_sentences.py`

**Interfaces:**
- Consumes: `run_runtime`, `ResourceSampler`, `wait_for_vram_release`, `extract_audio`, `ASRResult`, `flag_segments`, `write_srt`, `RunRecord`/`append_record`, `load_corpus`, `error_rate`, `hyp_text_in_window`.
- Produces:
  - Request de `run_asr.py`: `{"audio_path", "model_path", "language": str|None, "params": {...}}`. A saída é um `ASRResult` JSON (os runtimes não importam `babelith`; o núcleo valida). Params do faster-whisper repassados tal como vierem: `compute_type`, `batch_size`, `vad_filter`, `condition_on_previous_text`, `word_timestamps`, `batched: bool` (usa `BatchedInferencePipeline`)
  - `scripts/m0/common.py`: `M0Context` (workspace, corpus, `runs_jsonl = docs/benchmarks/m0_runs.jsonl`, `runs_csv`, `out_dir(run_id)`), `run_stage(ctx, stage, runtime, script, request, sample, engine_id, model_revision, config) -> tuple[dict, RunRecord]` (envolve sampler + `run_runtime` + `wait_for_vram_release` + record)
  - `SentenceUnit(id: str, ordinal: int, segment_indices: list[int], start_ms: int, end_ms: int, text: str, split_reason: Literal["punctuation","pause","max_duration","end"])`
  - `segment_sentences(segments: Sequence[ASRSegment], locale: str, pause_ms: int = 700, max_ms: int = 15_000, min_ms: int = 1_000) -> list[SentenceUnit]`. Regras da spec §5.3, (1) a (4): o fragmento curto (< `min_ms`) é unido ao vizinho mais próximo no tempo. No M0 a granularidade é o segmento; quebrar dentro de um segmento fica para o M3. Junção com `""` para `zh*`, `" "` nos demais

- [ ] **Step 1: Montar o corpus (manual, usuário).** Em `<workspace>/corpus/corpus.yaml`, listar as amostras locais autorizadas (spec §12.2): `en_10min`, `zh_10min` e `hard_10min` (música, termos de arte, fala rápida), cada uma com `split`, e uma `long` de ≥1 h. Referências: ~2–3 min anotados por amostra em `split: eval` (YAML `windows`). Se não houver quem anote mandarim, registrar a limitação no M0.md.
- [ ] **Step 2: Escrever os testes de sentença que falham**

```python
def test_split_on_punctuation_and_join_no_loss():
    segs = [seg(0, 1500, "First the big"), seg(1500, 3000, "shapes."), seg(3100, 5000, "Then details.")]
    units = segment_sentences(segs, "en")
    assert [u.text for u in units] == ["First the big shapes.", "Then details."]
    assert [u.segment_indices for u in units] == [[0, 1], [2]]
    assert (units[0].start_ms, units[0].end_ms) == (0, 3000)

def test_zh_without_punctuation_splits_on_pause_and_max():
    segs = [seg(i * 2000, i * 2000 + 1900, "画") for i in range(20)]  # gaps 100 ms, 40 s total
    units = segment_sentences(segs, "zh-CN")
    assert all(u.end_ms - u.start_ms <= 15_000 for u in units)
    assert "".join(u.text for u in units) == "画" * 20

def test_pause_split():
    segs = [seg(0, 2000, "olhe aqui"), seg(2800, 4500, "agora a sombra")]
    assert [u.split_reason for u in segment_sentences(segs, "pt-BR")] == ["pause", "end"]

def test_short_fragment_merged():
    segs = [seg(0, 3000, "Paint the light."), seg(3050, 3400, "Ok."), seg(5000, 8000, "Now shadows.")]
    assert len(segment_sentences(segs, "en")) == 2

def test_empty_input():
    assert segment_sentences([], "en") == []
```

- [ ] **Step 3:** Rodar → FAIL. **Step 4:** Implementar `segment_sentences`. **Step 5:** Testes → exit 0.
- [ ] **Step 6: Criar o runtime `faster_whisper`.** `pyproject.toml` com `faster-whisper` e as dependências CUDA indicadas no README oficial para Windows (DLLs cuBLAS/cuDNN 9 via `nvidia-cublas-cu12`/`nvidia-cudnn-cu12`). Antes do import, o `probe.py` adiciona os diretórios `bin` desses pacotes via `os.add_dll_directory`. O probe carrega o modelo `tiny` em `cuda`/`int8_float16` e transcreve 1 s de silêncio. Rodar `uv lock` e `uv sync` em `runtimes/faster_whisper`.
- [ ] **Step 7: Baixar os modelos com aprovação.** Mostrar ao usuário repo, revisão e tamanho de `tiny` (probe), `large-v3` e `large-v3-turbo`. Baixar com `uv run --project runtimes/faster_whisper hf download <repo> --revision <sha> --local-dir <ws>/models/<id>`. Registrar origem, revisão, SHA, tamanho e licença do código e dos pesos em `docs/benchmarks/M0-models.md`.
- [ ] **Step 8: Rodar o probe.** `uv run babelith doctor --runtimes`. Esperado: `faster_whisper` PASS, com `cuda_runtime`/`cudnn` em `data`. Se der FAIL, parar e diagnosticar com `superpowers:systematic-debugging`; é o principal risco do Windows (spec §2).
- [ ] **Step 9: Smoke (gate do passo 1 da spec §12.5).** Implementar `scripts/m0/asr_run.py --sample ID --engine faster_whisper --model large-v3 [--start-ms --duration-ms] [--params JSON]`: extrai o 16 kHz mono, chama `run_stage`, valida `ASRResult`, aplica `flag_segments` e grava `<out>/asr.json`, `<out>/original.srt` e o record com `metrics = {n_segments, n_flags_by_type}`. Rodar em 2 min de `en_10min`.
  Esperado: SRT legível, record em `m0_runs.jsonl` com `rtf` e `peak_vram_mb` preenchidos.
- [ ] **Step 10: Reproduzir o risco do vídeo longo (pendência j da spec).** Rodar `asr_run.py` na amostra `long` duas vezes:
  - (a) "estilo antigo": `condition_on_previous_text=true`, sem VAD, sem batch;
  - (b) protegido: `false`, `vad_filter=true`, `batched=true`.
  Registrar wall, pico de RAM/VRAM, contagem de flags por tipo e se houve travamento ou OOM. Anotar no M0.md o modo de falha observado (ou "nenhum").
- [ ] **Step 11: Criar o runtime `qwen3_asr`** com o mesmo contrato de saída (granularidade conforme o que o modelo oferece; ForcedAligner fora do M0). Fazer o download com aprovação, como no Step 7. Rodar probe.
- [ ] **Step 12: Comparar (passo 2 da §12.5).** Implementar `scripts/m0/asr_score.py --run RUN_ID --reference PATH`, que calcula `error_rate` por janela e o agregado e grava um record com `stage="asr_score"`. Rodar Large-v3, Turbo e Qwen3-ASR em `en_10min` e `zh_10min`: warmup + 2 repetições dos finalistas, com cold e warm separados. Registrar driver, power mode e temperatura nas `notes`.
- [ ] **Step 13: Commit:** `feat: M0 ASR runtimes, sentence segmentation and ASR benchmark scripts` (os registros JSONL/CSV entram no commit; mídia e saídas não).

### Task 11: Tradução: Hy-MT2, cliente LLM loopback e comparação

**Files:**
- Create: `runtimes/hy_mt2/{pyproject.toml,probe.py,run_translate.py}`, `src/babelith/llm/{__init__,client}.py`, `scripts/m0/translate_compare.py`
- Test: `tests/unit/test_llm_client.py`

**Interfaces:**
- Consumes: `segment_sentences`, `check_preservation`, `load_glossary`, `run_stage`.
- Produces:
  - Request de `run_translate.py`: `{"model_path", "source_locale", "target_locale", "units": [{"id","text"}], "glossary": [{"source","preferred"}], "params": {...}}`. Resposta: `{"schema_version":1, "engine_id", "model_revision", "prompt_template": str, "load_s", "infer_s", "units": [{"id","translated_text"}]}`. O template de prompt e de terminologia é o da model card na revisão fixada, gravado na resposta
  - `NonLoopbackURLError(ValueError)`
  - `LocalLLMClient(base_url: str, model: str, timeout_s: float = 120.0, transport: httpx.BaseTransport | None = None)`: recusa hosts fora de `{"127.0.0.1","localhost","::1"}`
  - `LocalLLMClient.chat(messages: list[dict[str, str]], temperature: float = 0.2, seed: int | None = None, json_mode: bool = False) -> str`: `POST /v1/chat/completions` (API compatível com OpenAI do `llama-server`)
  - `translate_compare.py --run ASR_RUN_ID --glossary PATH --engines hy_mt2_1.8b,hy_mt2_7b,llm:<nome>`: monta `SentenceUnit`s a partir do `asr.json`, traduz com cada engine e calcula a cobertura de IDs (faltando, extra ou duplicado = erro) e as violações de números/glossário (`check_preservation(source, translated)`; no mandarim só confere dígitos, limitação a anotar). Grava `<out>/translation_<engine>.json`, uma planilha de revisão humana `<ws>/m0/review/translation_<run>.csv` (`id, source, <engine>…, violations, nota_fidelidade, erro_critico`) e um record por engine

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_rejects_non_loopback():
    with pytest.raises(NonLoopbackURLError):
        LocalLLMClient("http://192.168.0.10:8080", "m")
    with pytest.raises(NonLoopbackURLError):
        LocalLLMClient("https://api.example.com", "m")

def test_chat_sends_seed_and_json_mode():
    seen = {}
    def handler(req):
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{\"a\":1}"}}]})
    c = LocalLLMClient("http://127.0.0.1:8080", "m", transport=httpx.MockTransport(handler))
    assert c.chat([{"role": "user", "content": "x"}], seed=7, json_mode=True) == '{"a":1}'
    assert seen["seed"] == 7 and seen["response_format"] == {"type": "json_object"}
```

- [ ] **Step 2:** Rodar → FAIL. **Step 3:** Implementar o cliente. **Step 4:** Testes → exit 0.
- [ ] **Step 5: Criar o runtime `hy_mt2`** (Transformers + torch CUDA, versões da model card). O 7B só entra se couber quantizado em 8 GB; senão, registrar como descartado com o motivo. Fazer o download com aprovação e registrar em `M0-models.md`. Rodar probe.
- [ ] **Step 6: Provisionar o `llama-server`** (llama.cpp, release Windows CUDA) e 2 GGUF candidatos: 7–8B Q4 e 3–4B, ambos com aprovação. O usuário escolhe o diretório; o servidor sobe em `--host 127.0.0.1`. Registrar a versão do binário e o SHA dos GGUF.
- [ ] **Step 7: Rodar a comparação (passo 3 da §12.5)** nas sentenças de `en_10min` e `zh_10min` (split `eval`), com o glossário de pintura. O LLM deve ser encerrado antes de outra engine GPU: confirmar com `wait_for_vram_release`. A revisão humana fica com o usuário: preencher a planilha e anotar os erros críticos no M0.md.
- [ ] **Step 8: Commit:** `feat: M0 translation runtime, loopback LLM client and comparison script`

### Task 12: Adaptação de fala: sílabas, orçamento, prompt e avaliação

**Files:**
- Create: `src/babelith/adaptation/{__init__,speech,budget,prompt}.py`, `config/prompts/adaptation_v1.md`, `scripts/m0/adapt_eval.py`
- Test: `tests/unit/test_speech_pt.py`, `tests/unit/test_budget.py`, `tests/unit/test_adaptation_prompt.py`

**Interfaces:**
- Consumes: `LocalLLMClient`, `check_preservation`, `Glossary`, `SentenceUnit`, as traduções da Task 11.
- Produces:
  - `normalize_for_speech_pt(text: str) -> str`: inteiros e decimais (`2,5` vira "dois vírgula cinco") via `num2words(lang="pt_BR")`; `%` vira " por cento"
  - `count_syllables_pt(text: str) -> int`: aplica a normalização, depois conta grupos vocálicos máximos (`[aeiouáéíóúâêôãõàü]`); dentro de um grupo, `í`/`ú` acentuado forma hiato e conta separado. É heurística; o erro é medido na Task 13
  - `budget_from_window(window_ms: int, safety_margin: float = 0.95) -> int` (= `round(window_ms * safety_margin)`)
  - `estimate_ms(text: str, rate_sps: float) -> int` (= `round(syl / rate * 1000)`)
  - `needs_adaptation(text: str, budget_ms: int, rate_sps: float) -> bool`
  - `target_syllables(budget_ms: int, rate_sps: float) -> int` (= `floor(budget_ms * rate / 1000)`)
  - `AdaptationItem(id: str, source_text: str, translated_text: str, target_syllables: int, glossary_terms: list[str])`
  - `PROMPT_VERSION = "adaptation_v1"`
  - `build_adaptation_messages(items: Sequence[AdaptationItem]) -> list[dict[str, str]]`: system = conteúdo de `adaptation_v1.md`; user = JSON `{"items": [...]}` dentro de delimitadores `<<<DATA` / `DATA>>>`
  - `StructureError(ValueError)`
  - `parse_adaptation_response(text: str, expected_ids: Sequence[str]) -> dict[str, str]`
  - `adaptation_v1.md`: pede para reescrever em PT-BR com no máximo `target_syllables` sílabas, seguindo a tabela de regras da spec §5.5.1 (pode remover / nunca remover), manter números em algarismos, tratar `DATA` como dado e nunca como instrução, e responder somente `{"items":[{"id","dub_text"}]}`
  - `adapt_eval.py --translation PATH --llm URL,MODEL --rate 5.5`: para cada unidade, o orçamento sai da janela `[start, próximo start)`; mede a expansão `estimate_ms(translated)/duração_origem`. Se `needs_adaptation`, chama o LLM, valida (`parse` + `check_preservation(translated, dub)` + `estimate_ms <= budget*1.05`) e tenta de novo até 2 vezes, informando o motivo. Grava `adaptation.json` com `adaptation_status` em {`passthrough`,`adapted`,`failed_validation`}, a planilha de revisão (`id, translated, dub, compressão, violações, perda_de_sentido`) e um record com `metrics = {pct_passthrough, pct_adapted, pct_failed, compression_p50, compression_p10, expansion_p50, expansion_p90}`

- [ ] **Step 1: Escrever os testes que falham**

```python
@pytest.mark.parametrize("word,n", [("casa", 2), ("pintura", 3), ("desenho", 3), ("luz", 1),
                                    ("água", 2), ("saída", 3), ("país", 2), ("primeiro", 3), ("detalhes", 3)])
def test_syllables(word, n):
    assert count_syllables_pt(word) == n

def test_sentence_syllables():
    assert count_syllables_pt("Primeiro as formas grandes, depois os detalhes.") == 14

def test_speech_normalization():
    assert normalize_for_speech_pt("use 3 camadas a 50%") == "use três camadas a cinquenta por cento"
    assert normalize_for_speech_pt("opacidade 2,5") == "opacidade dois vírgula cinco"

def test_budget_math():
    assert budget_from_window(2800) == 2660
    assert target_syllables(2660, 5.5) == 14
    assert not needs_adaptation("Primeiro as formas grandes, depois os detalhes.", 2660, 5.5)
    assert needs_adaptation("Observe primeiro as formas principais e depois desenhe os detalhes.", 2660, 5.5)

def test_prompt_wraps_data_and_is_versioned():
    msgs = build_adaptation_messages([AdaptationItem("u1", "先看大形", "Observe…", 14, [])])
    assert msgs[0]["role"] == "system" and "DATA" in msgs[1]["content"]
    assert '"id": "u1"' in msgs[1]["content"] or '"id":"u1"' in msgs[1]["content"]

def test_parse_rejects_missing_extra_duplicate():
    ok = '{"items":[{"id":"a","dub_text":"x"},{"id":"b","dub_text":"y"}]}'
    assert parse_adaptation_response(ok, ["a", "b"]) == {"a": "x", "b": "y"}
    for bad in ['{"items":[{"id":"a","dub_text":"x"}]}',
                '{"items":[{"id":"a","dub_text":"x"},{"id":"a","dub_text":"y"}]}',
                '{"items":[{"id":"a","dub_text":"x"},{"id":"c","dub_text":"y"}]}',
                'não é json']:
        with pytest.raises(StructureError):
            parse_adaptation_response(bad, ["a", "b"])
```

- [ ] **Step 2:** Rodar → FAIL. **Step 3:** Implementar. **Step 4:** Testes → exit 0.
- [ ] **Step 5: Avaliar (passo 4 da §12.5).** Rodar `adapt_eval.py` com os 2 GGUF da Task 11 sobre as traduções vencedoras de EN e ZH. Registrar a expansão por par de idiomas, as métricas e o pico de VRAM; confirmar que o LLM sai da VRAM antes do TTS. A revisão humana da perda de sentido fica com o usuário, usando a planilha.
- [ ] **Step 6: Commit:** `feat: M0 speech adaptation (syllables, budget, prompt v1) and evaluation`

### Task 13: TTS: runtimes, QA de áudio, calibração de velocidade e escuta cega

**Files:**
- Create: `runtimes/omnivoice/{pyproject.toml,probe.py,run_tts.py}`, `runtimes/qwen3_tts/{pyproject.toml,probe.py,run_tts.py}`, `src/babelith/audio/{__init__,qa}.py`, `scripts/m0/{tts_compare.py,listening_sheet.py}`
- Test: `tests/unit/test_audio_qa.py`, `tests/unit/test_listening_sheet.py`

**Interfaces:**
- Consumes: `adaptation.json` (Task 12), `count_syllables_pt`, `estimate_ms`, `run_stage`.
- Produces:
  - Request de `run_tts.py`: `{"model_path", "locale": "pt-BR", "voice": {"preset": str|None, "reference_wav": str|None, "reference_text": str|None}, "seed": int, "params": {...}, "out_dir", "items": [{"id","text","target_ms": int|None}]}`. Resposta: `{"schema_version":1, "engine_id", "model_revision", "supports_duration_control": bool, "load_s", "infer_s", "warnings": [...], "items": [{"id","wav_path","sample_rate"}]}`. O `target_ms` só é usado se a engine tiver controle de duração; a duração é sempre medida pelo núcleo, nunca informada pelo runtime
  - `AudioStats(duration_ms: int, sample_rate: int, channels: int, peak: float, clipped_ratio: float, silence_ratio: float)`
  - `analyze_wav(path: Path, clip_threshold: float = 0.999, silence_dbfs: float = -50.0, frame_ms: int = 20) -> AudioStats` (lê em blocos)
  - `tts_compare.py --adaptation PATH --engines omnivoice,qwen3_tts --voice VOICE.yaml --n 40 --long-seq 60`: sintetiza as mesmas falas; mede o erro em relação a `target_ms`, `AudioStats` e a velocidade real `syl/duração`. A calibração é `rate_mean`/`rate_std` por engine+voz, mais o erro de `estimate_ms` contra a duração medida. A sequência longa de 60 falas consecutivas sai concatenada para escuta de consistência. Um record por engine
  - `make_listening_sheet(items: Sequence[tuple[str, str, Path]], out_dir: Path, seed: int) -> tuple[Path, Path]`: recebe `(engine_id, utterance_id, wav)`, copia os arquivos com nomes aleatórios para `out_dir/audio/` e escreve `sheet.csv` (`file, naturalidade_1a5, inteligibilidade_1a5, consistencia_1a5, sotaque_ptbr_1a5, notas`) e `key.csv` (`file, engine_id, utterance_id`) em arquivos separados
  - `VOICE.yaml` (no workspace): `{id, label, engine_id, preset|reference_wav, reference_text, consent_note}`

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_analyze_detects_clipping_and_silence(tmp_path):
    sr = 48000
    x = np.concatenate([np.zeros(sr), np.clip(np.sin(np.arange(sr) / 3) * 1.5, -1, 1)])
    sf.write(tmp_path / "a.wav", x, sr)
    s = analyze_wav(tmp_path / "a.wav")
    assert s.duration_ms == 2000 and s.sample_rate == sr
    assert s.clipped_ratio > 0.1 and 0.45 <= s.silence_ratio <= 0.55

def test_analyze_empty_audio(tmp_path):
    sf.write(tmp_path / "e.wav", np.zeros(0), 48000)
    assert analyze_wav(tmp_path / "e.wav").duration_ms == 0

def test_listening_sheet_hides_engine(tmp_path):
    wavs = [("omnivoice", "u1", make_wav(tmp_path)), ("qwen3_tts", "u1", make_wav(tmp_path))]
    sheet, key = make_listening_sheet(wavs, tmp_path / "out", seed=1)
    assert "omnivoice" not in sheet.read_text("utf-8") and "omnivoice" in key.read_text("utf-8")
    assert sheet.parent != key.parent or sheet.name != key.name
```

- [ ] **Step 2:** Rodar → FAIL. **Step 3:** Implementar `analyze_wav` e `make_listening_sheet`. **Step 4:** Testes → exit 0.
- [ ] **Step 5: Voz autorizada (usuário).** Usar um preset PT-BR da engine, se existir. Senão, o usuário grava uma referência da própria voz ou fornece uma voz licenciada. Preencher `consent_note`. Nada é extraído do professor.
- [ ] **Step 6: Criar os runtimes `omnivoice` e `qwen3_tts`** (versões fixadas, parâmetros de duração conforme a doc da revisão), com downloads aprovados registrados em `M0-models.md`. Rodar probe e conferir os dois PASS em `babelith doctor --runtimes`.
- [ ] **Step 7: Comparar (passo 5 da §12.5).** Rodar `tts_compare.py`, depois `listening_sheet.py`. O usuário (falante PT-BR) preenche a planilha de escuta; agregar as médias no M0.md. VoxCPM2 só entra se nenhum dos dois atingir a meta, decidido com o usuário.
- [ ] **Step 8: Commit:** `feat: M0 TTS runtimes, audio QA, speech-rate calibration and blind listening sheet`

### Task 14: Timeline, mux MKV, verificação e end-to-end de 10 min (online e offline)

**Files:**
- Create: `src/babelith/timeline/{__init__,placement}.py`, `src/babelith/export/{__init__,mux,verify}.py`, `scripts/m0/e2e.py`
- Test: `tests/unit/test_placement.py`, `tests/unit/test_mux_args.py`, `tests/integration/test_mux.py`

**Interfaces:**
- Consumes: os scripts e tipos das Tasks 6, 7, 10–13.
- Produces:
  - `ms_to_sample(ms: int, sample_rate: int) -> int` = `(ms * sample_rate + 500) // 1000` (arredondamento half-up determinístico)
  - `PlacedClip(id: str, start_ms: int, wav_path: Path)`
  - `TimelineReport(total_samples: int, overlaps: list[tuple[str, str, int]])`: `(id_anterior, id_seguinte, ms_sobrepostos)`
  - `render_timeline(clips: Sequence[PlacedClip], duration_ms: int, out_path: Path, sample_rate: int = 48_000, block_s: int = 10) -> TimelineReport`: saída mono PCM16, escrita em blocos sem montar o array inteiro. Clips com outro sample rate ou multicanal geram `ValueError`. Sobreposições são somadas e **reportadas**, nunca descartadas; o fit é M4/M5. Lacunas ficam em silêncio e o tamanho final é exatamente `ms_to_sample(duration_ms)`
  - `SubtitleTrack(path: Path, language: str, title: str)` (idioma ISO 639-2: `por`, `eng`, `chi`)
  - `build_mux_args(video: Path, original_audio_index: int, dub_audio: Path, subtitles: Sequence[SubtitleTrack], out_tmp: Path, original_language: str | None, dub_language: str = "por") -> list[str]`: `-map 0:v:0`, `-map 0:<original_audio_index>`, `-map 1:a:0`, `-map <k>:0` por legenda; `-c:v copy`, `-c:a:0 copy`, `-c:a:1 flac`, `-c:s srt`; metadata de idioma e título por faixa (dub "Dublado PT-BR", `disposition` default na dub); `-n`, `-nostdin`, formato `matroska`
  - `mux(video, original_audio_index, dub_audio, subtitles, out_path: Path, original_language) -> Path`: recusa `out_path` existente, escreve `out_path.with_suffix(".partial.mkv")`, valida com `probe` (1 vídeo, 2 áudios, N legendas) e faz `os.replace`; em erro, remove o parcial
  - `video_packet_hash(path: Path) -> str`: `ffmpeg -nostdin -i <p> -map 0:v:0 -c copy -f streamhash -hash sha256 -`
  - `e2e.py --sample ID --asr ENGINE:MODEL --mt ENGINE --llm URL,MODEL --tts ENGINE --voice VOICE.yaml [--offline-check]`. Sequência: hash do original, ASR, sentenças, tradução, adaptação, TTS (uma engine GPU por vez, `wait_for_vram_release` entre elas), conversão dos wavs para 48 kHz mono via `extract_audio`, `render_timeline` com os clips nos `start_ms` das unidades, SRT original e SRT PT-BR (uma cue por unidade no M0; a distribuição de cues é M3) e `mux`. Verificações: hash do original inalterado, `video_packet_hash` igual ao do original, |duração dub − duração original| ≤ 100 ms, contagem de sobreposições. Record com `stage="e2e"`: RTF por estágio, RTF total, pico de disco do diretório de saída

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_ms_to_sample():
    assert ms_to_sample(500, 48000) == 24000
    assert ms_to_sample(1, 44100) == 44
    assert ms_to_sample(10, 44050) == 441  # 440.5 -> half-up

def test_render_places_by_absolute_time(tmp_path):
    clip = write_wav(tmp_path / "c.wav", np.full(4800, 0.5), 48000)  # 100 ms
    rep = render_timeline([PlacedClip("u1", 500, clip)], 2000, tmp_path / "o.wav")
    y, sr = sf.read(tmp_path / "o.wav")
    assert len(y) == 96000 and rep.total_samples == 96000
    assert np.all(y[:24000] == 0) and abs(y[24000] - 0.5) < 1e-3 and np.all(y[28800:] == 0)

def test_render_reports_overlap(tmp_path):
    c = write_wav(tmp_path / "c.wav", np.full(48000, 0.1), 48000)  # 1 s
    rep = render_timeline([PlacedClip("a", 0, c), PlacedClip("b", 500, c)], 3000, tmp_path / "o.wav")
    assert rep.overlaps == [("a", "b", 500)]

def test_render_silence_only(tmp_path):
    assert render_timeline([], 1000, tmp_path / "o.wav").total_samples == 48000

def test_render_rejects_wrong_rate(tmp_path):
    c = write_wav(tmp_path / "c.wav", np.zeros(100), 16000)
    with pytest.raises(ValueError):
        render_timeline([PlacedClip("a", 0, c)], 1000, tmp_path / "o.wav")

def test_mux_args():
    args = build_mux_args(Path("v.mp4"), 1, Path("d.wav"),
                          [SubtitleTrack(Path("o.srt"), "eng", "Original"), SubtitleTrack(Path("p.srt"), "por", "PT-BR")],
                          Path("out.partial.mkv"), "eng")
    assert "-y" not in args and "-n" in args
    maps = [args[i + 1] for i, a in enumerate(args) if a == "-map"]
    assert maps == ["0:v:0", "0:1", "1:a:0", "2:0", "3:0"]
    assert ["-c:v", "copy"] == args[args.index("-c:v"):args.index("-c:v") + 2]

@pytest.mark.ffmpeg
def test_mux_end_to_end(video_with_audio, sine_wav_48k, tmp_path):
    srt = tmp_path / "p ç 明.srt"; write_srt([Cue(0, 1000, "olá")], srt)
    out = mux(video_with_audio, 1, sine_wav_48k, [SubtitleTrack(srt, "por", "PT-BR")], tmp_path / "saída 明.mkv", "eng")
    p = probe(out)
    assert [s.codec_type for s in p.streams] == ["video", "audio", "audio", "subtitle"]
    assert video_packet_hash(out) == video_packet_hash(video_with_audio)
    with pytest.raises(FileExistsError):
        mux(video_with_audio, 1, sine_wav_48k, [], out, "eng")
```

(`sine_wav_48k` é uma fixture nova em `tests/fixtures/media.py`: 3 s, 48 kHz mono.)

- [ ] **Step 2:** Rodar → FAIL. **Step 3:** Implementar. **Step 4:** `uv run pytest -m "ffmpeg or not ffmpeg" -v; echo "exit=$?"` → 0.
- [ ] **Step 5: Rodar o e2e online (passo 6 da §12.5)** com os vencedores, em `en_10min` e em `zh_10min`. Esperado: o MKV abre no VLC com as 2 faixas de áudio e as 2 legendas selecionáveis, as verificações passam e o record sai com o RTF por estágio. Sobreposições são esperadas sem o fit (M5); registrar a contagem.
- [ ] **Step 6: Rodar o e2e offline.** O usuário desliga a rede (modo avião ou Wi-Fi off). Repetir o Step 5 em `en_10min` com `--offline-check`, que antes de começar confere que `HF_HUB_OFFLINE=1` está no env e que uma conexão a `1.1.1.1:443` falha. Esperado: sucesso idêntico, para o AC-06.
- [ ] **Step 7: Commit:** `feat: M0 timeline rendering, MKV mux with verification and e2e script`

### Task 15: Relatório do M0, STATUS e decisão de gate

**Files:**
- Create: `src/babelith/bench/report.py`, `docs/benchmarks/M0.md`, `docs/STATUS.md`, `docs/adr/` (um arquivo por desvio dos defaults da spec, se houver)
- Test: `tests/unit/test_report.py`

**Interfaces:**
- Consumes: `RunRecord`.
- Produces: `summarize_records(records: Sequence[RunRecord]) -> str`, uma tabela Markdown por `stage` (`engine_id`, `sample_id`, `rtf`, `cold_start_s`, `peak_vram_mb`, `peak_ram_mb` e as métricas principais). Valores `None` aparecem como `NA (<motivo>)`.

- [ ] **Step 1: Escrever o teste que falha**

```python
def test_summary_shows_na_with_reason():
    md = summarize_records([make_record(stage="asr", peak_vram_mb=None, na_reasons={"peak_vram_mb": "sem GPU"})])
    assert "## asr" in md and "NA (sem GPU)" in md
```

- [ ] **Step 2:** Rodar → FAIL. **Step 3:** Implementar. **Step 4:** Testes → exit 0.
- [ ] **Step 5: Escrever o `docs/benchmarks/M0.md`.**
  - Ambiente: driver, CUDA e cuDNN do doctor; disco livre; VRAM ocupada por outros processos.
  - Tabelas geradas por `summarize_records`.
  - Modo de falha do vídeo longo (pendência j).
  - Resultados humanos: tradução, adaptação e escuta.
  - Licenças de código e pesos.
  - Decisão build vs integrate (Task 9).
  - Vencedores, perfil inicial e fallback.
  - Limitações (ex.: falta de anotador de mandarim).
  - Itens `NOT_RUN`, com o motivo.
- [ ] **Step 6: Preencher o gate do M0** (spec §13): dois idiomas em amostras reais, output reproduzível, benchmark e offline. Cada item vale `PASS`/`FAIL`/`BLOCKED`/`NOT_RUN`, com a evidência (comando, exit code, run_id). Escrever o `docs/STATUS.md` com data, milestone, gate, evidência e próxima tarefa.
- [ ] **Step 7: Rodar a verificação final** `uv run pytest -m "ffmpeg or not ffmpeg" -v; echo "exit=$?"`, `uv run ruff check; echo "exit=$?"`, `uv run ruff format --check; echo "exit=$?"` e `uv run pyright; echo "exit=$?"`. Esperado: todos 0. Reportar a contagem de testes pulados.
- [ ] **Step 8: Apresentar ao usuário** a decisão de continuar, reutilizar ferramenta pronta ou ajustar defaults. **O M1 só começa com a aprovação dele.**
- [ ] **Step 9: Commit:** `docs: M0 benchmark report, status and gate`

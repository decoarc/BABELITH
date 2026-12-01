# M2 — Transcrição robusta Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** transcrever uma aula real de ≥ 3 h com faster-whisper num runtime persistente. A transcrição usa chunks com checkpoint, VAD, proteção contra alucinação, merge sem perda nem duplicação e SRT original. Um restart retoma sem repetir chunks válidos.

**Architecture:** o pipeline do M1 (`extract_audio → asr`) vira `extract_audio → plan_chunks → [detect_language] → asr × N chunks → merge_transcript`.

- **`plan_chunks`** é uma task CPU. Ela roda o `silencedetect` do FFmpeg e grava um plano determinístico de chunks. No commit, ou num cache hit, ela **expande o DAG**: cria as tasks `asr` (uma por chunk) e as liga ao `merge_transcript`.
- **Runtime faster-whisper:** é persistente (protocolo JSONL do M1). Lê só a janela `read` do WAV, calcula o VAD, transcreve e devolve timestamps absolutos.
- **`merge_transcript`** é uma task CPU. Atribui segmentos pelo intervalo `core`, normaliza, aplica os detectores de alucinação, abre `ReviewIssue`s e grava o artefato de transcrição e o SRT.

**Tech Stack:**
- core: Python 3.12, SQLAlchemy 2 + Alembic, Pydantic 2, Typer, FFmpeg/FFprobe, OpenCC (`opencc-python-reimplemented`, já é dependência do core);
- runtime isolado `runtimes/faster_whisper`: faster-whisper 1.2.1, CTranslate2 4.9.1 e o Silero VAD embutido no faster-whisper, com o `uv.lock` existente.

**Spec:** `docs/SPEC.md` (§5.1, §5.2, §6.3, §7.1, §8, §13 M2, §14). Estado e decisões anteriores: `docs/STATUS.md`, `docs/adr/0001–0003`, `docs/benchmarks/M0.md` §6 (perfil (c)).

## Global Constraints

- Python `>=3.12,<3.13`. Gerenciador: `uv`. Verificação sem `rtk`, conferindo o exit code:
  - `uv run pytest -m "ffmpeg or not ffmpeg"`
  - `uv run ruff check`
  - `uv run ruff format --check`
  - `uv run pyright` (strict)
- **Core sem pesos:** o core nunca importa faster-whisper, ctranslate2, torch ou onnxruntime (`tests/unit/test_core_deps.py` continua passando). Essas libs vivem só em `runtimes/faster_whisper/.venv`.
- **Nenhum download de modelo.** Use os pesos que já estão em `%LOCALAPPDATA%/BABELITH/models/`:
  - `large-v3`, revisão `edaa852ec7e145841d8ffdb056a99866b5f0a478`;
  - `large-v3-turbo`, revisão `4df90f75321148c3a29a9e2351b7ddf8f5b115a8`;
  - `faster-whisper-tiny`, revisão `d90ca5fe260221311c53c58e660288d3deb8d356`.
- **Perfil balanced (M0 (c)):** `model: large-v3`, `compute_type: int8_float16`, `vad_filter: true`, `batched: false`, `condition_on_previous_text: false`, `beam_size: 5`.
- **Chunking (spec §5.2):**
  - alvo 300 000 ms;
  - busca de silêncio ±15 000 ms em torno do alvo;
  - sobreposição de 2 000 ms **somente** quando não há silêncio na janela;
  - os intervalos `core` cobrem `[0, duration_ms)` sem lacunas nem sobreposição.
- **Chunk é unidade de checkpoint, não de inferência.** No código, na config e nas métricas, "chunk" é sempre o bloco de ~300 s. A janela interna de 30 s do Whisper nunca se chama chunk.
- **Thresholds iniciais (são defaults, não valores validados):**
  - compressão > 2.4;
  - `no_speech_prob` > 0.6 junto com `avg_logprob` < −1.0;
  - repetição ≥ 3;
  - texto em silêncio quando a sobreposição com fala é < 0.2 da duração do segmento.
- **Intervalos:** semiabertos `[start_ms, end_ms)`, em ms int64. Os timestamps do SRT ficam na timeline do vídeo, isto é, o tempo do WAV mais o `timeline_offset_ms`.
- **FFmpeg:** sempre lista de argumentos, com `-nostdin` e `-n`, nunca `-y`.
- **Logs e eventos:** nunca contêm texto de aula (`redact()`). Já o `ReviewIssue.message` e o `excerpt` podem conter o trecho, porque ficam no DB local e não vão para log.
- **Idiomas:** mensagens da CLI e das issues em PT-BR; código e commits em inglês.
- **Exit codes:** 0 ok, 2 entrada inválida, 3 dependência ou engine indisponível, 4 falhou, 5 conflito.
- **Jobs longos:** o gate de 3 h roda no terminal do usuário (Task 11). Testes `gpu`/`models` curtos podem rodar aqui em foreground.

## Review Focus

1. **Chunk sem fala** (5 min de silêncio): o resultado é vazio e válido, a task termina `succeeded`, não há issue e o SRT não ganha cue (Tasks 7 e 9).
2. **Áudio que começa depois do container** (`start_time` do stream de áudio > `format.start_time`): os cues do SRT são deslocados pelo offset. Os tempos do WAV nunca são usados crus no SRT (Tasks 3 e 9).
3. **Segmento que atravessa a fronteira entre chunks com sobreposição:** aparece exatamente uma vez no transcript. Texto divergente nas duas leituras vira issue `ASR_BOUNDARY_CONFLICT`, sem descartar nada em silêncio (Task 9).
4. **Worker morto no meio do ASR e reiniciado:**
   - os chunks `succeeded` não reexecutam (`attempt_count` continua 1);
   - o runtime sobe uma única vez por execução do worker no estágio;
   - o plano não é recriado nem duplicado (`expand_chunks` é idempotente) (Tasks 5, 6 e 10).
5. **Saída do runtime com segmento fora da janela `read`, fora de ordem ou com idioma divergente no modo `auto`:**
   - os segmentos são normalizados (clamp ou descarte com flag), nunca aceitos crus;
   - idioma incerto ou misto gera issue `LANGUAGE_UNCERTAIN` (Tasks 7 e 9).

---

## File Structure

| Arquivo | Responsabilidade |
|---|---|
| `docs/adr/0004-m2-asr-pipeline.md` | Decisões do M2: DAG dinâmico, plano por silencedetect, política de alucinação, revisão de transcrição como artefato, adiamentos |
| `config/engines.yaml`, `config/profiles/{balanced,fast,fake}.yaml` | Registro do `faster_whisper` (modelos por id) e parâmetros de chunking e ASR por perfil |
| `src/babelith/engines/contracts.py` | `ModelSpec`, `EngineDescriptor.models`, `ASRChunkRequest`, `LanguageDetectRequest` |
| `src/babelith/engines/registry.py` | `require_model(desc, model_id, ws) -> ModelSpec` (MODEL_NOT_INSTALLED) |
| `src/babelith/asr/schema.py` | `ASRResult` ganha `window_ms`, `speech_ms`; novo `LanguageDetectResult` |
| `src/babelith/asr/chunking.py` | Planner puro: `ChunkSpec`, `ChunkPlan`, `plan_chunks`, `language_samples` |
| `src/babelith/media/silence.py` | `detect_silences(wav) -> list[tuple[int,int]]` via `silencedetect` |
| `src/babelith/media/extract.py` + `stages.py` | `audio_meta` (offset e duração) |
| `src/babelith/asr/merge.py` | Merge puro: atribuição por core, dedup, conflitos, validação de bounds |
| `src/babelith/asr/normalize.py` | Normalização conservadora e OpenCC por locale |
| `src/babelith/asr/transcript.py` | `TranscriptDoc` v1 (artefato da revisão base) e `build_transcript` |
| `src/babelith/asr/hallucination.py` | (existente) e `policy_for(flags, in_silence)` |
| `src/babelith/application/expansion.py` | `expand_chunks(session, plan_task, plan)` idempotente |
| `src/babelith/application/issues.py` | `open_issue`, `list_issues`, `has_open_warnings` |
| `src/babelith/application/planning.py` | Pipeline M2 e criação de `merge_transcript` / `detect_language` |
| `src/babelith/application/stages.py` | Executores `plan_chunks`, `detect_language`, `asr` (chunk), `merge_transcript` |
| `src/babelith/application/tasks.py` | Hook pós-commit e pós-cache-hit, e `completed_with_warnings` |
| `src/babelith/application/worker.py` | Ordem determinística, chave de lote por load params, ocupação sem recarga desnecessária |
| `src/babelith/infrastructure/db/models.py` + `migrations/versions/0002_chunks_issues.py` | `Chunk`, `ReviewIssue` |
| `src/babelith/runtimes/fake/fake_engine.py` | Requests de chunk e de detect, injeção de alucinações |
| `runtimes/faster_whisper/fw_engine.py` | Runtime persistente real |
| `src/babelith/cli/jobs_cmd.py`, `src/babelith/cli/export_cmd.py` | `jobs issues`, `export --format srt`, chunks no `jobs status` |
| `scripts/m2/gate_run.ps1`, `scripts/m2/gate_report.py` | Gate de 3 h no terminal do usuário e relatório |
| `docs/benchmarks/M2.md`, `docs/runbooks/m2-asr.md`, `docs/STATUS.md` | Evidência e operação |

---

### Task 1: ADR, registro de modelos e perfis

**Files:**
- Create: `docs/adr/0004-m2-asr-pipeline.md`, `config/profiles/fast.yaml`
- Modify:
  - `config/engines.yaml`
  - `config/profiles/balanced.yaml`
  - `config/profiles/fake.yaml`
  - `src/babelith/engines/contracts.py`
  - `src/babelith/engines/registry.py`
  - `src/babelith/application/jobs.py` (checagem de modelo no `create_job`)
- Test: `tests/unit/test_engine_contracts.py`, `tests/unit/test_registry_models.py`, `tests/integration/test_jobs.py`

**Interfaces:**
- Produces:
  - `class ModelSpec(_Contract)` com os campos:
    - `model_id: str`
    - `model_revision: str`
    - `dir: str` (relativo a `ws.root / "models"`)
    - `license_status`
  - `EngineDescriptor.models: dict[str, ModelSpec] = {}`.
  - `require_model(desc: EngineDescriptor, model_id: str, models_root: Path) -> tuple[ModelSpec, Path]`. Levanta `BabelithError(MODEL_NOT_INSTALLED)` se o id não está registrado ou se `models_root/dir/model.bin` não existe.
  - `profile.params["chunking"] = {"target_ms", "search_ms", "overlap_ms"}`.
  - `profile.params["asr"]` com `model` e os params do M0 (c), mais `initial_prompt: {zh: "以下是普通话的句子。"}`, que entra apenas quando o locale começa com `zh`.

- [ ] **Step 1: Escrever a ADR 0004** (em PT-BR, mesmo formato da ADR 0003) com estas decisões numeradas:
  1. DAG dinâmico: `plan_chunks` expande as tasks `asr` no commit **e** no cache hit, de forma idempotente.
  2. Fronteiras pelo `silencedetect` do FFmpeg (`noise=-35dB:d=0.3`), na CPU, sem modelo. O VAD de fala (Silero) roda no runtime ASR.
  3. O WAV 16 kHz inteiro continua sendo um único artefato. O runtime lê só a janela `read` (`wave.setpos`), com RAM limitada por chunk. Isso corrige os 10,2 GB de RAM do perfil (c) no M0.
  4. `detect_language` só existe quando `source=auto`: 5 amostras de 30 s em regiões não silenciosas, decididas por soma das probabilidades. Ambiguidade gera `LANGUAGE_UNCERTAIN`.
  5. Política de alucinação:
     - o retry por temperatura é o fallback nativo do faster-whisper (`temperature=[0,0.2,…,1.0]`, `compression_ratio_threshold=2.4`, `log_prob_threshold=-1.0`, `no_speech_threshold=0.6`);
     - `TEXT_IN_SILENCE` sai do texto normalizado e do SRT, fica no raw e gera issue;
     - `REPEAT`, `COMPRESSION` e `PHANTOM` em fala ficam no texto com flag e issue `ASR_SUSPECT_HALLUCINATION` (severidade `warning`);
     - `LOW_CONFIDENCE_NO_SPEECH` vira só flag e métrica.
  6. A revisão base da transcrição é o artefato `transcript` (JSON imutável). As tabelas `SourceSegment` e `UnitEdit` ficam para o M3, quando houver edição.
  7. Tabelas novas: `Chunk` e `ReviewIssue`. Um job com issue `warning` aberta termina `completed_with_warnings`.
  8. Lote do worker:
     - a chave do lote é `(engine_id, load_key)`, onde `load_key` = hash de `{model_id, compute_type, device}`;
     - ao estourar `stage_max_occupancy_minutes`, o worker só troca de runtime se outra chave tiver task `ready`.

     Isso garante "modelo carregado uma vez por estágio".
  9. Adiamentos para M3 ou depois:
     - OOM com redução de beam (o M2 descarrega o runtime e faz retry, como no M1);
     - Qwen3-ASR e ForcedAligner;
     - `word_timestamps` (desligado no perfil (c), granularidade `segment`);
     - tabela `Export` (o M2 exporta SRT sem registro).
  10. O `export --format srt` grava em `exports/<curso>/<mídia>/<locale>/r<revision>/`. Nunca grava ao lado do original e nunca sobrescreve: se o arquivo existir, usa sufixo `-2`, `-3`.

- [ ] **Step 2: Escrever os testes que falham**

```python
# tests/unit/test_registry_models.py
def test_require_model_returns_dir(tmp_path):
    (tmp_path / "large-v3").mkdir(); (tmp_path / "large-v3" / "model.bin").write_bytes(b"x")
    desc = load_registry(REPO / "config" / "engines.yaml")["faster_whisper"]
    spec, path = require_model(desc, "large-v3", tmp_path)
    assert spec.model_revision == "edaa852ec7e145841d8ffdb056a99866b5f0a478"
    assert path == tmp_path / "large-v3"

def test_require_model_missing_weights_is_model_not_installed(tmp_path):
    desc = load_registry(REPO / "config" / "engines.yaml")["faster_whisper"]
    with pytest.raises(BabelithError) as e:
        require_model(desc, "large-v3", tmp_path)
    assert e.value.code is ErrorCode.MODEL_NOT_INSTALLED

def test_require_model_unknown_id(tmp_path): ...  # "medium" -> MODEL_NOT_INSTALLED
```

No `tests/integration/test_jobs.py`:
- `test_create_job_balanced_without_weights_exit3`: workspace sem `models/large-v3` → `MODEL_NOT_INSTALLED`.
- `test_create_job_balanced_with_weights_plans_m2_pipeline`: com `models/large-v3/model.bin` fake, as tasks iniciais são `extract_audio` (ready), `plan_chunks` (pending) e `merge_transcript` (pending).
- O teste do M1 que esperava exit 3 para `balanced` passa a usar um workspace sem pesos.

- [ ] **Step 3: Rodar e ver falhar**

Run: `uv run pytest tests/unit/test_registry_models.py -q`
Expected: FAIL (`ImportError: require_model`).

- [ ] **Step 4: Implementar**
  - **`config/engines.yaml`:** registrar `faster_whisper` com `kind: runtime`, `stage: asr`, `gpu: true`, `runtime: faster_whisper`, `entry: fw_engine.py`, `launcher: uv`, `engine_version: "1.2.1"`, `languages: [en, zh, pt]`, `capabilities: [segments, vad, detect_language]`, `license_status: ok` e `status: validated`.
  - **Modelos (`models`):** `large-v3`, `large-v3-turbo` e `faster-whisper-tiny`, com as revisões dos Global Constraints e `dir` igual ao nome da pasta.
  - **`fake_asr`:** ganha `models: {fake: {dir: "", ...}}`, e `require_model` aceita `dir == ""` sem checar o disco.
  - **`fast.yaml`:** igual ao `balanced`, com `model: large-v3-turbo`.
  - **`fake.yaml`:** ganha `chunking` e `asr.model: fake`.

- [ ] **Step 5: Rodar os testes**

Run: `uv run pytest tests/unit/test_registry_models.py tests/unit/test_engine_contracts.py tests/integration/test_jobs.py -q`
Expected: PASS. (`test_jobs` só passa por completo depois da Task 5. Até lá, marcar os dois testes novos de planejamento com `xfail(strict=True)` e removê-lo na Task 5.)

- [ ] **Step 6: Commit** — `feat(engines): faster-whisper registration, model specs, M2 profiles; ADR 0004`

---

### Task 2: Migração 0002 — `Chunk` e `ReviewIssue`; issues e `completed_with_warnings`

**Files:**
- Modify: `src/babelith/infrastructure/db/models.py`, `src/babelith/application/tasks.py:310-335` (`update_job_completion`)
- Create: `src/babelith/infrastructure/db/migrations/versions/0002_chunks_issues.py`, `src/babelith/application/issues.py`
- Test: `tests/integration/test_db.py`, `tests/integration/test_issues.py`

**Interfaces:**
- Produces:
  - **`Chunk`** (tabela `chunk`):
    - colunas: `id`, `job_id` (FK), `ordinal`, `core_start_ms`, `core_end_ms`, `read_start_ms`, `read_end_ms`, `plan_hash`, `task_id` (FK `task.id`) e `created_at`;
    - unicidade: `UniqueConstraint(job_id, ordinal)`.
  - **`ReviewIssue`** (tabela `review_issue`):
    - colunas: `id`, `job_id` (FK), `unit_key`, `code`, `severity` (`info|warning|blocker`), `message`, `excerpt` (nullable), `start_ms` / `end_ms` (nullable), `status` (`open|resolved`), `resolution` (nullable), `created_at` e `updated_at`;
    - unicidade: `UniqueConstraint(job_id, unit_key, code, start_ms)`, para que a reexecução do merge seja idempotente.
  - `open_issue(session, job_id, *, unit_key, code, severity, message, excerpt=None, start_ms=None, end_ms=None) -> ReviewIssue`: se já existir, atualiza `message`, `excerpt`, `end_ms` e `updated_at`.
  - `list_issues(session, job_id, status: str | None = "open") -> list[ReviewIssue]`.
  - `has_open_warnings(session, job_id) -> bool`.
  - `clear_issues(session, job_id, unit_key) -> int`: remove as issues abertas de uma unidade antes de recalculá-las.
  - `update_job_completion`: quando todas as tasks terminam `succeeded`, o job vai para `completed_with_warnings` se houver issue `warning` aberta, para `needs_review` se houver `blocker` aberta, e para `completed` nos demais casos.

- [ ] **Step 1: Escrever os testes que falham**
  - `test_db.py`: estender o roundtrip upgrade → downgrade(base) → upgrade, e o `compare_metadata == []` já cobre as tabelas novas. Acrescentar `test_downgrade_0002_to_0001_drops_new_tables`.
  - `test_issues.py`:
    - `test_open_issue_is_idempotent`: duas chamadas iguais deixam uma única linha.
    - `test_job_completed_with_warnings_when_open_warning`.
    - `test_job_needs_review_when_open_blocker`.
    - `test_job_completed_when_only_info`.
    - `test_clear_issues_scoped_to_unit`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/integration/test_issues.py tests/integration/test_db.py -q`
Expected: FAIL (`ImportError` / `compare_metadata` diferente).

- [ ] **Step 3: Implementar**
  - Models e migração `0002`, gerada por autogenerate como a `0001` e revisada à mão. `down_revision` = a revisão da 0001.
  - `issues.py`.
  - O ramo de `update_job_completion` descrito nas Interfaces.

- [ ] **Step 4: Rodar**

Run: o mesmo comando, mais `uv run pytest tests/integration/test_task_lifecycle.py -q`
Expected: PASS.

- [ ] **Step 5: Commit** — `feat(db): chunk and review_issue tables, issues service, completed_with_warnings`

---

### Task 3: Timeline do áudio — `audio_meta` com offset

**Files:**
- Modify: `src/babelith/media/ffprobe.py` (expor `start_time_ms` do formato e do stream), `src/babelith/application/stages.py` (`run_extract_audio`)
- Test: `tests/integration/test_media.py`, `tests/integration/test_worker.py`

**Interfaces:**
- Produces:
  - O output `audio_meta` (tipo `audio_meta`, ext `json`) de `extract_audio`, com:
    - `schema_version: 1`
    - `sample_rate: 16000`
    - `channels: 1`
    - `duration_ms`, medido pelo número de frames do WAV gerado
    - `timeline_offset_ms`
    - `stream_index`
  - `timeline_offset_ms = max(0, stream.start_time_ms - format.start_time_ms)`.
  - `audio_timeline_offset_ms(probe: ProbeResult, stream_index: int) -> int` em `ffprobe.py`. Um `start_time` ausente conta como 0.

- [ ] **Step 1: Escrever os testes que falham**
  - `test_media.py::test_audio_offset_from_delayed_audio`:
    - fixture FFmpeg com vídeo `testsrc` de 3 s e áudio `sine` de 2 s gerado com `-itsoffset 1.0`, em `.mkv`;
    - assert `audio_timeline_offset_ms(probe(p), idx)` está em `[950, 1050]`.
  - `test_audio_offset_zero_for_aligned_media`.
  - `test_worker.py`: o `extract_audio` do job fake produz o output `audio_meta`, com `duration_ms` igual a frames/16 (±1).

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/integration/test_media.py -q -k offset`
Expected: FAIL.

- [ ] **Step 3: Implementar** a função, e `run_extract_audio` passa a retornar os dois outputs.

- [ ] **Step 4: Rodar**

Run: `uv run pytest tests/integration/test_media.py tests/integration/test_worker.py -q`
Expected: PASS.

- [ ] **Step 5: Commit** — `feat(media): audio timeline offset recorded in audio_meta`

---

### Task 4: Planner de chunks e detecção de silêncio

**Files:**
- Create: `src/babelith/asr/chunking.py`, `src/babelith/media/silence.py`
- Test: `tests/unit/test_chunking.py`, `tests/integration/test_silence.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class ChunkSpec`: `ordinal: int`, `core: tuple[int,int]`, `read: tuple[int,int]`, `boundary: Literal["silence","forced","end"]`.
  - `@dataclass(frozen=True) class ChunkPlan`: `schema_version: int`, `duration_ms: int`, `params: dict[str,int]`, `chunks: tuple[ChunkSpec,...]`, `samples: tuple[tuple[int,int],...]`, `plan_hash: str`. Expõe `to_json() -> str` e `from_json(s) -> ChunkPlan`.
  - `plan_chunks(duration_ms: int, silences: Sequence[tuple[int,int]], *, target_ms=300_000, search_ms=15_000, overlap_ms=2_000) -> ChunkPlan`.
  - `language_samples(duration_ms, silences, n=5, window_ms=30_000) -> tuple[tuple[int,int],...]`.
  - `detect_silences(wav: Path, noise_db=-35, min_ms=300) -> list[tuple[int,int]]`.

**Algoritmo** (não é determinado só pelos testes):

```text
boundaries = [0]
k = 1
while k*target_ms < duration_ms - target_ms/5:           # último chunk ≥ 60 s; senão absorve o resto
    t = k*target_ms
    candidates = silêncios s com interseção em [t-search, t+search]
    if candidates: escolher o de maior duração clipada à janela (empate: centro mais próximo de t,
                   depois menor início); b = centro do trecho clipado; boundary="silence"
    else: b = t; boundary="forced"
    boundaries.append(b); k += 1
boundaries.append(duration_ms)
core_i = [boundaries[i], boundaries[i+1])
read_i = core_i, estendido em overlap_ms para cada lado cuja fronteira é "forced" (clamp a [0, duration))
plan_hash = sha256(canonical_json({duration_ms, params, chunks, samples}))
samples: as n regiões de não-silêncio mais longas ≥ 5 s, espalhadas (uma por quantil de n partes da
         duração; dentro do quantil, a maior região de fala), janela de window_ms centrada; se faltar
         fala, ignorar o quantil
```

- [ ] **Step 1: Escrever os testes que falham** (`test_chunking.py`)

```python
def test_core_covers_duration_without_gaps():
    p = plan_chunks(3*3600_000 + 1234, silences=[])
    assert p.chunks[0].core[0] == 0 and p.chunks[-1].core[1] == 3*3600_000 + 1234
    assert all(a.core[1] == b.core[0] for a, b in zip(p.chunks, p.chunks[1:]))

def test_boundary_snaps_to_longest_silence_in_window():
    p = plan_chunks(700_000, silences=[(290_000, 290_500), (305_000, 307_000), (400_000, 401_000)])
    assert p.chunks[0].core[1] == 306_000 and p.chunks[0].boundary == "silence"
    assert p.chunks[0].read == p.chunks[0].core   # sem overlap em fronteira de silêncio

def test_forced_boundary_gets_overlap():
    p = plan_chunks(700_000, silences=[])
    c0, c1 = p.chunks[0], p.chunks[1]
    assert c0.core[1] == 300_000 and c0.read[1] == 302_000 and c1.read[0] == 298_000

def test_short_media_single_chunk(): assert len(plan_chunks(45_000, []).chunks) == 1
def test_tail_shorter_than_60s_is_absorbed(): assert len(plan_chunks(340_000, []).chunks) == 1
def test_plan_is_deterministic_and_hash_changes_with_params(): ...
def test_plan_json_roundtrip(): ...
def test_language_samples_avoid_silence_and_spread(): ...   # amostras não intersectam silêncios
def test_language_samples_empty_when_all_silence(): ...
def test_zero_duration_rejected(): ...  # ValueError
```

  - `test_silence.py` (marca `ffmpeg`): WAV com `sine 2 s | anullsrc 3 s | sine 2 s` → um silêncio ≈ (2000, 5000) ±100 ms. WAV todo de seno → `[]`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/unit/test_chunking.py tests/integration/test_silence.py -q`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implementar**
  - `detect_silences`: `ffmpeg -nostdin -hide_banner -i wav -af silencedetect=noise=-35dB:d=0.3 -f null -`. Fazer parse de `silence_start` / `silence_end` no stderr. Um silêncio aberto no fim do arquivo vai até a duração.

- [ ] **Step 4: Rodar**
Expected: PASS.

- [ ] **Step 5: Commit** — `feat(asr): deterministic chunk planner and silencedetect`

---

### Task 5: Pipeline M2 e expansão dinâmica do DAG

**Files:**
- Create: `src/babelith/application/expansion.py`
- Modify:
  - `src/babelith/application/planning.py`
  - `src/babelith/application/stages.py` (`run_plan_chunks`)
  - `src/babelith/application/tasks.py` (hook em `commit_task` e em `try_cache_hit`)
- Test: `tests/integration/test_expansion.py`, `tests/integration/test_jobs.py` (remover os `xfail` da Task 1)

**Interfaces:**
- Consumes: `ChunkPlan`, `plan_chunks`, `detect_silences` e `language_samples` (Task 4); `audio_meta` (Task 3); `Chunk` (Task 2).
- Produces:
  - **`PIPELINE_M2`:**
    - `extract_audio`;
    - `plan_chunks` (CPU, engine `builtin_cpu`, depende de extract_audio);
    - `detect_language` (só com `source_locale == "auto"`; engine do ASR; depende de `plan_chunks`);
    - `merge_transcript` (CPU, `builtin_cpu`; depende de `plan_chunks` e, se existir, de `detect_language`);
    - as tasks `asr` **não** são criadas no `plan_tasks`.
  - `builtin_cpu` é registrado em `engines.yaml` (`kind: builtin`, `stage: cpu`). `resolve_engines` não exige essa engine no perfil.
  - **`expand_chunks(session, plan_task: Task, plan: ChunkPlan) -> int`:**
    - se já existem linhas `Chunk` para o job com o mesmo `plan_hash`, retorna 0 (idempotente);
    - se o `plan_hash` for diferente, levanta `BabelithError(INVALID_OUTPUT)`, porque o plano é determinístico e um plano divergente é corrupção;
    - caso contrário, cria uma task por chunk com:
      - `stage="asr"`, `unit_key=f"chunk:{ordinal:04d}"`, engine ASR do job, `state=pending`, `priority` igual à do `plan_task`;
      - dependências: `extract_audio`, `plan_chunks` e, se existir, `detect_language`;
      - a dependência `merge_transcript → asr_i`;
    - também cria as linhas `Chunk` (com `task_id`) e atualiza `job.progress_total`.
  - **Hook:** `commit_task` e `try_cache_hit` chamam `after_success(session, ws, task)` na mesma transação, antes de `update_job_completion`. Para `stage == "plan_chunks"`, ele lê o artefato `chunk_plan` e chama `expand_chunks`.
  - **`run_plan_chunks(ctx) -> StageOutcome`:** lê `audio_meta.duration_ms`, roda `detect_silences(audio_16k)` e `plan_chunks(..., **params)`, e produz o output `chunk_plan` (json). Os params vêm de `profile.params["chunking"]` e entram no fingerprint.

- [ ] **Step 1: Escrever os testes que falham** (`test_expansion.py`, com fixtures `db_session` e `make_job`)
  - `test_expand_creates_one_asr_task_per_chunk_and_links_merge`: plano com 3 chunks → 3 tasks `asr`, `chunk:0000..0002`, e `merge_transcript` depende das 3.
  - `test_expand_is_idempotent`: chamar duas vezes deixa 3 tasks e 3 chunks.
  - `test_expand_with_different_plan_hash_raises_invalid_output`.
  - `test_merge_not_ready_until_all_asr_succeeded`: com `refresh_readiness`, o merge fica `pending` com 2 de 3 tasks `asr` `succeeded`.
  - `test_cache_hit_of_plan_chunks_still_expands`: um segundo job com a mesma mídia e o mesmo perfil dá cache hit no `plan_chunks`, e as tasks `asr` são criadas mesmo assim.
  - `test_detect_language_only_when_auto`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/integration/test_expansion.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar** o que as Interfaces descrevem.
  - O executor M1 `run_asr` será substituído na Task 7. Até lá, `STAGE_EXECUTORS["asr"]` continua existindo, para não quebrar a suíte.

- [ ] **Step 4: Rodar**

Run: `uv run pytest tests/integration -q`
Expected: PASS. Pode haver falhas temporárias em `test_worker.py` por causa do pipeline novo: atualizar esses testes junto com a Task 7 e registrar a pendência no ledger.

- [ ] **Step 5: Commit** — `feat(planning): M2 pipeline with plan_chunks and idempotent DAG expansion`

---

### Task 6: Worker — ordem determinística, chave de lote e ocupação

**Files:**
- Modify: `src/babelith/application/worker.py`
- Test: `tests/unit/test_scheduler.py` (novo), `tests/integration/test_worker.py`

**Interfaces:**
- Consumes: `require_model` (Task 1).
- Produces:
  - `load_key(desc: EngineDescriptor, params: Mapping[str, Any]) -> str`: hash de `{engine_id, model, compute_type, device}`. Para builtin, é o `engine_id`.
  - `choose_batch(ready: Sequence[tuple[Task, Job]], key_of: Callable[[Task, Job], str]) -> str | None`: retorna a chave da task mais urgente. A ordem é prioridade desc, depois `job.created_at`, depois `task.unit_key`, depois `task.created_at`.
  - `_run_engine_batch(key)` processa as tasks da chave na ordem acima, de modo que os chunks saem em ordem de ordinal.
  - **Load payload:** `{"model_path": str, "model_id", "model_revision", "compute_type", "device", "behavior"}`.
  - **Evento `engine_loaded`:** `{engine_id, model_id, load_s, pid}`, onde `load_s` vem do payload do `ready`.
  - **Ocupação:** quando o deadline estoura, o batch só termina se existir task `ready` de **outra** chave. Senão, renova o deadline.
  - `choose_engine` é removido. Os testes do M1 que o usavam passam a usar `choose_batch`.

- [ ] **Step 1: Escrever os testes que falham**
  - `test_scheduler.py`:
    - `test_choose_batch_priority_then_job_fifo`;
    - `test_tasks_of_same_job_ordered_by_unit_key`;
    - `test_different_models_are_different_batches` (dois jobs: `large-v3` e `large-v3-turbo` → chaves diferentes);
    - `test_load_key_ignores_non_load_params` (mudar `beam_size` mantém a chave).
  - `test_worker.py`:
    - `test_occupancy_deadline_does_not_reload_when_no_other_engine`: `stage_max_occupancy_minutes` minúsculo e 3 chunks fake → um único `engine_started` no job;
    - `test_occupancy_yields_to_other_key`: dois jobs com modelos fake diferentes → dois loads.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/unit/test_scheduler.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar.**

- [ ] **Step 4: Rodar**

Run: `uv run pytest tests/unit/test_scheduler.py tests/integration/test_worker.py -q`
Expected: PASS. Os testes de worker que dependem do executor de chunk podem ficar para a Task 7, e isso vai para o ledger.

- [ ] **Step 5: Commit** — `feat(worker): deterministic batch order, load-key batching, occupancy without needless reload`

---

### Task 7: Contrato de chunk, runtime fake e executores `asr` / `detect_language`

**Files:**
- Create: `src/babelith/asr/language.py` (`aggregate_language`; contrato descrito na Task 9, implementado e testado aqui)
- Modify:
  - `src/babelith/engines/contracts.py`
  - `src/babelith/asr/schema.py`
  - `src/babelith/runtimes/fake/fake_engine.py`
  - `src/babelith/application/stages.py`
  - `src/babelith/application/worker.py` (fingerprint)
- Test:
  - `tests/unit/test_asr_schema.py`
  - `tests/unit/test_language_agg.py` (os 4 testes listados na Task 9)
  - `tests/unit/test_engine_contracts.py`
  - `tests/integration/test_supervisor.py`
  - `tests/integration/test_worker.py`
  - `tests/unit/test_stage_errors.py`

**Interfaces:**
- Produces:
  - `ASRChunkRequest(_Contract)`:
    - `schema_version: Literal[1]`, `kind: Literal["transcribe"]`;
    - `audio_path: str`, `read_ms: tuple[int,int]`, `core_ms: tuple[int,int]`;
    - `language: str | None` (código ISO-639-1, `zh` / `en`);
    - `params: dict[str, Any]`, `output_path: str`.
  - `LanguageDetectRequest(_Contract)`: `schema_version`, `kind: Literal["detect_language"]`, `audio_path`, `samples_ms: list[tuple[int,int]]`, `output_path`.
  - `ASRResult` ganha `window_ms: tuple[int,int]` e `speech_ms: list[tuple[int,int]] | None`. A validação passa a exigir `window_ms[0] <= start_ms` e `end_ms <= window_ms[1]`, em lugar de `end <= audio_duration_ms`, porque os tempos são **absolutos no WAV**.
  - `LanguageDetectResult`: `schema_version: 1`, `samples: list[{window_ms, language: str, probability: float}]`.
  - `run_asr_chunk(ctx) -> StageOutcome`:
    - acha o `Chunk` pelo `task.unit_key`, monta o request e valida a saída;
    - **segmentos fora da janela são clampados ao `read`, e os de duração zero são descartados.** Isso é feito no core, por `sanitize_segments(result) -> tuple[ASRResult, int]`, que retorna o número de correções e entra nas métricas, em vez de falhar;
    - output `asr_chunk` (json);
    - métricas: `segments`, `speech_ms_total`, `infer_s`, `rtf_chunk`, `sanitized`.
  - `run_detect_language(ctx)`: output `language_detection`.
  - O idioma passado ao ASR vem, em ordem: do `source_locale` do job; senão, do resultado agregado do `language_detection` via `aggregate_language` (implementado nesta task); senão, `None`.
  - **Fingerprint de `asr`:** hashes de `audio_16k`, `chunk_plan` e `language_detection` (se houver), mais `{"core": …, "read": …, "locale": job.source_locale}` e o `model_id` / `model_revision` vindos de `require_model`. O `task_fingerprint` ganha um parâmetro opcional `model: tuple[str,str] | None`, que substitui os campos do descriptor quando dado.
  - **Fake engine:** responde `transcribe` com segmentos de 2 000 ms em tempo absoluto dentro de `read`. `speech_ms` é igual a `read`, exceto nas regiões `behavior.silent_ms`. Comportamentos novos:
    - `silent_ms: [[a,b],...]`: não gera fala nessas regiões;
    - `inject: [{"at_ms": int, "kind": "repeat"|"in_silence"|"phantom"|"out_of_window"}]`;
    - `language: "en"`;
    - `detect: [{"language", "probability"}, ...]` por amostra.

- [ ] **Step 1: Escrever os testes que falham**
  - `test_asr_schema.py`:
    - `test_segment_outside_window_rejected_by_schema`: o contrato estrito continua rejeitando;
    - `test_sanitize_clamps_and_counts`: um segmento `[read_end-500, read_end+700)` é clampado e conta 1;
    - `test_empty_result_valid`: `segments=[]` com `speech_ms=[]` é válido.
  - `test_worker.py` (perfil fake, fixture WAV de 12 min, `chunking.target_ms=240_000`):
    - `test_fake_job_runs_all_chunks_in_order`: 3 tasks `asr` `succeeded`, um único `engine_started`, e os `TaskAttempt.started_at` em ordem de `unit_key`;
    - `test_silent_chunk_is_valid_empty` (Review Focus 1): `silent_ms` cobre o chunk 1, ele termina `succeeded` com 0 segmentos, sem issue;
    - `test_auto_locale_runs_detect_language_first`.
  - `test_supervisor.py`: `test_fake_transcribe_window_absolute_times`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/unit/test_asr_schema.py tests/integration/test_worker.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar.** O executor M1 `run_asr` é removido, e `STAGE_EXECUTORS["asr"] = run_asr_chunk`.

- [ ] **Step 4: Rodar a suíte inteira**

Run: `uv run pytest -m "ffmpeg or not ffmpeg" -q`
Expected: PASS. Os testes do M1 adaptados ao novo pipeline têm Ruling no ledger.

- [ ] **Step 5: Commit** — `feat(asr): chunk request contract, sanitizer, fake runtime windows, chunk and language executors`

---

### Task 8: Runtime persistente faster-whisper

**Files:**
- Create: `runtimes/faster_whisper/fw_engine.py`, `runtimes/faster_whisper/fw_core.py` (helpers puros, sem import de faster-whisper)
- Keep: `run_asr.py` (harness do M0, só referência)
- Test: `tests/unit/test_fw_core.py` (importa `fw_core` por caminho; roda no venv do core), `tests/integration/test_fw_runtime.py` (marcas `models`, `slow`)

**Interfaces:**
- Consumes: `rt_protocol.serve(handler)` e `EngineFailure(code, message)` (M1); `ASRChunkRequest` e `LanguageDetectRequest` (Task 7); o load payload (Task 6).
- Produces (`fw_core.py`, puro, com stdlib e numpy):
  - `read_window(wav_path: str, start_ms: int, end_ms: int) -> numpy.ndarray`: float32 mono 16 kHz via `wave.setpos`. Valida o formato.
  - `to_abs(seg_start_s: float, seg_end_s: float, read_start_ms: int, read_end_ms: int) -> tuple[int,int]`: arredonda e clampa.
  - `is_oom(exc: BaseException) -> bool`: verdadeiro quando a mensagem contém `out of memory`, `CUDA_ERROR_OUT_OF_MEMORY` ou `cudaErrorMemoryAllocation`.
  - `transcribe_kwargs(params: dict, language: str | None) -> dict`:
    - aplica os defaults da ADR 0004 (`condition_on_previous_text=False`, `vad_filter=True`, `temperature=[0.0,0.2,0.4,0.6,0.8,1.0]`, `compression_ratio_threshold=2.4`, `log_prob_threshold=-1.0`, `no_speech_threshold=0.6`, `task="transcribe"`);
    - usa `initial_prompt` por prefixo de idioma;
    - remove `model`, `compute_type`, `device`, `batched`, `behavior`, `initial_prompt` (o mapa).
- **Comportamento do `fw_engine.py`:**
  - `load`: registra as DLLs (`_cuda_dlls`), cria `WhisperModel(model_path, device, compute_type)` e responde com `{engine_version, model_id, device, load_s}`.
  - `transcribe`:
    - lê a janela e calcula `speech_ms` com `faster_whisper.vad.get_speech_timestamps(audio, VadOptions())`, convertido para ms absolutos;
    - chama `model.transcribe(audio, **transcribe_kwargs)` e itera o gerador, emitindo `progress(fraction=seg.end/janela)` por segmento;
    - grava o `ASRResult` com `window_ms=read`;
    - CUDA OOM vira `EngineFailure("OOM", …)`; WAV inválido vira `INVALID_INPUT`.
  - `detect_language`: para cada amostra, chama `model.detect_language(audio_amostra)` (faster-whisper ≥ 1.1) e devolve o idioma e a probabilidade.
  - A mensagem de erro nunca inclui texto transcrito.

- [ ] **Step 1: Escrever os testes que falham**
  - `test_fw_core.py`:
    - `test_read_window_exact_samples` (WAV gerado: os samples 16000..32000 batem);
    - `test_read_window_rejects_48k`;
    - `test_to_abs_clamps`;
    - `test_is_oom_variants`;
    - `test_transcribe_kwargs_defaults_and_zh_prompt`;
    - `test_transcribe_kwargs_never_translate`: mesmo com `task: translate` nos params, o resultado é `transcribe`.
  - `test_fw_runtime.py` (`models`, `slow`): usa o runtime real com `faster-whisper-tiny` em `device=cpu`, `compute_type=int8`. O WAV de fixture vem de `corpus/en_10min`, limitado a 60 s via FFmpeg em `tmp_path`; se o corpus não existir, `skip` com motivo.
    - Duas requests na mesma instância (janelas `[0,30000)` e `[30000,60000)`) dão um só `ready`, segmentos dentro das janelas e `speech_ms` não vazio.
    - Uma janela de silêncio gerado (`anullsrc`) dá `segments == []`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/unit/test_fw_core.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar** `fw_core.py` e `fw_engine.py`, no estilo do `fake_engine.py`, com `serve(Handler)`.

- [ ] **Step 4: Rodar**
  - Run: `uv run pytest tests/unit/test_fw_core.py -q` → PASS.
  - Run: `uv run pytest tests/integration/test_fw_runtime.py -m models -q` → PASS (CPU, tiny, < 2 min).
  - Smoke GPU manual, em foreground: `uv run python scripts/m2/smoke_fw.py --model large-v3 --seconds 120`. O script mínimo é criado neste passo; ele importa o `en_10min` e roda job + worker em workspace temporário.
  - Expected: exit 0; um só `engine_loaded`; `rtf_chunk` < 0,2.

- [ ] **Step 5: Commit** — `feat(runtime): persistent faster-whisper engine with windowed reads, VAD regions, OOM mapping`

---

### Task 9: Merge, normalização, alucinação, idioma e SRT

**Files:**
- Create: `src/babelith/asr/merge.py`, `src/babelith/asr/normalize.py`, `src/babelith/asr/transcript.py` (`language.py` vem da Task 7)
- Modify: `src/babelith/asr/hallucination.py`, `src/babelith/application/stages.py` (`run_merge_transcript`)
- Test:
  - `tests/unit/test_merge.py`
  - `tests/unit/test_normalize.py`
  - `tests/unit/test_language_agg.py`
  - `tests/unit/test_hallucination.py`
  - `tests/integration/test_merge_stage.py`

**Interfaces:**
- Consumes: `ChunkPlan` (Task 4), `ASRResult` com janelas (Task 7), `audio_meta` (Task 3), `open_issue` / `clear_issues` (Task 2), `flag_segments` (existente), `render_srt` / `Cue` (existente).
- Produces:
  - `merge_chunks(plan: ChunkPlan, results: Sequence[ASRResult]) -> MergeResult`, com `segments: list[MergedSegment]` e `conflicts: list[BoundaryConflict]`.
    - Cada `MergedSegment` tem: `ordinal`, `chunk_ordinal`, `start_ms`, `end_ms`, `text_raw`, `avg_logprob`, `compression_ratio` e `no_speech_prob`.
    - **Atribuição:** um segmento pertence ao chunk cujo `core` contém o centro `(start+end)//2`. Fora do core do próprio chunk, ele é descartado como duplicata da leitura vizinha.
    - **Conflito:** quando, depois da atribuição, dois segmentos consecutivos de chunks diferentes se sobrepõem em tempo por > 500 ms e `difflib.SequenceMatcher` de textos normalizados dá ratio < 0.6, o caso entra em `BoundaryConflict(start_ms, end_ms, chunk_ordinals)`. Os dois segmentos são mantidos.
    - **Saída:** ordenada por `(start_ms, end_ms)`. `end_ms` ≥ `start_ms + 1`. Sobreposição residual ≤ 500 ms (não conflito) é cortada no fim do segmento anterior, com flag `timing_adjusted`; segmentos em conflito ficam intactos (a issue sinaliza).
  - `normalize_text(text: str, locale: str) -> str`:
    - NFC e trim de espaços;
    - colapsa espaços múltiplos;
    - `zh-TW` / `zh-HK` / `zh-Hant` usam OpenCC `s2t`; os demais `zh*` usam `t2s`;
    - não altera números nem pontuação latina.
  - `aggregate_language(det: LanguageDetectResult) -> tuple[str | None, float, bool]`: (idioma, share, incerto). `share` = soma das probabilidades do vencedor / soma total. É incerto se `share < 0.7` ou se o vencedor ganha em menos de 3 de 5 amostras.
  - `TranscriptDoc` (Pydantic, `extra=forbid`):
    - `schema_version: 1`, `media_id`, `job_id`, `locale`, `timeline_offset_ms`, `duration_ms`, `timing_granularity: "segment"`, `plan_hash`;
    - `segments: [{id: "seg_{ordinal:05d}", ordinal, chunk_ordinal, start_ms, end_ms, text_raw, text_normalized, flags: list[str], excluded: bool}]`;
    - `language: {detected, probability, uncertain}`.
    - Tempos na timeline do **WAV**. O offset é aplicado só na renderização do SRT.
  - `run_merge_transcript(ctx) -> StageOutcome`, com outputs `transcript` (json) e `srt_source` (srt). Em sequência:
    1. `clear_issues(job, "transcript")`;
    2. merge;
    3. `flag_segments(segments, locale, phantoms, speech_intervals=união de speech_ms)`;
    4. aplicar a política da ADR 0004 e abrir issues (`unit_key="transcript"`, `start_ms` do segmento, `excerpt` = texto até 200 chars);
    5. `ASR_BOUNDARY_CONFLICT` para os conflitos;
    6. `LANGUAGE_UNCERTAIN` se for o caso;
    7. SRT dos segmentos com `excluded == False` e texto não vazio, deslocados por `timeline_offset_ms`.
  - Métricas: `segments`, `excluded`, `flags_by_type`, `issues`, `conflicts`, `speech_ms_total`.
  - Códigos de issue (strings, sem enum novo em `ErrorCode`): `ASR_SUSPECT_HALLUCINATION`, `ASR_BOUNDARY_CONFLICT`, `LANGUAGE_UNCERTAIN`.

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/unit/test_merge.py
def test_overlap_duplicate_kept_once():           # Review Focus 3
    plan = plan_chunks(700_000, [])               # fronteira forçada em 300 000 com overlap de 2 s
    a = result(window=(0, 302_000), segs=[(299_000, 301_500, "hello world")])
    b = result(window=(298_000, 602_000), segs=[(299_100, 301_400, "hello world")])
    m = merge_chunks(plan, [a, b, empty(...)])
    assert [s.text_raw for s in m.segments] == ["hello world"] and m.conflicts == []

def test_divergent_overlap_text_is_conflict_not_dropped(): ...
def test_segment_assigned_by_center_not_start(): ...
def test_order_and_non_overlap_after_merge(): ...
def test_no_text_lost_property():                  # todo segmento cujo centro está em algum core aparece uma vez
    ...
def test_cjk_text_preserved_exactly(): ...         # text_raw idêntico byte a byte
```

Os outros testes unitários:
- `test_normalize.py`:
  - `test_zh_cn_traditional_to_simplified` (`"這個"` → `"这个"`);
  - `test_zh_tw_simplified_to_traditional`;
  - `test_en_untouched_except_spaces`;
  - `test_raw_preserved_in_doc`.
- `test_language_agg.py`:
  - `test_majority_confident`;
  - `test_mixed_is_uncertain`;
  - `test_low_share_is_uncertain`;
  - `test_no_samples_returns_none_uncertain`.

`test_merge_stage.py`, com o worker e o perfil fake, mais injeções:
- `test_text_in_silence_excluded_from_srt_with_issue`;
- `test_repeat_loop_flagged_with_issue_kept_in_text`;
- `test_job_ends_completed_with_warnings_when_issues`;
- `test_srt_shifted_by_timeline_offset` (Review Focus 2): mídia com áudio atrasado em 1 s (fixture da Task 3) → o primeiro cue começa ≥ 1000 ms;
- `test_out_of_window_segment_sanitized_not_failed`;
- `test_merge_rerun_does_not_duplicate_issues`;
- `test_auto_locale_mixed_detection_opens_language_issue`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/unit/test_merge.py tests/unit/test_normalize.py tests/integration/test_merge_stage.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar.**

- [ ] **Step 4: Rodar a suíte inteira**

Run: `uv run pytest -m "ffmpeg or not ffmpeg" -q`
Expected: PASS.

- [ ] **Step 5: Commit** — `feat(asr): chunk merge with core assignment, normalization, hallucination policy, issues, SRT`

---

### Task 10: CLI e e2e com kill/restart

**Files:**
- Create: `src/babelith/cli/export_cmd.py`
- Modify:
  - `src/babelith/cli/jobs_cmd.py`
  - `src/babelith/cli/__init__.py`
  - `src/babelith/application/jobs.py` (`job_status` com chunks)
- Test: `tests/integration/test_cli_jobs.py`, `tests/e2e/test_m2_cli_e2e.py`

**Interfaces:**
- Produces:
  - **`babelith jobs issues <job-id> [--all] [--json]`:** tabela com código, severidade, tempo `hh:mm:ss` e mensagem. Retorna exit 0 sempre que o job existe, e exit 2 para job inexistente.
  - **`job_status`** ganha:
    - `chunks: {total, succeeded, running, failed}`;
    - `issues_open: int`;
    - `outputs: {"srt_source": <path do artefato>}` quando houver.
  - **`babelith export <job-id> --format srt [--json]`:**
    - copia o artefato `srt_source` para `ws.root/exports/<course-slug>/<media-slug>/<locale>/r<revision>/<media-stem>.<locale>.srt`;
    - o slug é ASCII e seguro, via `safe_join`; nunca grava fora do workspace e nunca sobrescreve (sufixo `-2`…);
    - job sem transcrição → exit 5 com "transcrição ainda não concluída".
  - O formato `vtt` fica para o M3 e responde exit 2 com "formato não suportado no M2".

- [ ] **Step 1: Escrever os testes que falham**
  - `test_m2_cli_e2e.py`: via `uv run babelith …`, no workspace Unicode do M1, perfil fake, mídia de 12 min com `chunking.target_ms=240_000`.
    - `test_m2_flow_import_create_worker_export`: SRT exportado no caminho esperado, UTF-8 e cues em ordem.
    - `test_kill_worker_twice_mid_asr_no_chunk_repeated` (Review Focus 4):
      1. iniciar o worker com o fake usando `delay_ms`;
      2. esperar `chunks.succeeded >= 1` e matar a árvore;
      3. reiniciar, esperar `chunks.succeeded >= 2` e matar de novo;
      4. reiniciar com `--until-idle`.

      Asserts:
      - todas as tasks `asr` `succeeded`;
      - cada chunk tem exatamente **um** `TaskAttempt` com status `succeeded`, e os chunks concluídos antes do kill não ganham nova tentativa;
      - os chunks interrompidos têm um attempt `interrupted`;
      - o número de linhas `Chunk` é igual ao do plano;
      - o job termina `completed`.
    - `test_export_never_overwrites`: exportar duas vezes gera o sufixo `-2`.
  - `test_cli_jobs.py`: `test_jobs_issues_lists_open_issues_json`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/e2e/test_m2_cli_e2e.py tests/integration/test_cli_jobs.py -q`
Expected: FAIL.

- [ ] **Step 3: Implementar.**

- [ ] **Step 4: Rodar a suíte inteira**

Run: `uv run pytest -m "ffmpeg or not ffmpeg" -q`
Expected: PASS.

- [ ] **Step 5: Commit** — `feat(cli): jobs issues, chunk status, SRT export; M2 e2e with double kill/restart`

---

### Task 11: Ferramentas do gate de 3 h, runbook e status

**Files:**
- Create:
  - `scripts/m2/gate_run.ps1`
  - `scripts/m2/gate_report.py`
  - `docs/runbooks/m2-asr.md`
  - `docs/benchmarks/M2.md` (esqueleto preenchido pelo relatório)
- Modify: `docs/STATUS.md`, `README.md` (fluxo do M2)
- Test: `tests/unit/test_gate_report.py`

**Interfaces:**
- Produces:
  - **`gate_run.ps1 -Media <path> -Source zh-CN [-Profile balanced] [-Workspace <dir>]`**, executado pelo usuário no próprio terminal:
    1. `import`, `jobs create --mode subtitles`;
    2. inicia o worker em processo filho;
    3. faz polling de `jobs status --json`. Quando `chunks.succeeded` passa de 25 %, mata a árvore (`taskkill /T /F`) e reinicia. Quando passa de 60 %, mata de novo e reinicia com `--until-idle`;
    4. no fim, chama `gate_report.py`;
    5. registra tudo em `logs/m2-gate-<ts>.log`.
  - **`gate_report.py <job-id> [--workspace]`** escreve um relatório JSON e Markdown com estes checks, cada um `PASS`/`FAIL`:
    - `coverage`: os `core` dos chunks cobrem `[0, duration)` sem lacunas;
    - `no_chunk_repeated`: nenhum chunk com > 1 attempt `succeeded`, e nenhum chunk `succeeded` antes de um kill reexecutado depois;
    - `kills_observed >= 2`: há attempts `interrupted` em pelo menos duas sessões de worker diferentes;
    - `asr_load_per_worker_session == 1`: eventos `engine_loaded` do ASR por `worker_session`;
    - `zero_unflagged_loops`: rodar `flag_segments` de novo sobre o transcript e conferir que todo segmento com `REPEAT` tem issue;
    - `no_text_in_silence_without_issue`;
    - `srt_valid`: ordem, `end > start` e offset aplicado;
    - `boundaries`: lista dos tipos de fronteira (`silence` / `forced`).

    Também registra as métricas: RTF total, RTF por chunk (p50/p95), `load_s`, pico de VRAM (amostrado por `nvidia-smi` no `gate_run.ps1`), RAM do runtime, segmentos, issues por tipo e duração da mídia.
  - A função pura `evaluate_gate(snapshot: dict) -> dict[str, bool]` é testável sem DB.

- [ ] **Step 1: Escrever os testes que falham** (`test_gate_report.py`)
  - `test_repeated_chunk_fails_gate`;
  - `test_single_kill_fails_kills_check`;
  - `test_two_loads_in_one_session_fails`;
  - `test_all_good_passes`.

- [ ] **Step 2: Rodar e ver falhar**
Expected: FAIL.

- [ ] **Step 3: Implementar.**
  - O runbook explica: pré-requisitos, comando do gate, como acompanhar o log, como interpretar o relatório e o que fazer com issues.
  - `STATUS.md`: gate do M2 com os itens técnicos automatizados em PASS e o item "aula ≥ 3 h" `NOT_RUN` até o usuário rodar.

- [ ] **Step 4: Verificação completa**
  - `uv run pytest -m "ffmpeg or not ffmpeg"; echo "exit=$?"`
  - `uv run ruff check; echo "exit=$?"`
  - `uv run ruff format --check; echo "exit=$?"`
  - `uv run pyright; echo "exit=$?"`

  Expected: todos exit 0, com a contagem de pulados reportada.

- [ ] **Step 5: Commit** — `docs(m2): gate runner and report, runbook, status`

- [ ] **Step 6 (usuário):** rodar no terminal

```powershell
pwsh scripts/m2/gate_run.ps1 -Media "C:\DEV\BABELITH\vids\01..第一课线稿以及线稿的重要性_1.mp4" -Source zh-CN
```

Depois, preencher `docs/benchmarks/M2.md` com o relatório e marcar o gate.

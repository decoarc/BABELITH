"""Voice profiles (spec §5.5, ADR 0006): an authorized reference voice and its calibrated rate.

``<voices>/<id>/voice.yaml`` + ``reference.<ext>``. A reference is only ever added explicitly
(``babelith voices add``); the teacher's voice is never extracted. The speech rate is measured
per TTS engine (``voices calibrate``); until then the provisional default applies.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import utcnow_iso

DEFAULT_RATE_SPS = 5.5  # spec §5.5.1: provisional until calibration, not a measurement
NO_VOICE = "none"
EXIT_CONFLICT = 5


class VoiceRate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mean_sps: float
    stdev_sps: float
    n: int
    measured_at: str


class VoiceProfile(BaseModel):
    model_config = ConfigDict(extra="ignore")  # M0 voice.yaml files carry extra keys

    id: str
    label: str = ""
    locale: str = "pt-BR"
    reference_wav: str
    reference_text: str
    reference_sha256: str = ""
    consent_note: str = ""
    rates: dict[str, VoiceRate] = {}

    def rate_for(self, engine_id: str) -> tuple[float, bool]:
        r = self.rates.get(engine_id)
        return (r.mean_sps, True) if r is not None else (DEFAULT_RATE_SPS, False)


def _check_id(voice_id: str) -> None:
    if not voice_id or not voice_id.replace("-", "").replace("_", "").isalnum():
        raise BabelithError(ErrorCode.INVALID_INPUT, f"id de voz inválido: {voice_id!r}")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _yaml_path(voices_dir: Path, voice_id: str) -> Path:
    return voices_dir / voice_id / "voice.yaml"


def _write(voices_dir: Path, v: VoiceProfile) -> None:
    path = _yaml_path(voices_dir, v.id)
    tmp = path.with_suffix(".yaml.tmp")
    data: dict[str, Any] = v.model_dump(mode="json")
    text = str(yaml.safe_dump(data, allow_unicode=True, sort_keys=True))  # pyright: ignore[reportUnknownMemberType]
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def load_voice(voices_dir: Path, voice_id: str) -> VoiceProfile:
    _check_id(voice_id)
    path = _yaml_path(voices_dir, voice_id)
    if not path.is_file():
        raise BabelithError(
            ErrorCode.INVALID_INPUT,
            f"voz {voice_id!r} não encontrada (use: babelith voices add)",
        )
    data: Any = yaml.safe_load(path.read_text("utf-8")) or {}
    v = VoiceProfile.model_validate(data)
    if not v.reference_sha256 and Path(v.reference_wav).is_file():
        v = v.model_copy(update={"reference_sha256": _sha256(Path(v.reference_wav))})
    return v


def list_voices(voices_dir: Path) -> list[VoiceProfile]:
    if not voices_dir.is_dir():
        return []
    out: list[VoiceProfile] = []
    for d in sorted(voices_dir.iterdir()):
        if (d / "voice.yaml").is_file():
            try:
                out.append(load_voice(voices_dir, d.name))
            except (BabelithError, ValueError):
                continue
    return out


def add_voice(
    voices_dir: Path, voice_id: str, wav: Path, text: str, consent: str, label: str = ""
) -> VoiceProfile:
    """Copy an authorized reference into the workspace. The source file is only read."""
    _check_id(voice_id)
    if not wav.is_file():
        raise BabelithError(ErrorCode.INVALID_INPUT, f"arquivo de referência não encontrado: {wav}")
    if not text.strip():
        raise BabelithError(ErrorCode.INVALID_INPUT, "a transcrição da referência está vazia")
    target_dir = voices_dir / voice_id
    if target_dir.exists():
        raise BabelithError(
            ErrorCode.INVALID_INPUT, f"a voz {voice_id!r} já existe", {"exit": EXIT_CONFLICT}
        )
    target_dir.mkdir(parents=True)
    ref = target_dir / f"reference{wav.suffix.lower() or '.wav'}"
    shutil.copyfile(wav, ref)
    v = VoiceProfile(
        id=voice_id, label=label or voice_id, reference_wav=str(ref), reference_text=text.strip(),
        reference_sha256=_sha256(ref), consent_note=consent.strip(),
    )  # fmt: skip
    _write(voices_dir, v)
    return v


def save_rate(
    voices_dir: Path, voice_id: str, engine_id: str, mean: float, stdev: float, n: int
) -> VoiceProfile:
    v = load_voice(voices_dir, voice_id)
    rate = VoiceRate(
        mean_sps=round(mean, 3), stdev_sps=round(stdev, 3), n=n, measured_at=utcnow_iso()
    )
    v = v.model_copy(update={"rates": {**v.rates, engine_id: rate}})
    _write(voices_dir, v)
    return v

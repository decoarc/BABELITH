"""Profiles, voices and glossaries for the New job screen (ADR 0009 §7)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request

from babelith.api.deps import api_state
from babelith.api.schemas import MissingEngine, ProfileOut, VoiceOut
from babelith.application.jobs import DEFAULT_GLOSSARIES_DIR
from babelith.application.planning import PROFILE_STAGES, SUBTITLE_STAGES
from babelith.config.settings import Profile, load_profile
from babelith.domain.errors import BabelithError
from babelith.engines.contracts import EngineDescriptor
from babelith.engines.registry import load_registry, require_engine, require_model
from babelith.voices.profile import list_voices

router = APIRouter(tags=["catalog"])

Mode = Literal["subtitles", "audio", "full"]


def _missing(
    profile: Profile, registry: dict[str, EngineDescriptor], models_root: Path
) -> list[MissingEngine]:
    """Engines and model weights the profile needs but this machine lacks (nothing is fetched)."""
    out: list[MissingEngine] = []
    for stage in PROFILE_STAGES:
        engine_id = profile.stages.get(stage)
        if engine_id is None:
            continue
        try:
            desc = require_engine(registry, engine_id)
            if desc.models:
                require_model(desc, str(profile.params.get(stage, {}).get("model")), models_root)
        except BabelithError as e:
            out.append(MissingEngine(stage=stage, engine_id=engine_id, message=e.message))
    return out


@router.get("/profiles")
def profiles(request: Request) -> list[ProfileOut]:
    st = api_state(request)
    registry = load_registry(st.ctx.engines_path)
    out: list[ProfileOut] = []
    for path in sorted(st.ctx.profiles_dir.glob("*.yaml")):
        try:
            profile = load_profile(path.stem, st.ctx.profiles_dir)
        except (BabelithError, ValueError):
            continue
        missing = _missing(profile, registry, st.ctx.ws.models_dir)
        stages_missing = {m.stage for m in missing}
        modes: list[Mode] = []
        if not stages_missing & set(SUBTITLE_STAGES):
            modes.append("subtitles")
            if not stages_missing:
                modes.extend(("audio", "full"))
        out.append(ProfileOut(name=profile.name, stages=dict(profile.stages), missing=missing,
                              modes=modes))  # fmt: skip
    return out


@router.get("/voices")
def voices(request: Request) -> list[VoiceOut]:
    st = api_state(request)
    return [VoiceOut(id=v.id, label=v.label, locale=v.locale, calibrated=bool(v.rates))
            for v in list_voices(st.ctx.ws.voices_dir)]  # fmt: skip


@router.get("/glossaries")
def glossaries() -> list[str]:
    return sorted(p.stem for p in DEFAULT_GLOSSARIES_DIR.glob("*.yaml"))

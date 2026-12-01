"""Pure helpers of the Hy-MT2 runtime (ADR 0005 §3). Stdlib only, testable from the core.

Prompts are copied from the Hy-MT2 model card: "Default Translation" + "Terminology", and the
opt-in "Structured Data 2" (background information) for read-only context. Chinese prompts
for Chinese sources, English prompts otherwise; target names in the prompt's own language.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

ZH_DEFAULT = (
    "将以下文本翻译为{target_lang}，注意只需要输出翻译后的结果，不要额外解释：\n\n{source_text}"
)
ZH_TERMS_HEAD = "参考下面的翻译：\n{pairs}\n"
ZH_PAIR = "{src} 翻译成 {tgt}"
ZH_BACKGROUND = (
    "【背景信息】\n{background_text}\n\n请结合背景信息将以下文本翻译为{target_lang}。\n\n"
    "【待翻译文本】\n{source_text}"
)
EN_DEFAULT = (
    "Translate the following text into {target_lang}. Note that you should only output the "
    "translated result without any additional explanation:\n\n{source_text}"
)
EN_TERMS_HEAD = "Reference the following translations:\n{pairs}\n\n"
EN_PAIR = "{src} translates to {tgt}"
EN_BACKGROUND = (
    "[Background Information]\n{background_text}\n\nPlease translate the following text into "
    "{target_lang}, taking the provided background information into consideration.\n\n"
    "[Source Text]\n{source_text}"
)
TARGET_NAMES = {
    "pt-br": {"zh": "巴西葡萄牙语", "en": "Brazilian Portuguese"},
    "pt": {"zh": "葡萄牙语", "en": "Portuguese"},
    "en": {"zh": "英语", "en": "English"},
    "zh-cn": {"zh": "简体中文", "en": "Simplified Chinese"},
    "zh": {"zh": "中文", "en": "Chinese"},
}
# Recommended sampling for 1.8B/7B, from the model card (no default system prompt).
CARD_SAMPLING: dict[str, Any] = {
    "temperature": 0.7, "top_p": 0.6, "top_k": 20, "repetition_penalty": 1.05,
}  # fmt: skip
TEMPLATES = ("default", "background")
_QUOTES = {'"': '"', "'": "'", "“": "”", "‘": "’", "「": "」", "『": "』", "«": "»"}
_OOM_MARKERS = ("out of memory", "cudaerrormemoryallocation", "cuda_error_out_of_memory")


def prompt_lang(src_locale: str) -> str:
    return "zh" if src_locale.lower().startswith("zh") else "en"


def target_name(tgt_locale: str, lang: str) -> str:
    key = tgt_locale.lower()
    names = TARGET_NAMES.get(key) or TARGET_NAMES.get(key.split("-")[0])
    if names is None:
        raise ValueError(f"idioma de destino sem nome no prompt: {tgt_locale!r}")
    return names[lang]


def matching_terms(text: str, glossary: Sequence[Mapping[str, str]]) -> list[Mapping[str, str]]:
    low = text.lower()
    return [g for g in glossary if g["source"].lower() in low]


def build_prompt(
    text: str,
    src_locale: str,
    tgt_locale: str,
    glossary: Sequence[Mapping[str, str]],
    template: str = "default",
    context_before: Sequence[str] = (),
    context_after: Sequence[str] = (),
) -> str:
    if template not in TEMPLATES:
        raise ValueError(f"template de prompt desconhecido: {template!r}")
    lang = prompt_lang(src_locale)
    target = target_name(tgt_locale, lang)
    terms = matching_terms(text, glossary)
    head = ""
    if terms:
        pair, head_t = (ZH_PAIR, ZH_TERMS_HEAD) if lang == "zh" else (EN_PAIR, EN_TERMS_HEAD)
        pairs = "\n".join(pair.format(src=g["source"], tgt=g["preferred"]) for g in terms)
        head = head_t.format(pairs=pairs)
    background = "\n".join([*context_before, *context_after])
    if template == "background" and background:
        body = ZH_BACKGROUND if lang == "zh" else EN_BACKGROUND
        return head + body.format(background_text=background, target_lang=target,
                                  source_text=text)  # fmt: skip
    body = ZH_DEFAULT if lang == "zh" else EN_DEFAULT
    return head + body.format(target_lang=target, source_text=text)


def clean_output(text: str) -> str:
    """Strip whitespace and one pair of surrounding quotes (only when the quote character does
    not occur inside). Explanations are left for the core validator to detect."""
    out = text.strip()
    if len(out) >= 2:
        close = _QUOTES.get(out[0])
        inner = out[1:-1]
        if close is not None and out[-1] == close and out[0] not in inner and close not in inner:
            out = inner.strip()
    return out


def is_oom(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return any(m in msg for m in _OOM_MARKERS)


def sampling(params: Mapping[str, Any]) -> dict[str, Any]:
    return {k: params.get(k, v) for k, v in CARD_SAMPLING.items()}

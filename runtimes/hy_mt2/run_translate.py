"""Hy-MT2 translation runtime (Transformers). One prompt per unit, model-card templates.

Request: {"model_path", "model_id", "model_revision", "source_locale", "target_locale",
          "units": [{"id","text"}], "glossary": [{"source","preferred"}],
          "params": {"quantization": "none"|"nf4", "batch_size", "max_new_tokens", "seed",
                     "temperature", "top_p", "top_k", "repetition_penalty"}}
Response: {"schema_version": 1, "engine_id", "model_revision", "prompt_template", "load_s",
           "infer_s", "units": [{"id","translated_text"}]}
"""

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))

import rt_common  # noqa: E402

req_path, out_path = rt_common.parse_args()
rt_common.protect_stdout()

import torch  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402

# Templates copied from the Hy-MT2 model card ("Default Translation" and "Terminology").
# Chinese prompts for Chinese source, English prompts otherwise; language names in the
# prompt's own language, as the card requires.
ZH_DEFAULT = (
    "将以下文本翻译为{target_lang}，注意只需要输出翻译后的结果，不要额外解释：\n\n{source_text}"
)
ZH_TERMS_HEAD = "参考下面的翻译：\n{pairs}\n"
ZH_PAIR = "{src} 翻译成 {tgt}"
EN_DEFAULT = (
    "Translate the following text into {target_lang}. Note that you should only output the "
    "translated result without any additional explanation:\n\n{source_text}"
)
EN_TERMS_HEAD = "Reference the following translations:\n{pairs}\n\n"
EN_PAIR = "{src} translates to {tgt}"
TARGET_NAMES = {
    "pt-BR": {"zh": "巴西葡萄牙语", "en": "Brazilian Portuguese"},
    "en": {"zh": "英语", "en": "English"},
    "zh-CN": {"zh": "简体中文", "en": "Simplified Chinese"},
}
# Recommended sampling for 1.8B/7B, from the model card (no default system prompt).
CARD_SAMPLING = {"temperature": 0.7, "top_p": 0.6, "top_k": 20, "repetition_penalty": 1.05}


def build_prompt(
    text: str, src_locale: str, tgt_locale: str, glossary: list[dict[str, str]]
) -> str:
    lang = "zh" if src_locale.lower().startswith("zh") else "en"
    target = TARGET_NAMES[tgt_locale][lang]
    terms = [g for g in glossary if g["source"].lower() in text.lower()]
    if lang == "zh":
        head = ""
        if terms:
            pairs = "\n".join(ZH_PAIR.format(src=g["source"], tgt=g["preferred"]) for g in terms)
            head = ZH_TERMS_HEAD.format(pairs=pairs)
        return head + ZH_DEFAULT.format(target_lang=target, source_text=text)
    head = ""
    if terms:
        pairs = "\n".join(EN_PAIR.format(src=g["source"], tgt=g["preferred"]) for g in terms)
        head = EN_TERMS_HEAD.format(pairs=pairs)
    return head + EN_DEFAULT.format(target_lang=target, source_text=text)


req = rt_common.read_request(req_path)
params: dict[str, Any] = dict(req.get("params") or {})
quant = params.get("quantization", "none")
batch_size = int(params.get("batch_size", 8))
max_new_tokens = int(params.get("max_new_tokens", 512))
seed = int(params.get("seed", 1234))
sampling = {k: params.get(k, v) for k, v in CARD_SAMPLING.items()}

with rt_common.Stopwatch() as load_sw:
    tok = AutoTokenizer.from_pretrained(req["model_path"], trust_remote_code=True)
    tok.padding_side = "left"
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    kwargs: dict[str, Any] = {"device_map": "cuda:0", "trust_remote_code": True}
    if quant == "nf4":
        from transformers import BitsAndBytesConfig

        kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16
        )
    else:
        kwargs["dtype"] = torch.bfloat16
    model = AutoModelForCausalLM.from_pretrained(req["model_path"], **kwargs)
    model.eval()

units: list[dict[str, str]] = req["units"]
glossary: list[dict[str, str]] = req.get("glossary") or []
out_units: list[dict[str, str]] = []
torch.manual_seed(seed)
with rt_common.Stopwatch() as infer_sw:
    for i in range(0, len(units), batch_size):
        batch = units[i : i + batch_size]
        prompts = [
            tok.apply_chat_template(
                [
                    {
                        "role": "user",
                        "content": build_prompt(
                            u["text"], req["source_locale"], req["target_locale"], glossary
                        ),
                    }
                ],  # noqa: E501
                add_generation_prompt=True,
                tokenize=False,
            )
            for u in batch
        ]
        enc = tok(prompts, return_tensors="pt", padding=True, add_special_tokens=False).to("cuda:0")
        with torch.no_grad():
            gen = model.generate(
                **enc, max_new_tokens=max_new_tokens, do_sample=True, pad_token_id=tok.pad_token_id,
                **sampling,
            )  # fmt: skip
        for u, row in zip(batch, gen, strict=True):
            text = tok.decode(row[enc["input_ids"].shape[1] :], skip_special_tokens=True).strip()
            out_units.append({"id": u["id"], "translated_text": text})
        print(f"[hy_mt2] {min(i + batch_size, len(units))}/{len(units)}", file=sys.stderr)

rt_common.write_result(
    out_path,
    {
        "schema_version": 1,
        "engine_id": f"hy_mt2:{req.get('model_id', Path(req['model_path']).name)}",
        "model_revision": req.get("model_revision", "unknown"),
        "prompt_template": "hy_mt2_card:"
        + ("zh" if req["source_locale"].startswith("zh") else "en")
        + "_default+terminology",
        "params": {"quantization": quant, "batch_size": batch_size, "seed": seed, **sampling},
        "load_s": load_sw.elapsed_s,
        "infer_s": infer_sw.elapsed_s,
        "units": out_units,
    },
)

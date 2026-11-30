# M0 — Registros de benchmark

Gerado por `scripts/m0/report.py` a partir de `m0_runs.jsonl` (60 registros). Não editar à mão.

## asr

| engine_id | sample_id | rtf | cold_start_s | peak_vram_mb | peak_ram_mb | métricas |
|---|---|---|---|---|---|---|
| faster_whisper:large-v3-turbo | body_type | NA (runtime falhou) | NA (runtime falhou) | 3716 | 1978 |  |
| faster_whisper:large-v3-turbo | clipchamp | NA (runtime falhou) | NA (runtime falhou) | 3700 | 1680 |  |
| faster_whisper:large-v3-turbo | body_type | NA (runtime falhou) | NA (runtime falhou) | 3608 | 1858 |  |
| faster_whisper:large-v3-turbo | body_type | 0.150 | 5.427 | 3817 | 1719 | infer_s=11.4145; n_flagged_segments=0; n_flags_by_type={}; n_segments=57 |
| faster_whisper:large-v3-turbo | clipchamp | 0.130 | 5.127 | 3817 | 1679 | infer_s=9.38127; n_flagged_segments=0; n_flags_by_type={}; n_segments=67 |
| faster_whisper:large-v3 | zh_long | 0.229 | 10.288 | 6394 | 10156 | infer_s=2657.04; n_flagged_segments=7; n_flags_by_type={"COMPRESSION": 1, "REPEAT": 7}; n_segments=4601 |
| faster_whisper:large-v3 | zh_long | 0.026 | 10.188 | 6800 | 3042 | infer_s=290.762; n_flagged_segments=3; n_flags_by_type={"REPEAT": 3}; n_segments=345 |
| faster_whisper:large-v3 | zh_long | 0.117 | 8.652 | 3805 | 10221 | infer_s=1353.33; n_flagged_segments=3; n_flags_by_type={"REPEAT": 3}; n_segments=4615 |
| faster_whisper:large-v3 | en_10min | 0.088 | 9.541 | 3478 | 3097 | infer_s=41.9274; n_flagged_segments=0; n_flags_by_type={}; n_segments=72 |
| faster_whisper:large-v3-turbo | en_10min | 0.033 | 3.898 | 2658 | 1735 | infer_s=15.2592; n_flagged_segments=0; n_flags_by_type={}; n_segments=70 |
| qwen3_asr:qwen3-asr-1.7b | en_10min | 0.097 | 4.852 | 5125 | 4693 | infer_s=32.1207; n_flagged_segments=0; n_flags_by_type={}; n_segments=24 |
| faster_whisper:large-v3 | zh_10min | 0.104 | 6.095 | 2377 | 3103 | infer_s=54.1407; n_flagged_segments=0; n_flags_by_type={}; n_segments=252 |
| faster_whisper:large-v3-turbo | zh_10min | 0.042 | 4.042 | 1353 | 1751 | infer_s=20.4693; n_flagged_segments=0; n_flags_by_type={}; n_segments=239 |
| qwen3_asr:qwen3-asr-1.7b | zh_10min | 0.084 | 4.849 | 5125 | 4584 | infer_s=34.489; n_flagged_segments=1; n_flags_by_type={"REPEAT": 1}; n_segments=20 |
| qwen3_asr:qwen3-asr-1.7b | en_10min | 0.096 | 5.324 | 5125 | 5097 | infer_s=48.0937; n_flagged_segments=0; n_flags_by_type={}; n_segments=24 |
| faster_whisper:large-v3 | en_10min | 0.077 | 8.009 | 2377 | 3136 | infer_s=44.722; n_flagged_segments=0; n_flags_by_type={}; n_segments=86 |
| faster_whisper:large-v3-turbo | en_10min | 0.026 | 3.087 | 1353 | 1626 | infer_s=14.4024; n_flagged_segments=0; n_flags_by_type={}; n_segments=80 |
| qwen3_asr:qwen3-asr-1.7b | en_10min | 0.079 | 4.516 | 5125 | 4977 | infer_s=37.0064; n_flagged_segments=0; n_flags_by_type={}; n_segments=24 |
| faster_whisper:large-v3 | zh_10min | 0.119 | 6.697 | 2377 | 3021 | infer_s=64.0026; n_flagged_segments=0; n_flags_by_type={}; n_segments=252 |
| faster_whisper:large-v3-turbo | zh_10min | 0.038 | 3.104 | 1353 | 1665 | infer_s=18.791; n_flagged_segments=0; n_flags_by_type={}; n_segments=239 |
| qwen3_asr:qwen3-asr-1.7b | zh_10min | 0.090 | 6.454 | 5125 | 5090 | infer_s=34.2639; n_flagged_segments=1; n_flags_by_type={"REPEAT": 1}; n_segments=20 |
| faster_whisper:large-v3 | en_10min | 0.067 | 7.048 | 2377 | 3109 | infer_s=38.9557; n_flagged_segments=0; n_flags_by_type={}; n_segments=86 |
| faster_whisper:large-v3-turbo | en_10min | 0.030 | 3.056 | 1367 | 1626 | infer_s=17.3108; n_flagged_segments=0; n_flags_by_type={}; n_segments=80 |
| qwen3_asr:qwen3-asr-1.7b | en_10min | 0.097 | 5.688 | 5486 | 4755 |  |
| qwen3_asr:qwen3-asr-1.7b | en_10min | 0.090 | 6.435 | 5914 | 4802 | infer_s=41.5746; n_flagged_segments=0; n_flags_by_type={}; n_segments=24 |
| faster_whisper:large-v3 | zh_10min | 0.130 | 7.554 | 3280 | 3075 | infer_s=69.7097; n_flagged_segments=0; n_flags_by_type={}; n_segments=252 |
| faster_whisper:large-v3-turbo | zh_10min | 0.042 | 3.018 | 1983 | 1674 | infer_s=21.5898; n_flagged_segments=0; n_flags_by_type={}; n_segments=239 |
| qwen3_asr:qwen3-asr-1.7b | zh_10min | 0.097 | 6.702 | 5412 | 4649 | infer_s=37.0237; n_flagged_segments=1; n_flags_by_type={"REPEAT": 1}; n_segments=20 |
| faster_whisper:large-v3 | en_10min | 0.032 | 6.632 | 5124 | 3249 | infer_s=11.613; n_flagged_segments=0; n_flags_by_type={}; n_segments=17 |
| faster_whisper:large-v3 | zh_10min | 0.036 | 6.988 | 5531 | 3038 | infer_s=13.8496; n_flagged_segments=1; n_flags_by_type={"REPEAT": 1}; n_segments=18 |
| faster_whisper:large-v3 | en_10min | 0.063 | 7.259 | 2371 | 3071 | infer_s=29.8576; n_flagged_segments=0; n_flags_by_type={}; n_segments=72 |
| faster_whisper:large-v3 | zh_10min | 0.075 | 5.595 | 2371 | 3147 | infer_s=38.4317; n_flagged_segments=2; n_flags_by_type={"REPEAT": 2}; n_segments=220 |
| faster_whisper:large-v3 | zh_10min | 0.090 | 5.789 | 2371 | 3130 | infer_s=47.0848; n_flagged_segments=2; n_flags_by_type={"REPEAT": 2}; n_segments=220 |
| faster_whisper:large-v3 | en_10min | 0.061 | 5.353 | 2765 | 3131 | infer_s=28.679; n_flagged_segments=0; n_flags_by_type={}; n_segments=72 |

## translate

| engine_id | sample_id | rtf | cold_start_s | peak_vram_mb | peak_ram_mb | métricas |
|---|---|---|---|---|---|---|
| hy_mt2:hy-mt2-1.8b | zh_10min | 0.147 | 25.437 | 4877 | 1718 | duplicate_ids=0; empty_translations=0; extra_ids=0; infer_s=37.3026; missing_ids=0; n_units=64; units_with_violations=0; violations_by_code={} |
| llm:qwen3.5-4b-q8 | zh_10min | 0.095 | 6.043 | 5534 | 4943 | duplicate_ids=0; empty_translations=0; extra_ids=0; infer_s=50.2665; missing_ids=0; n_units=64; units_with_violations=0; violations_by_code={} |
| llm:qwen3.5-9b-q4km | zh_10min | 0.102 | 4.825 | 6213 | 5611 | duplicate_ids=0; empty_translations=0; extra_ids=0; infer_s=55.8048; missing_ids=0; n_units=64; units_with_violations=0; violations_by_code={} |
| hy_mt2:hy-mt2-7b:nf4 | zh_10min | 0.143 | 36.303 | 7010 | 2824 | duplicate_ids=0; empty_translations=0; extra_ids=0; infer_s=43.6995; missing_ids=0; n_units=64; units_with_violations=0; violations_by_code={} |
| hy_mt2:hy-mt2-7b:nf4 | en_10min | 0.118 | 24.268 | 6847 | 2319 | duplicate_ids=0; empty_translations=0; extra_ids=0; infer_s=26.9155; missing_ids=0; n_units=17; units_with_violations=0; violations_by_code={} |
| hy_mt2:hy-mt2-7b:nf4 | zh_10min | 0.101 | 25.986 | 6907 | 1817 | duplicate_ids=0; empty_translations=0; extra_ids=0; infer_s=29.2616; missing_ids=0; n_units=18; units_with_violations=0; violations_by_code={} |
| hy_mt2:hy-mt2-7b:nf4 | en_10min | 0.098 | 26.203 | 6603 | 1817 | duplicate_ids=0; empty_translations=0; extra_ids=0; infer_s=26.3943; missing_ids=0; n_units=60; units_with_violations=0; violations_by_code={} |
| hy_mt2:hy-mt2-7b:nf4 | zh_10min | 0.093 | 24.406 | 6603 | 1818 | duplicate_ids=0; empty_translations=0; extra_ids=0; infer_s=25.9818; missing_ids=0; n_units=55; units_with_violations=0; violations_by_code={} |
| hy_mt2:hy-mt2-7b:nf4 | zh_10min | 0.111 | 29.565 | 6603 | 2808 | duplicate_ids=0; empty_translations=0; extra_ids=0; infer_s=30.7227; missing_ids=0; n_units=55; units_with_violations=0; violations_by_code={} |
| hy_mt2:hy-mt2-7b:nf4 | en_10min | 0.144 | 26.822 | 6995 | 2493 | duplicate_ids=0; empty_translations=0; extra_ids=0; infer_s=36.3343; missing_ids=0; n_units=60; units_with_violations=0; violations_by_code={} |

## adapt

| engine_id | sample_id | rtf | cold_start_s | peak_vram_mb | peak_ram_mb | métricas |
|---|---|---|---|---|---|---|
| llm:qwen3.5-9b-q4km | zh_10min | 0.123 | 4.762 | 5581 | 5856 | compression_p10=0.62966; compression_p50=0.75385; expansion_p50=0.953683; expansion_p90=1.22688; mean_attempts_adapted=1.34483; n_units=64; pct_adapted=0.453125; pct_failed=0.0625; pct_passthrough=0.484375 |
| llm:qwen3.5-9b-q4km | en_10min | 0.017 | 5.782 | 5870 | 5650 | compression_p10=0.889521; compression_p50=0.889521; expansion_p50=0.66813; expansion_p90=0.783546; mean_attempts_adapted=1; n_units=17; pct_adapted=0.0588235; pct_failed=0; pct_passthrough=0.941176 |
| llm:qwen3.5-9b-q4km | en_10min | 0.046 | 5.557 | 5581 | 6234 | compression_p10=0.790739; compression_p50=0.833461; expansion_p50=0.731196; expansion_p90=1.12646; mean_attempts_adapted=1.85714; n_units=60; pct_adapted=0.116667; pct_failed=0.0166667; pct_passthrough=0.866667 |
| llm:qwen3.5-9b-q4km | zh_10min | 0.034 | 5.125 | 5589 | 5859 | compression_p10=0.592585; compression_p50=0.7455; expansion_p50=0.819437; expansion_p90=1.15727; mean_attempts_adapted=1.4; n_units=55; pct_adapted=0.0909091; pct_failed=0.0181818; pct_passthrough=0.890909 |
| llm:qwen3.5-9b-q4km | en_10min | 0.048 | 6.302 | 5683 | 6233 | compression_p10=0.790739; compression_p50=0.833461; expansion_p50=0.731196; expansion_p90=1.12646; mean_attempts_adapted=1.85714; n_units=60; pct_adapted=0.116667; pct_failed=0.0166667; pct_passthrough=0.866667 |

## voice_ref

| engine_id | sample_id | rtf | cold_start_s | peak_vram_mb | peak_ram_mb | métricas |
|---|---|---|---|---|---|---|
| qwen3_tts:qwen3-tts-1.7b-customvoice | zh_10min | 8.664 | 5.356 | 4707 | 4020 |  |

## tts

| engine_id | sample_id | rtf | cold_start_s | peak_vram_mb | peak_ram_mb | métricas |
|---|---|---|---|---|---|---|
| omnivoice:omnivoice | zh_10min | 0.251 | 6.536 | 5401 | 2083 | estimate_err_mean=0.159527; n_clipped=0; n_items=64; rate_mean_sps=5.81235; rate_std_sps=0.716242; silence_ratio_mean=0.184506; supports_duration_control=True; target_err_mean=0.0807656; warnings= |
| qwen3_tts:qwen3-tts-1.7b-base | zh_10min | 3.202 | 7.449 | 5775 | 4205 | estimate_err_mean=0.130198; n_clipped=0; n_items=64; rate_mean_sps=7.66804; rate_std_sps=0.585993; silence_ratio_mean=0.370607; supports_duration_control=False; target_err_mean=0.174078; warnings=target_ms ignorado: Qwen3-TTS não tem controle de duração |
| qwen3_tts:qwen3-tts-1.7b-base | en_10min | 2.685 | 7.189 | 5983 | 4435 | estimate_err_mean=0.0769882; n_clipped=0; n_items=17; rate_mean_sps=7.98499; rate_std_sps=0.361601; silence_ratio_mean=0.32033; supports_duration_control=False; target_err_mean=0.302062; warnings=target_ms ignorado: Qwen3-TTS não tem controle de duração |
| qwen3_tts:qwen3-tts-1.7b-base | en_10min | 2.645 | 6.723 | 5165 | 4255 | estimate_err_mean=0.113839; n_clipped=0; n_items=60; rate_mean_sps=7.7974; rate_std_sps=0.602038; silence_ratio_mean=0.361463; supports_duration_control=False; target_err_mean=0.221232; warnings=target_ms ignorado: Qwen3-TTS não tem controle de duração |
| qwen3_tts:qwen3-tts-1.7b-base | zh_10min | 3.062 | 7.324 | 5591 | 4474 | estimate_err_mean=0.172461; n_clipped=0; n_items=55; rate_mean_sps=7.60415; rate_std_sps=0.805885; silence_ratio_mean=0.398192; supports_duration_control=False; target_err_mean=0.225593; warnings=target_ms ignorado: Qwen3-TTS não tem controle de duração |
| qwen3_tts:qwen3-tts-1.7b-base | en_10min | 3.087 | 8.291 | 5267 | 4276 | estimate_err_mean=0.113839; n_clipped=0; n_items=60; rate_mean_sps=7.7974; rate_std_sps=0.602038; silence_ratio_mean=0.361463; supports_duration_control=False; target_err_mean=0.221232; warnings=target_ms ignorado: Qwen3-TTS não tem controle de duração |

## e2e

| engine_id | sample_id | rtf | cold_start_s | peak_vram_mb | peak_ram_mb | métricas |
|---|---|---|---|---|---|---|
| faster_whisper:large-v3|hy_mt2:hy-mt2-7b:nf4|llm:qwen3.5-9b-q4km|qwen3_tts | en_10min | 2.832 | NA (agregado: ver estágios) | NA (agregado: ver estágios) | NA (agregado: ver estágios) | dub_duration_ok=True; n_clips=17; n_overlaps=0; n_truncated=0; n_units=17; offline=False; original_unchanged=True; overlap_ms_total=0; rtf_adapt=0.0173643; rtf_asr=0.0334183; rtf_timeline_mux=0.00343878; rtf_translate=0.118295; rtf_tts=2.65922; video_packets_identical=True |
| faster_whisper:large-v3|hy_mt2:hy-mt2-7b:nf4|llm:qwen3.5-9b-q4km|qwen3_tts | en_10min | 2.835 | NA (agregado: ver estágios) | NA (agregado: ver estágios) | NA (agregado: ver estágios) | dub_duration_ok=True; n_clips=60; n_overlaps=8; n_truncated=0; n_units=60; offline=False; original_unchanged=True; overlap_ms_total=5620; rtf_adapt=0.0478713; rtf_asr=0.0654329; rtf_timeline_mux=0.00802785; rtf_translate=0.0980473; rtf_tts=2.61546; video_packets_identical=True |
| faster_whisper:large-v3|hy_mt2:hy-mt2-7b:nf4|llm:qwen3.5-9b-q4km|qwen3_tts | zh_10min | 3.298 | NA (agregado: ver estágios) | NA (agregado: ver estágios) | NA (agregado: ver estágios) | dub_duration_ok=False; n_clips=55; n_overlaps=11; n_truncated=1; n_units=55; offline=False; original_unchanged=True; overlap_ms_total=8630; rtf_adapt=0.0358409; rtf_asr=0.0939658; rtf_timeline_mux=0.00846325; rtf_translate=0.111533; rtf_tts=3.04778; video_packets_identical=True |
| faster_whisper:large-v3|hy_mt2:hy-mt2-7b:nf4|llm:qwen3.5-9b-q4km|qwen3_tts | en_10min | 3.314 | NA (agregado: ver estágios) | NA (agregado: ver estágios) | NA (agregado: ver estágios) | dub_duration_ok=True; n_clips=60; n_overlaps=8; n_truncated=0; n_units=60; offline=True; original_unchanged=True; overlap_ms_total=5620; rtf_adapt=0.0483348; rtf_asr=0.0619598; rtf_timeline_mux=0.00708317; rtf_translate=0.144337; rtf_tts=3.05142; video_packets_identical=True |


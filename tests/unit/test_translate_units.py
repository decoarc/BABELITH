from babelith.text.sentences import SentenceInput, segment_sentences
from babelith.translate.units import SentencesDoc, batches, context_for, sentences_doc


def _doc(n: int = 7) -> SentencesDoc:
    segs = [SentenceInput(f"seg_{i:05d}", i * 3000, i * 3000 + 2500, f"Sentence number {i}.")
            for i in range(n)]  # fmt: skip
    units = segment_sentences(segs, "en")
    return sentences_doc(units, job_id="job_x", locale="en", transcript_sha256="a" * 64,
                         params={"pause_ms": 700})  # fmt: skip


def test_batches_cover_all_units_in_order() -> None:
    doc = _doc()
    bs = batches(doc, 3)
    assert [o for o, _ in bs] == [0, 1, 2]
    assert [len(ids) for _, ids in bs] == [3, 3, 1]
    assert [i for _, ids in bs for i in ids] == [u.id for u in doc.units]
    assert batches(_doc(0), 3) == []


def test_context_window_crosses_batches() -> None:
    doc = _doc()
    before, after = context_for(doc, "sen_00003")
    assert before == ["Sentence number 1.", "Sentence number 2."]
    assert after == ["Sentence number 4."]
    assert context_for(doc, "sen_00000") == ([], ["Sentence number 1."])
    assert context_for(doc, "sen_00006", before=1, after=2) == (["Sentence number 5."], [])


def test_doc_roundtrip() -> None:
    doc = _doc()
    again = SentencesDoc.model_validate_json(doc.model_dump_json())
    assert again == doc and again.units[0].segment_bounds == [(0, 2500)]
    assert again.schema_version == 1 and again.units[0].segment_ids == ["seg_00000"]

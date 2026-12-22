import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from story_package_converter import convert_package  # noqa: E402


def _pkg():
    return {
        "story_id": "s1",
        "content_type": "original_fiction",
        "originality_declaration": {"real_entity_check": "確認済み"},
        "youtube_metadata": {"title_options": [{"title_ja": "題名A"}], "description_ja": "説明"},
        "thumbnail_concept": {"background_prompt_en": "bg", "overlay_text_lines": ["a"]},
        "chapters": [
            {
                "chapter_number": 1,
                "chapter_title_ja": "始まり",
                "narration_ja": "一。\n\n二。\n\n三。\n\n四。",
                "illustration_prompts": [
                    {"scene_id": "ch1_sc1", "characters_present": ["c"], "prompt_en": "p1"},
                    {"scene_id": "ch1_sc2", "characters_present": [], "prompt_en": "p2"},
                ],
            }
        ],
    }


def test_conversion_preserves_text_and_maps_fields():
    out, warns = convert_package(_pkg())
    assert [s["scene_id"] for s in out["scenes"]] == ["ch1_sc1", "ch1_sc2"]
    joined = "".join(s["narration_ja"].replace("\n", "") for s in out["scenes"])
    assert joined == "一。二。三。四。"
    assert out["title_options"] == ["題名A"]
    assert out["chapters"][0]["title_ja"] == "始まり"
    assert not warns


def test_real_entity_check_untouched_unless_attested():
    out, _ = convert_package(_pkg())
    assert out["originality_declaration"]["real_entity_check"] == "確認済み"
    out2, _ = convert_package(_pkg(), attest_fictional=True)
    assert out2["originality_declaration"]["real_entity_check"] == "verified_fictional"
    assert out2["_converter"]["attest_fictional"] is True

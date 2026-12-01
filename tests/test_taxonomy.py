import pytest

from fill_derived import fill
from taxonomy import (GROUP_SUBTHEME, PAPER_TYPES, PRIMARY_CATEGORIES, SUBTHEMES, TAG_GROUPS,
                      derive_subthemes, derive_type)


def test_fifteen_subthemes_in_survey_order_across_the_six_themes():
    assert [s["section"] for s in SUBTHEMES] == [
        "2.1", "2.2", "2.3", "3.1", "3.2", "4.1", "4.2", "5.1", "5.2", "5.3", "6.1", "6.2", "7.1", "7.2", "7.3"]
    assert [s["theme"] for s in SUBTHEMES if s["section"].endswith(".1")] == PRIMARY_CATEGORIES
    assert all("high-leverage" in s["flags"] for s in SUBTHEMES)


def test_every_tag_group_is_accounted_for():
    cross_cutting = {"Cross-Modal Intelligence and Multimodal Integration", "General Classifications"}
    assert {label for label, _ in TAG_GROUPS} - cross_cutting == set(GROUP_SUBTHEME)


def test_a_group_label_names_its_subtheme_wherever_it_appears():
    assert derive_subthemes(["Quality Control and Validation", "3D Reconstruction"],
                            "Reality Capture and Digital Twins") == [
        "Geometric 3D Reconstruction", "Quality Control and Validation"]


def test_a_fine_tag_only_counts_inside_the_papers_own_theme():
    # 'BIM' sits under floor-plan reconstruction, but appears in every theme.
    assert derive_subthemes(["BIM", "point clouds"], "Reality Capture and Digital Twins") == [
        "Geometric 3D Reconstruction", "Floorplan Reconstruction and Parameterization"]
    assert derive_subthemes(["BIM", "clash detection"], "Computational BIM and Intelligent Operations") == [
        "Quality Control and Validation"]


def test_falls_back_to_any_group_rather_than_nothing():
    assert derive_subthemes(["BIM"], "Computational BIM and Intelligent Operations") == [
        "Floorplan Reconstruction and Parameterization"]
    assert derive_subthemes(["LLMs for AEC"], "Computational BIM and Intelligent Operations") == []


@pytest.mark.parametrize("tags, kind", [
    ([], "research"),
    (["Case Study"], "case-study"),
    (["Case Study", "Review Paper"], "review"),
    (["Dataset", "Tool/Library"], "dataset"),
    (["Tool/Library"], "tool"),
])
def test_derive_type(tags, kind):
    assert derive_type(tags) == kind and kind in PAPER_TYPES


def test_fill_never_overwrites_a_value_set_by_hand():
    entry = {"tags": ["Dataset", "3D Reconstruction"], "primary_category": "Reality Capture and Digital Twins",
             "type": "tool", "subthemes": ["Quality Control and Validation"]}
    assert fill(entry) == []
    assert entry["type"] == "tool" and entry["subthemes"] == ["Quality Control and Validation"]

    bare = {"tags": ["Dataset", "3D Reconstruction"], "primary_category": "Reality Capture and Digital Twins"}
    assert fill(bare) == ["subthemes", "type"]
    assert bare == {**bare, "type": "dataset", "subthemes": ["Geometric 3D Reconstruction"]}

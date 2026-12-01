import pytest
import yaml

from conftest import make_paper
from database import (DatabaseError, canonical, derive_id, dump_entry, load_papers,
                      now_stamp, read_database, save_papers, slug, write_paper)


# ---- ids -----------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("Lützow", "lutzow"),
    ("Çelen", "celen"),
    ("Bjørnskov", "bjornskov"),
    ("Jarząbek-Rychard", "jarzabekrychard"),
    ("Structure-from-Motion", "structurefrommotion"),
    ("3D", "3d"),
])
def test_slug_is_lowercase_ascii(text, expected):
    assert slug(text) == expected


def test_derive_id_is_surname_year_first_word():
    assert derive_id(make_paper()) == "kerbl20233d"


@pytest.mark.parametrize("authors, expected_surname", [
    ("Thomas Müller, Alex Evans", "muller"),            # folded to ASCII
    ("Billie F. Spencer Jr., Sung-Han Sim", "spencer"),  # a suffix is not a surname
    ("Catherine A. Todd and Katy Naylor", "todd"),       # 'and' separates authors too
    ("UN-Habitat", "unhabitat"),
])
def test_derive_id_finds_the_first_authors_surname(authors, expected_surname):
    assert derive_id({"authors": authors, "year": "2020", "title": "A study"}) == f"{expected_surname}2020a"


def test_derive_id_skips_a_title_word_with_no_letters():
    assert derive_id({"authors": "Ann Lee", "year": "2021", "title": "— Towards BIM"}) == "lee2021towards"


def test_derive_id_avoids_ids_already_taken():
    entry = make_paper()
    assert derive_id(entry, {"kerbl20233d"}) == "kerbl20233d2"
    assert derive_id(entry, {"kerbl20233d", "kerbl20233d2"}) == "kerbl20233d3"


@pytest.mark.parametrize("missing", ["authors", "year", "title"])
def test_derive_id_waits_until_it_has_enough(missing):
    entry = make_paper()
    entry[missing] = ""
    assert derive_id(entry) is None


# ---- files ---------------------------------------------------------------

def test_round_trip(tmp_path, paper):
    paper.update(doi="10.1145/3592433", aliases=["0a1b2c3d"], code="https://github.com/x/y")
    write_paper(paper, tmp_path)
    assert (tmp_path / "kerbl20233d.yaml").exists()

    [loaded] = load_papers(tmp_path, fill_defaults=False)
    assert loaded == paper


def test_empty_optionals_are_left_out_of_the_file_and_restored_on_load(tmp_path, paper):
    paper.update(project_page="", video=None, aliases=[])
    write_paper(paper, tmp_path)

    on_disk = yaml.safe_load((tmp_path / "kerbl20233d.yaml").read_text(encoding="utf-8"))
    assert "project_page" not in on_disk and "video" not in on_disk and "aliases" not in on_disk

    [loaded] = load_papers(tmp_path)
    assert loaded["project_page"] == "" and loaded["publication_date"] == ""


def test_keys_are_written_in_a_fixed_order_with_bibtex_last(paper):
    shuffled = dict(reversed(list(paper.items())))
    keys = list(canonical(shuffled))
    assert keys[0] == "id" and keys[-1] == "bibtex"
    assert keys == list(canonical(paper))


def test_bibtex_is_a_readable_block(paper):
    text = dump_entry(paper)
    assert "bibtex: |-\n  @misc{kerbl20233d," in text
    assert "\\n" not in text


def test_unknown_keys_survive_a_write(tmp_path, paper):
    paper["venue"] = "SIGGRAPH"   # not a field the database knows (yet)
    write_paper(paper, tmp_path)
    [loaded] = load_papers(tmp_path, fill_defaults=False)
    assert loaded["venue"] == "SIGGRAPH"


def test_a_file_with_the_same_content_is_not_rewritten(tmp_path, paper):
    # Hand-written: different key order, quoting and layout, same data.
    path = tmp_path / "kerbl20233d.yaml"
    handwritten = yaml.safe_dump(dict(reversed(list(paper.items()))), default_style='"')
    path.write_text(handwritten, encoding="utf-8")

    assert write_paper(paper, tmp_path) is False
    assert path.read_text(encoding="utf-8") == handwritten

    paper["title"] = "A different title"
    assert write_paper(paper, tmp_path) is True


def test_save_papers_touches_only_what_changed_and_removes_what_is_gone(tmp_path):
    a, b, c = (make_paper(id=i) for i in ("a2020x", "b2021y", "c2022z"))
    save_papers([a, b, c], tmp_path)

    b["title"] = "Edited"
    result = save_papers([a, b], tmp_path)

    assert result == {"written": ["b2021y"], "removed": ["c2022z"]}
    assert sorted(p.stem for p in tmp_path.glob("*.yaml")) == ["a2020x", "b2021y"]


def test_the_file_name_must_be_the_id(tmp_path, paper):
    (tmp_path / "somethingelse.yaml").write_text(dump_entry(paper), encoding="utf-8")
    papers, problems = read_database(tmp_path)
    assert papers == [] and "file name must be the id" in problems[0]
    with pytest.raises(DatabaseError):
        load_papers(tmp_path)


def test_a_list_is_not_a_paper_file(tmp_path, paper):
    (tmp_path / "kerbl20233d.yaml").write_text(yaml.safe_dump([paper]), encoding="utf-8")
    _, problems = read_database(tmp_path)
    assert "one paper as a mapping" in problems[0]


@pytest.mark.parametrize("bad_id", ["Kerbl2023", "müller2022instant", "new paper", "../etc", ""])
def test_write_refuses_an_id_that_is_not_plain_ascii(tmp_path, bad_id):
    with pytest.raises(DatabaseError):
        write_paper(make_paper(id=bad_id), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_new_entries_are_stamped_in_utc_without_an_offset():
    from datetime import datetime, timezone
    stamp = datetime.fromisoformat(now_stamp())
    assert stamp.tzinfo is None and stamp.microsecond == 0
    assert abs((datetime.now(timezone.utc).replace(tzinfo=None) - stamp).total_seconds()) < 5

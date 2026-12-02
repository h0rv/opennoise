import json
import shutil
from pathlib import Path

import pytest

from opennoise.contract import validate_release
from opennoise.lineage import Genre, Name, Relation, build, ingest, musicbrainz, wikidata


def test_match_prefers_canonical_names_and_omits_ambiguity():
    genres: list[Genre] = [
        {"id": "a", "name": "Shoegaze", "aliases": ["shoegazing"], "member_count": 3},
        {"id": "b", "name": "Dream pop", "aliases": [], "member_count": 1},
        {"id": "c", "name": "Noise pop", "aliases": ["noise"], "member_count": 2},
        {"id": "d", "name": "Noise rock", "aliases": ["noise"], "member_count": 4},
        {"id": "e", "name": "Alternative rock", "aliases": [], "member_count": 4},
        {"id": "f", "name": "a pop", "aliases": [], "member_count": 4},
    ]
    names = [
        Name("1", "Shoegazing", True),
        Name("2", "Dream-pop", True),
        Name("3", "Noise", True),
        Name("4", "Noise rock", True),
        Name("5", "Alternative rock", True),
        Name("6", "Shoegazing", False),
        Name("7", "A-pop", True),
    ]
    assert build(
        genres,
        [
            (
                names,
                [
                    Relation("1", "2", "influences"),
                    Relation("1", "2", "parents"),
                    Relation("1", "3", "parents"),
                    Relation("1", "1", "parents"),
                    Relation("4", "2", "influences"),
                    Relation("1", "5", "influences"),
                    Relation("5", "1", "influences"),
                    Relation("1", "7", "parents"),
                ],
            )
        ],
    ) == {
        "a": {"parents": ["b"]},
        "b": {"offshoots": ["d", "a"]},
        "d": {"influences": ["b"]},
    }


def test_musicbrainz_relation_directions(tmp_path):
    tables = {
        "genre": "1\tmbid-1\tParent\n2\tmbid-2\tChild\n3\tmbid-3\tInfluence\n",
        "genre_alias": "1\t2\tChild alias\n",
        "link_type": (
            "10\t\\N\t0\t9d61bc67-fa39-4719-8025-ea056a5bd7e6\n"
            "11\t\\N\t0\t59117855-52db-4371-8dd3-87a16f285499\n"
        ),
        "link": "12\t11\n13\t10\n",
        "l_genre_genre": "20\t13\t1\t2\n21\t12\t2\t3\n",
    }
    for name, rows in tables.items():
        (tmp_path / name).write_text(rows)
    names, edges = musicbrainz(tmp_path)
    assert Name("2", "Child alias", False) in names
    assert edges == [Relation("2", "1", "parents"), Relation("2", "3", "influences")]


def test_wikidata_omits_relations_to_and_from_performances(tmp_path):
    data = {
        "wikidata-names": [
            {"genre": "wd/Q1", "label": "singing"},
            {"genre": "wd/Q2", "label": "rock"},
            {"genre": "wd/Q3", "label": "shoegaze"},
        ],
        "wikidata-edges": [
            {"genre": "wd/Q1", "kind": "wdt/P279", "origin": "wd/Q2"},
            {"genre": "wd/Q3", "kind": "wdt/P737", "origin": "wd/Q1"},
            {"genre": "wd/Q3", "kind": "wdt/P279", "origin": "wd/Q2"},
        ],
        "wikidata-performances": [{"item": "wd/Q1"}],
    }
    for name, rows in data.items():
        bindings = [{key: {"value": value} for key, value in row.items()} for row in rows]
        (tmp_path / f"{name}.json").write_text(
            json.dumps(
                {"results": {"bindings": bindings}, "meta": {"result-size-total": len(rows)}}
            )
        )

    names, relations = wikidata(tmp_path)

    assert Name("Q1", "singing", True) in names
    assert relations == [Relation("Q3", "Q2", "parents")]


def test_lineage_ingestion_and_release_contract(tmp_path):
    root = tmp_path / "release"
    shutil.copytree(Path(__file__).parent / "fixtures" / "catalog", root)
    names = [Name("1", "shoegaze", True), Name("2", "rock", True)]
    sources = [(names, [Relation("1", "2", "parents")])]
    assert ingest(root, sources) == {
        "genres": 9,
        "lineage": 2,
        "parents": 1,
        "influences": 0,
        "offshoots": 1,
    }
    validate_release(root)
    path = root / "genres" / "shoegaze.json"
    detail = json.loads(path.read_bytes())
    assert detail["lineage"] == {"parents": ["rock"]}
    detail["lineage"]["parents"] = ["techno"]
    path.write_text(json.dumps(detail))
    with pytest.raises(ValueError, match="Inconsistent genre lineage directions"):
        validate_release(root)
    assert ingest(root, [])["lineage"] == 0
    assert "lineage" not in json.loads(path.read_bytes())
    validate_release(root)

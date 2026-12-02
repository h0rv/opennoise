import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Literal, NamedTuple, TypedDict
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from opennoise.names import key, write

ENDPOINT = "https://qlever.dev/api/wikidata"
PREFIXES = """
PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
"""
GENRES = """
{ ?genre wdt:P31/wdt:P279* wd:Q188451 } UNION { ?genre wdt:P279+ wd:Q188451 }
"""
type Origin = Literal["parents", "influences"]
type Direction = Literal["parents", "influences", "offshoots"]

WD_TYPES: dict[str, Origin] = {"P279": "parents", "P737": "influences", "P144": "influences"}
MB_TYPES: dict[str, Origin] = {
    "9d61bc67-fa39-4719-8025-ea056a5bd7e6": "parents",
    "59117855-52db-4371-8dd3-87a16f285499": "influences",
    "723732ec-762c-4cb3-a2d0-e7e797c51915": "influences",
}


class Genre(TypedDict):
    id: str
    name: str
    aliases: list[str]
    member_count: int | None


class Name(NamedTuple):
    id: str
    text: str
    preferred: bool


class Relation(NamedTuple):
    child: str
    origin: str
    kind: Origin


def query(cache: Path, name: str, sparql: str) -> list[dict[str, dict[str, str]]]:
    path = cache / f"{name}.json"
    if path.exists():
        payload = path.read_bytes()
    else:
        params = urlencode({"query": PREFIXES + sparql, "send": 100_000})
        request = Request(
            f"{ENDPOINT}?{params}",
            headers={
                "Accept": "application/sparql-results+json",
                "User-Agent": "OpenNoise/0.1 (https://github.com/h0rv/opennoise)",
            },
        )
        with urlopen(request, timeout=60) as response:
            payload = response.read()
    data = json.loads(payload)
    rows = data["results"]["bindings"]
    if len(rows) != data["meta"]["result-size-total"]:
        raise ValueError(f"Truncated QLever result: {name}")
    if not path.exists():
        temporary = path.with_suffix(".part")
        temporary.write_bytes(payload)
        temporary.replace(path)
    return rows


def wikidata(cache: Path) -> tuple[list[Name], list[Relation]]:
    names = query(
        cache,
        "wikidata-names",
        f"""SELECT DISTINCT ?genre ?label ?alias WHERE {{
  {{ SELECT DISTINCT ?genre WHERE {{ {GENRES} }} }}
  OPTIONAL {{ ?genre rdfs:label ?label FILTER(LANG(?label) = "en") }}
  OPTIONAL {{ ?genre skos:altLabel ?alias FILTER(LANG(?alias) = "en") }}
}}""",
    )
    edges = query(
        cache,
        "wikidata-edges",
        f"""SELECT DISTINCT ?genre ?kind ?origin WHERE {{
  {{ SELECT DISTINCT ?genre WHERE {{ {GENRES} }} }}
  {{ SELECT DISTINCT ?origin WHERE {{ {GENRES.replace("?genre", "?origin")} }} }}
  VALUES ?kind {{ wdt:P279 wdt:P737 wdt:P144 }}
  ?genre ?kind ?origin .
}}""",
    )
    performances = {
        row["item"]["value"]
        for row in query(
            cache,
            "wikidata-performances",
            "SELECT ?item WHERE { ?item wdt:P279 wd:Q6942562 }",
        )
    }
    return (
        list(
            {
                Name(
                    row["genre"]["value"].rsplit("/", 1)[-1],
                    row[kind]["value"],
                    kind == "label",
                )
                for row in names
                for kind in ("label", "alias")
                if kind in row
            }
        ),
        [
            Relation(
                row["genre"]["value"].rsplit("/", 1)[-1],
                row["origin"]["value"].rsplit("/", 1)[-1],
                WD_TYPES[row["kind"]["value"].rsplit("/", 1)[-1]],
            )
            for row in edges
            if row["genre"]["value"] not in performances
            and row["origin"]["value"] not in performances
        ],
    )


def table(root: Path, name: str):
    with (root / name).open() as stream:
        for line in stream:
            yield line.rstrip("\n").split("\t")


def musicbrainz(root: Path) -> tuple[list[Name], list[Relation]]:
    names = [Name(row[0], row[2], True) for row in table(root, "genre")]
    names.extend(Name(row[1], row[2], False) for row in table(root, "genre_alias"))
    kinds = {row[0]: MB_TYPES[row[3]] for row in table(root, "link_type") if row[3] in MB_TYPES}
    edges = [(row[1], row[2], row[3]) for row in table(root, "l_genre_genre")]
    wanted = {link for link, _, _ in edges}
    links = {
        row[0]: kinds[row[1]] for row in table(root, "link") if row[0] in wanted and row[1] in kinds
    }
    return names, [
        Relation(right, left, links[link])
        if links[link] == "parents"
        else Relation(left, right, links[link])
        for link, left, right in edges
        if link in links
    ]


def match(genres: list[Genre], names: list[Name]) -> dict[str, str]:
    def index(rows: list[Name]) -> dict[str, dict[str, bool]]:
        result: dict[str, dict[str, bool]] = defaultdict(dict)
        for id_, name, preferred in rows:
            folded = name.strip().casefold()
            normalized = folded if re.match(r"^[a-z][ -]", folded) else key(name)
            if normalized:
                result[normalized][id_] = preferred or result[normalized].get(id_, False)
        return result

    local = index(
        [
            Name(genre["id"], name, name == genre["name"])
            for genre in genres
            for name in [genre["name"], *genre["aliases"]]
        ]
    )
    scores: dict[tuple[str, str], int] = {}
    for name, external in index(names).items():
        for source, source_preferred in external.items():
            for target, target_preferred in local.get(name, {}).items():
                pair = (source, target)
                scores[pair] = max(scores.get(pair, -1), source_preferred + target_preferred)

    def best(options: dict[str, list[tuple[int, str]]]) -> dict[str, str]:
        return {
            id_: ordered[0][1]
            for id_, candidates in options.items()
            if (ordered := sorted(candidates, reverse=True))
            and (len(ordered) == 1 or ordered[0][0] > ordered[1][0])
        }

    source_options: dict[str, list[tuple[int, str]]] = defaultdict(list)
    target_options: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for (source, target), score in scores.items():
        source_options[source].append((score, target))
        target_options[target].append((score, source))
    targets = best(target_options)
    return {
        source: target
        for source, target in best(source_options).items()
        if targets.get(target) == source
    }


def build(
    genres: list[Genre], sources: list[tuple[list[Name], list[Relation]]]
) -> dict[str, dict[Direction, list[str]]]:
    edges: dict[tuple[str, str], Origin] = {}
    for names, relations in sources:
        ids = match(genres, names)
        for edge in relations:
            child, origin = ids.get(edge.child), ids.get(edge.origin)
            if child and origin and child != origin:
                pair = (child, origin)
                if pair not in edges or edge.kind == "parents":
                    edges[pair] = edge.kind
    neighbors: dict[str, dict[Direction, list[str]]] = defaultdict(lambda: defaultdict(list))
    for (child, origin), kind in edges.items():
        if (origin, child) not in edges:
            neighbors[child][kind].append(origin)
            neighbors[origin]["offshoots"].append(child)
    ranks = {g["id"]: (-(g["member_count"] or 0), g["id"]) for g in genres}
    return {
        id_: {direction: sorted(ids, key=ranks.__getitem__) for direction, ids in groups.items()}
        for id_, groups in neighbors.items()
    }


def ingest(root: Path, sources: list[tuple[list[Name], list[Relation]]]) -> dict[str, int]:
    manifest = json.loads((root / "manifest.json").read_bytes())
    genres: list[Genre] = json.loads((root / manifest["genres"]).read_bytes())
    lineage = build(genres, sources)
    for genre in genres:
        id_ = genre["id"]
        path = root / "genres" / f"{id_}.json"
        detail = json.loads(path.read_bytes())
        if id_ in lineage:
            detail["lineage"] = lineage[id_]
        elif "lineage" in detail:
            del detail["lineage"]
        else:
            continue
        write(path, detail)
    return {
        "genres": len(genres),
        "lineage": len(lineage),
        "parents": sum("parents" in groups for groups in lineage.values()),
        "influences": sum("influences" in groups for groups in lineage.values()),
        "offshoots": sum("offshoots" in groups for groups in lineage.values()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest curated lineage into a named catalog")
    parser.add_argument("release", type=Path)
    parser.add_argument("--cache", type=Path, default=Path("data/lineage"))
    parser.add_argument("--musicbrainz", type=Path)
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    sources = [wikidata(args.cache)]
    if args.musicbrainz:
        sources.append(musicbrainz(args.musicbrainz))
    print(json.dumps(ingest(args.release, sources)))


if __name__ == "__main__":
    main()

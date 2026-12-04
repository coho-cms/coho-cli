"""`@<slug>` for an entry id: looked up on the same ref through the live by-slug read."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from coho_management_sdk.testing import ACCOUNT, ENTRY, PROJECT, FakeBff, ok, problem
from werkzeug import Request, Response

from conftest import Run

PREVIEW = f"/api/v1/accounts/{ACCOUNT}/projects/{PROJECT}/preview"


def by_slug(bff: FakeBff, ref: str, slug: str, response: Response) -> list[Request]:
    """Answer the by-slug read for ``slug`` on ``ref``; return the requests it saw."""
    seen: list[Request] = []

    def handler(request: Request) -> Response:
        seen.append(request)
        return response

    bff.server.expect_request(
        f"{PREVIEW}/{ref}/entries-by-slug/{slug}", method="GET"
    ).respond_with_handler(handler)
    return seen


def graph(node: dict[str, Any]) -> Response:
    """The delivery envelope for one root at depth 0."""
    return ok({"roots": [node["id"]], "entries": {node["id"]: node}, "unresolved": {}})


HELLO: dict[str, Any] = {
    "id": ENTRY,
    "slug": "hello",
    "type": "blogPost",
    "locale": None,
    "fields": {},
}


def words(text: str) -> str:
    """The text with every run of whitespace as one space: Rich wraps errors at 80 columns."""
    return " ".join(text.split())


def slug_reads(bff: FakeBff) -> list[str]:
    return [r.path for r, _ in bff.server.log if "/entries-by-slug/" in r.path]


def test_entry_put_takes_a_slug_and_writes_the_entry_it_names(run: Run, bff: FakeBff) -> None:
    seen = by_slug(bff, "dev", "hello", graph(HELLO))
    run("use", "acme", PROJECT, "dev")
    out, _ = run("-o", "json", "entry", "put", "@hello", "--set", "rank=7")
    body = json.loads(out)
    assert body["id"] == ENTRY and body["fields"]["rank"] == 7
    assert len(seen) == 1
    # The id the slug named is the one written, with the ETag read from it.
    assert bff.last().method == "PUT" and bff.last().path.endswith(f"/entries/{ENTRY}")
    assert bff.last().headers["If-Match"] == '"v1"'


def test_a_plain_id_is_used_as_given_with_no_lookup(run: Run, bff: FakeBff) -> None:
    run("use", "acme", PROJECT, "dev")
    run("-o", "json", "entry", "put", ENTRY, "--set", "rank=7")
    assert slug_reads(bff) == []


def test_a_slug_nothing_has_is_not_found_exit_5(run: Run, bff: FakeBff) -> None:
    by_slug(
        bff, "dev", "nope", problem(404, "ENTRY_NOT_FOUND", "No entry with slug 'nope' on 'dev'")
    )
    run("use", "acme", PROJECT, "dev")
    _, err = run("entry", "put", "@nope", "--set", "rank=7", expect=5)
    assert "ENTRY_NOT_FOUND" in words(err) and "no entry with slug 'nope' on dev" in words(err)
    assert "coho entry list" in words(err)
    assert not any(r.method == "PUT" for r, _ in bff.server.log)


def test_a_miss_the_bff_reports_as_route_not_found_is_still_a_missing_slug(
    run: Run, bff: FakeBff
) -> None:
    # The BFF's status page turns any 404 it relays into ROUTE_NOT_FOUND, for now.
    by_slug(bff, "dev", "nope", problem(404, "ROUTE_NOT_FOUND", "No such endpoint"))
    run("use", "acme", PROJECT, "dev")
    _, err = run("entry", "put", "@nope", "--set", "rank=7", expect=5)
    assert "no entry with slug 'nope' on dev" in words(err)
    assert "On a tag, slugs do not resolve" in words(err)


def test_an_id_typed_with_an_at_sign_is_a_slug_and_the_miss_says_to_drop_it(
    run: Run, bff: FakeBff
) -> None:
    by_slug(bff, "dev", ENTRY, problem(404, "ENTRY_NOT_FOUND", "no such slug"))
    run("use", "acme", PROJECT, "dev")
    _, err = run("entry", "get", f"@{ENTRY}", expect=5)
    assert "drop the `@`" in words(err)


def test_a_type_or_asset_slug_is_refused_as_not_an_entry(run: Run, bff: FakeBff) -> None:
    # Slugs are unique across types, entries and assets: the read finds the type.
    node = {"id": "44444444-4444-4444-8444-444444444444", "slug": "faq", "type": None}
    by_slug(bff, "dev", "faq", graph(node | {"fields": {}}))
    run("use", "acme", PROJECT, "dev")
    _, err = run("entry", "get", "@faq", expect=2)
    assert "not an entry" in words(err)


def test_a_slug_on_a_tag_says_to_use_the_id(run: Run, bff: FakeBff) -> None:
    # Live reads serve branches; a tag is refused as a ref that does not exist.
    by_slug(bff, "v1.0.0", "hello", problem(404, "REF_NOT_FOUND", "No such ref 'v1.0.0'"))
    run("use", "acme", PROJECT, "dev")
    _, err = run("--ref", "v1.0.0", "entry", "history", "@hello", expect=2)
    assert "tag" in words(err) and "Use the entry id" in words(err)


def test_an_at_sign_before_something_that_is_not_a_slug_is_a_usage_error(
    run: Run, bff: FakeBff
) -> None:
    run("use", "acme", PROJECT, "dev")
    for raw in ("@", "@Hello", "@a--b", "@hello_world"):
        _, err = run("entry", "get", raw, expect=2)
        assert "is not an entry slug" in words(err) and "without the `@`" in words(err)
    assert slug_reads(bff) == []


def test_every_entry_command_and_preview_entry_take_a_slug(run: Run, bff: FakeBff) -> None:
    seen = by_slug(bff, "dev", "hello", graph(HELLO))
    bff.server.expect_request(f"{PREVIEW}/dev/entries/{ENTRY}", method="GET").respond_with_json(
        {"roots": [ENTRY], "entries": {ENTRY: HELLO}, "unresolved": {}}
    )
    run("use", "acme", PROJECT, "dev")
    out, _ = run("-o", "json", "entry", "get", "@hello")
    assert json.loads(out)["id"] == ENTRY
    out, _ = run("-o", "json", "entry", "history", "@hello")
    assert json.loads(out)["id"] == ENTRY
    out, _ = run("-o", "json", "entry", "references", "@hello")
    assert json.loads(out)["id"] == ENTRY
    out, _ = run("preview", "entry", "@hello")
    assert json.loads(out)["roots"] == [ENTRY]
    out, _ = run("-y", "-o", "json", "entry", "delete", "@hello")
    assert json.loads(out)["id"] == ENTRY
    assert len(seen) == 5


def test_delete_asks_about_the_slug_and_the_id_it_found(
    run: Run, bff: FakeBff, monkeypatch: pytest.MonkeyPatch
) -> None:
    by_slug(bff, "dev", "hello", graph(HELLO))
    run("use", "acme", PROJECT, "dev")
    monkeypatch.setattr("sys.stdin", io.StringIO("n\n"))
    out, _ = run("entry", "delete", "@hello", expect=1)
    assert f"Delete entry @hello ({ENTRY}) on dev?" in out


# --- @<slug> in a reference field's --set value ---------------------------------------

REFS = f"/api/v1/accounts/{ACCOUNT}/projects/{PROJECT}/refs/dev"
PRIYA = "01920000-0000-7000-8000-0000000000a1"
TRAFFIC = "01920000-0000-7000-8000-0000000000b1"
DRAINAGE = "01920000-0000-7000-8000-0000000000b2"


def blog_post_type(bff: FakeBff) -> None:
    """A blogPost whose author and tags are references, and whose bio is text."""
    bff.server.expect_oneshot_request(f"{REFS}/types/blogPost", method="GET").respond_with_json(
        {
            "slug": "blogPost",
            "version": "t1",
            "definition": {
                "_name": "Blog post",
                "fields": [
                    {"id": "title", "type": "text"},
                    {"id": "bio", "type": "text"},
                    {"id": "author", "type": "reference", "of": ["teamMember"]},
                    {"id": "tags", "type": "reference", "of": ["tag"], "many": True},
                ],
            },
        }
    )


def node(id_: str, slug: str, type_: str) -> dict[str, Any]:
    return {"id": id_, "slug": slug, "type": type_, "locale": None, "fields": {}}


def type_reads(bff: FakeBff) -> list[str]:
    return [r.path for r, _ in bff.server.log if "/types/" in r.path]


def test_a_reference_set_to_a_slug_is_written_as_the_id_it_names(run: Run, bff: FakeBff) -> None:
    blog_post_type(bff)
    by_slug(bff, "dev", "priya-shah", graph(node(PRIYA, "priya-shah", "teamMember")))
    traffic = by_slug(bff, "dev", "traffic", graph(node(TRAFFIC, "traffic", "tag")))
    by_slug(bff, "dev", "drainage", graph(node(DRAINAGE, "drainage", "tag")))
    run("use", "acme", PROJECT, "dev")
    run(
        "-o", "json", "entry", "put", ENTRY,
        "--set", "author=@priya-shah",
        "--set", 'tags=["@traffic","@drainage","@traffic"]',
        "--set", "bio=@not-a-reference",
    )  # fmt: skip
    written = bff.last().get_json()["fields"]
    assert written["author"] == PRIYA
    assert written["tags"] == [TRAFFIC, DRAINAGE, TRAFFIC]
    # Only reference fields are looked up: a text field keeps its @ as typed.
    assert written["bio"] == "@not-a-reference"
    assert len(traffic) == 1  # each slug once, however often it is named


def test_a_field_of_many_takes_a_comma_list_with_no_json(run: Run, bff: FakeBff) -> None:
    # Windows PowerShell 5.1 and cmd drop the double quotes inside a JSON list, so a list
    # of references can be written without any.
    blog_post_type(bff)
    by_slug(bff, "dev", "traffic", graph(node(TRAFFIC, "traffic", "tag")))
    by_slug(bff, "dev", "drainage", graph(node(DRAINAGE, "drainage", "tag")))
    run("use", "acme", PROJECT, "dev")
    run(
        "-o", "json", "entry", "put", ENTRY,
        "--set", "tags=@traffic, @drainage,",
        "--set", "title=Roads, rails and drains",
    )  # fmt: skip
    written = bff.last().get_json()["fields"]
    assert written["tags"] == [TRAFFIC, DRAINAGE]
    # Only a reference or asset field of many is split: text keeps its commas.
    assert written["title"] == "Roads, rails and drains"


def test_one_slug_in_a_field_of_many_is_a_list_of_one(run: Run, bff: FakeBff) -> None:
    blog_post_type(bff)
    by_slug(bff, "dev", "traffic", graph(node(TRAFFIC, "traffic", "tag")))
    by_slug(bff, "dev", "priya-shah", graph(node(PRIYA, "priya-shah", "teamMember")))
    run("use", "acme", PROJECT, "dev")
    run(
        "-o", "json", "entry", "put", ENTRY, "--set", "tags=@traffic", "--set", "author=@priya-shah"
    )
    written = bff.last().get_json()["fields"]
    assert written["tags"] == [TRAFFIC]
    # A field of one stays one.
    assert written["author"] == PRIYA


def test_a_comma_list_of_ids_needs_no_lookup(run: Run, bff: FakeBff) -> None:
    blog_post_type(bff)
    run("use", "acme", PROJECT, "dev")
    run("-o", "json", "entry", "put", ENTRY, "--set", f"tags={TRAFFIC},{DRAINAGE}")
    assert bff.last().get_json()["fields"]["tags"] == [TRAFFIC, DRAINAGE]
    assert slug_reads(bff) == []


def test_create_takes_a_slug_in_a_reference_field(run: Run, bff: FakeBff) -> None:
    blog_post_type(bff)
    by_slug(bff, "dev", "priya-shah", graph(node(PRIYA, "priya-shah", "teamMember")))
    run("use", "acme", PROJECT, "dev")
    run(
        "entry",
        "create",
        "-t",
        "blogPost",
        "-s",
        "hi",
        "--set",
        "title=Hi",
        "--set",
        "author=@priya-shah",
    )
    assert bff.last().method == "POST" and bff.last().get_json()["fields"]["author"] == PRIYA


def test_a_slug_in_a_field_the_type_inherits_is_written_as_the_id(run: Run, bff: FakeBff) -> None:
    # Read effective: the gallery declares only photos, and inherits author from blogPost.
    bff.server.expect_oneshot_request(
        f"{REFS}/types/photoGallery", method="GET", query_string="resolve=effective"
    ).respond_with_json(
        {
            "slug": "photoGallery",
            "version": "g1",
            "definition": {
                "_name": "Photo gallery",
                "extends": "blogPost",
                "fields": [
                    {
                        "id": "author",
                        "type": "reference",
                        "of": ["teamMember"],
                        "from": {"type": "blogPost"},
                    },
                    {
                        "id": "photos",
                        "type": "asset",
                        "many": True,
                        "from": {"type": "photoGallery"},
                    },
                ],
            },
        }
    )
    by_slug(bff, "dev", "priya-shah", graph(node(PRIYA, "priya-shah", "teamMember")))
    run("use", "acme", PROJECT, "dev")
    run(
        "entry",
        "create",
        "-t",
        "photoGallery",
        "-s",
        "g",
        "--set",
        "title=G",
        "--set",
        "author=@priya-shah",
    )
    assert bff.last().get_json()["fields"]["author"] == PRIYA


def test_sets_with_no_slug_read_no_type_and_look_nothing_up(run: Run, bff: FakeBff) -> None:
    run("use", "acme", PROJECT, "dev")
    run("-o", "json", "entry", "put", ENTRY, "--set", f"author={PRIYA}", "--set", "rank=7")
    assert type_reads(bff) == [] and slug_reads(bff) == []


def test_a_reference_slug_nothing_has_is_not_found_and_nothing_is_written(
    run: Run, bff: FakeBff
) -> None:
    blog_post_type(bff)
    by_slug(bff, "dev", "nobody", problem(404, "ENTRY_NOT_FOUND", "no such slug"))
    run("use", "acme", PROJECT, "dev")
    _, err = run("entry", "put", ENTRY, "--set", "author=@nobody", expect=5)
    assert "no entry with slug 'nobody' on dev" in words(err)
    assert not any(r.method == "PUT" for r, _ in bff.server.log)


def test_put_with_a_file_reads_the_entry_type_to_find_its_references(
    run: Run, bff: FakeBff, tmp_path: Any
) -> None:
    blog_post_type(bff)
    by_slug(bff, "dev", "priya-shah", graph(node(PRIYA, "priya-shah", "teamMember")))
    doc = tmp_path / "post.json"
    doc.write_text(json.dumps({"title": "Hello"}))
    run("use", "acme", PROJECT, "dev")
    run("entry", "put", ENTRY, "--file", str(doc), "--set", "author=@priya-shah", "--force")
    assert bff.last().method == "PUT" and bff.last().get_json()["fields"]["author"] == PRIYA


# --- @<slug> in an asset field's --set value ------------------------------------------

CULVERT = "01920000-0000-7000-8000-0000000000c1"
GUIDE = "01920000-0000-7000-8000-0000000000c2"


def post_with_assets_type(bff: FakeBff) -> None:
    """A blogPost with an image, downloads, an author reference and a text bio."""
    bff.server.expect_oneshot_request(f"{REFS}/types/blogPost", method="GET").respond_with_json(
        {
            "slug": "blogPost",
            "version": "t1",
            "definition": {
                "_name": "Blog post",
                "fields": [
                    {"id": "bio", "type": "text"},
                    {"id": "author", "type": "reference", "of": ["teamMember"]},
                    {"id": "image", "type": "asset", "accept": ["image/*"]},
                    {
                        "id": "downloads",
                        "type": "asset",
                        "many": True,
                        "accept": ["application/pdf"],
                    },
                ],
            },
        }
    )


def stored_asset(bff: FakeBff, id_: str, slug: str) -> None:
    bff.assets[id_] = {"id": id_, "slug": slug, "version": "a1", "file": {}}


def test_an_asset_field_set_to_a_slug_is_written_as_the_asset_id(run: Run, bff: FakeBff) -> None:
    post_with_assets_type(bff)
    stored_asset(bff, CULVERT, "culvert")
    stored_asset(bff, GUIDE, "roundabout-guide")
    by_slug(bff, "dev", "priya-shah", graph(node(PRIYA, "priya-shah", "teamMember")))
    run("use", "acme", PROJECT, "dev")
    run(
        "-o", "json", "entry", "put", ENTRY,
        "--set", "image=@culvert",
        "--set", 'downloads=["@roundabout-guide"]',
        "--set", "author=@priya-shah",
        "--set", "bio=@culvert",
    )  # fmt: skip
    written = bff.last().get_json()["fields"]
    assert written["image"] == CULVERT
    assert written["downloads"] == [GUIDE]
    assert written["author"] == PRIYA
    assert written["bio"] == "@culvert"
    # Assets are listed once for every asset slug, and never looked up as entries.
    assert [r.path for r, _ in bff.server.log if r.path.endswith("/assets")] == [f"{REFS}/assets"]
    assert slug_reads(bff) == [f"{PREVIEW}/dev/entries-by-slug/priya-shah"]


def test_an_asset_slug_nothing_has_is_not_found_and_nothing_is_written(
    run: Run, bff: FakeBff
) -> None:
    post_with_assets_type(bff)
    stored_asset(bff, CULVERT, "culvert")
    run("use", "acme", PROJECT, "dev")
    _, err = run("entry", "put", ENTRY, "--set", "image=@bridge", expect=5)
    assert "no asset with slug 'bridge' on dev" in words(err)
    assert not any(r.method == "PUT" for r, _ in bff.server.log)


# -- @<slug> inside a repeater's items (coho-data doc 40 §14.13) ------------------------


def serve_type(bff: FakeBff, slug: str, *fields: dict[str, Any]) -> None:
    """A type, or a component type, served once: a second read of it fails the test."""
    bff.server.expect_oneshot_request(
        f"{REFS}/types/{slug}", method="GET", query_string="resolve=effective"
    ).respond_with_json(
        {"slug": slug, "version": "v1", "definition": {"_name": slug, "fields": list(fields)}}
    )


def landing_type(bff: FakeBff, of: list[str]) -> None:
    serve_type(
        bff,
        "blogPost",
        {"id": "title", "type": "text"},
        {"id": "blocks", "type": "repeater", "of": of},
    )


HERO: tuple[dict[str, Any], ...] = (
    {"id": "heading", "type": "text"},
    {"id": "image", "type": "asset"},
    {"id": "gallery", "type": "asset", "many": True},
    {"id": "cta", "type": "reference", "of": ["teamMember"]},
)


def test_slugs_in_items_are_looked_up_at_any_depth(run: Run, bff: FakeBff, tmp_path: Path) -> None:
    landing_type(bff, ["hero", "teaser"])
    serve_type(bff, "hero", *HERO)
    serve_type(
        bff,
        "teaser",
        {"id": "related", "type": "reference", "of": ["teamMember"], "many": True},
        {"id": "blocks", "type": "repeater", "of": ["hero"]},
    )
    stored_asset(bff, CULVERT, "culvert")
    stored_asset(bff, GUIDE, "roundabout-guide")
    priya = by_slug(bff, "dev", "priya-shah", graph(node(PRIYA, "priya-shah", "teamMember")))
    run("use", "acme", PROJECT, "dev")
    blocks = tmp_path / "blocks.json"
    blocks.write_text(
        json.dumps(
            [
                {
                    "_type": "hero",
                    "heading": "@not-a-reference",
                    "image": "@culvert",
                    "gallery": ["@roundabout-guide", "@culvert"],
                    "cta": "@priya-shah",
                },
                {
                    "_type": "teaser",
                    "related": ["@priya-shah"],
                    # One component, so the item needs no _type.
                    "blocks": [{"image": "@culvert", "cta": {"en-US": "@priya-shah"}}],
                },
            ]
        ),
        encoding="utf-8",
    )
    run("-o", "json", "entry", "put", ENTRY, "--set-file", f"blocks={blocks}")
    hero, teaser = bff.last().get_json()["fields"]["blocks"]
    assert hero == {
        "_type": "hero",
        "heading": "@not-a-reference",
        "image": CULVERT,
        "gallery": [GUIDE, CULVERT],
        "cta": PRIYA,
    }
    assert teaser["related"] == [PRIYA]
    assert teaser["blocks"] == [{"image": CULVERT, "cta": {"en-US": PRIYA}}]
    # Each type is read once (served once above), and each slug looked up once.
    assert len(type_reads(bff)) == 3
    assert len(priya) == 1


def test_items_that_name_no_slug_need_no_component_type(run: Run, bff: FakeBff) -> None:
    landing_type(bff, ["hero"])
    stored_asset(bff, CULVERT, "culvert")
    run("use", "acme", PROJECT, "dev")
    blocks = json.dumps([{"_type": "hero", "image": CULVERT}])
    run("-o", "json", "entry", "put", ENTRY, "--set", f"blocks={blocks}", "--set", "title=@x")
    written = bff.last().get_json()["fields"]
    assert written["blocks"] == [{"_type": "hero", "image": CULVERT}]
    assert written["title"] == "@x"
    assert type_reads(bff) == [f"{REFS}/types/blogPost"]


def test_an_item_of_no_known_component_is_left_for_the_server_to_refuse(
    run: Run, bff: FakeBff
) -> None:
    landing_type(bff, ["hero", "teaser"])
    bff.server.expect_request(f"{REFS}/types/nope", method="GET").respond_with_response(
        problem(404, "NOT_FOUND", "Type 'nope' not found")
    )
    run("use", "acme", PROJECT, "dev")
    # One with a component that is not there, and one that does not say which of the two it is.
    items = [{"_type": "nope", "image": "@culvert"}, {"image": "@culvert"}]
    run("-o", "json", "entry", "put", ENTRY, "--set", f"blocks={json.dumps(items)}")
    assert bff.last().get_json()["fields"]["blocks"] == items


# -- a singleton type's slug names its one entry (coho-data doc 66) ----------------------

SETTINGS: dict[str, Any] = HELLO | {"slug": "site-settings", "type": "siteSettings"}


def test_a_singleton_types_slug_reads_its_entry_by_the_fixed_slug(run: Run, bff: FakeBff) -> None:
    seen = by_slug(bff, "dev", "site-settings", graph(SETTINGS))
    run("use", "acme", PROJECT, "dev")
    out, _ = run("-o", "json", "entry", "get", "siteSettings")
    assert json.loads(out)["id"] == ENTRY
    assert len(seen) == 1


def test_a_singleton_with_no_entry_yet_says_how_to_make_it(run: Run, bff: FakeBff) -> None:
    by_slug(bff, "dev", "site-settings", problem(404, "ENTRY_NOT_FOUND", "No entry"))
    run("use", "acme", PROJECT, "dev")
    _, err = run("entry", "get", "siteSettings", expect=5)
    assert "siteSettings has no entry on dev yet" in words(err)
    assert "coho entry create -t siteSettings" in words(err)


def test_a_type_of_many_entries_names_none(run: Run, bff: FakeBff) -> None:
    run("use", "acme", PROJECT, "dev")
    _, err = run("entry", "get", "blogPost", expect=2)
    assert "not a singleton" in words(err) and "coho entry list -t blogPost" in words(err)
    assert slug_reads(bff) == []


def test_a_word_that_is_no_type_is_refused_as_an_id(run: Run, bff: FakeBff) -> None:
    bff.server.expect_request(
        f"/api/v1/accounts/{ACCOUNT}/projects/{PROJECT}/refs/dev/types/nope", method="GET"
    ).respond_with_response(problem(404, "NOT_FOUND", "Type 'nope' not found"))
    run("use", "acme", PROJECT, "dev")
    _, err = run("entry", "get", "nope", expect=2)
    assert "dev has no type with that slug" in words(err)

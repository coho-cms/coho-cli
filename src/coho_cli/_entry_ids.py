"""``@<slug>`` wherever a command takes an entry id: the slug is looked up on the same
ref, and the command carries on with the id as if it had been typed.

The lookup is the delivery contract's ``entries-by-slug/{slug}`` read, which the BFF
serves live for a ref under ``preview/`` — one request at depth 0, the entry alone. The
management API has no slug filter on ``entries``, and paging through every entry to find
one is not a lookup.

What that read can and cannot answer:

- Slugs are unique per ref among every node's slugs (coho-data D24), so a slug names at
  most one node. That node may be a content type or an asset rather than an entry, and
  is refused as one.
- A deleted entry has no slug on the ref any more: its id still reaches its history.
- Live reads serve a branch, or an environment on one. A tag is refused as a ref that
  does not exist, so on a tag the id is the only way in.

A singleton type's slug, ``siteSettings``, names that type's one entry, which is looked
up by its fixed slug, ``@site-settings`` (coho-data doc 66). A type of many entries names
none, and is refused as an id.

Entry ids are UUIDs, so no id starts with ``@`` and the prefix cannot shadow one. A UUID
is a well-formed slug too, so ``@<uuid>`` is looked up as a slug like any other.

The same goes for the value of a reference field in ``--set``: ``author=@priya-shah``,
``tags=["@traffic","@drainage"]``, and of an asset field, where the slug is an asset's:
``image=@culvert``, ``downloads=["@guide"]``. A field that holds many also takes them
as a comma list, ``tags=@traffic,@drainage``, with no JSON: a shell has nothing in it to
mangle, where Windows PowerShell 5.1 and cmd drop the double quotes inside a JSON list.
Only reference and asset fields, as the entry's content type declares them, are looked
up, so a text field may still hold ``@handle``, or a comma. The server then checks the
ids as it checks any: that each exists and is of a type, or a media type, the field allows.

Inside a repeater's items it is the same, at any depth, for a repeater given whole as JSON:
each item's component type, by its ``_type``, says which of its fields are references and
assets. No comma lists there: an item is written as JSON already.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any
from uuid import UUID

from coho_management_sdk import NotFound, Ref
from coho_management_sdk.errors import RefNotFound
from coho_management_sdk.transport import segment

from ._slugs import singleton_entry_slug
from ._state import Usage

# A content slug, as `_slugs.content_slug` makes them and the server checks them.
_CONTENT_SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# A type slug. No entry id is one: an id is a UUID, with hyphens.
_TYPE_SLUG = re.compile(r"^[a-z][a-zA-Z0-9]*$")


def entry_id(ref: Ref, raw: str) -> str:
    """The entry id ``raw`` names on ``ref``: itself; for ``@<slug>``, the id of the
    entry with that slug; and for a singleton type's slug, the id of its one entry. Pass
    the ``Ref`` the command then acts on, so the slug is looked up where the id will be
    used."""
    if _TYPE_SLUG.match(raw) and not _is_uuid(raw):
        return _singleton_entry(ref, raw)
    if not raw.startswith("@"):
        return raw
    slug = raw[1:]
    if not _CONTENT_SLUG.match(slug):
        raise Usage(
            f"{raw!r} is not an entry slug: after `@` comes a slug such as @hello-world. "
            "An entry id is a UUID and is passed without the `@`."
        )
    preview = ref.preview()
    try:
        # ⚠️ The SDK's Preview has no by-slug read yet; this is the one request it would
        # make. Move it to `preview.entry_by_slug(slug)` once the SDK has one.
        body = preview._t.get(f"{preview.path}/entries-by-slug/{segment(slug)}").body or {}
    except RefNotFound:
        raise Usage(
            f"cannot look up {raw} on {ref.name}: slugs resolve on a branch, or an "
            "environment on one, and this ref is a tag or does not exist. Use the entry id."
        ) from None
    except NotFound as exc:
        # ⚠️ The BFF answers every 404 it relays as ROUTE_NOT_FOUND for now, its own
        # status page replacing authoring's problem, so a missing slug and a tag both
        # arrive as that. Read as either until the BFF relays the code it is given.
        if exc.code not in ("ENTRY_NOT_FOUND", "ROUTE_NOT_FOUND"):
            raise
        # A UUID is a well-formed slug too, so `@<id>` is looked up rather than refused.
        hint = (
            f"To use {slug} as an entry id, drop the `@`."
            if _is_uuid(slug)
            else "`coho entry list` shows the slugs."
        )
        if exc.code == "ROUTE_NOT_FOUND":
            hint += " On a tag, slugs do not resolve: use the entry id."
        raise NotFound(
            f"no entry with slug '{slug}' on {ref.name}. {hint}",
            code="ENTRY_NOT_FOUND",
            status=404,
        ) from None
    roots = body.get("roots") or []
    if len(roots) != 1:  # pragma: no cover - slugs are unique per ref (D24)
        raise Usage(f"{raw} names {len(roots)} nodes on {ref.name}. Use the entry id.")
    node = (body.get("entries") or {}).get(roots[0]) or {}
    # Only an entry has a content type. A type's or an asset's slug comes back without one.
    if not node.get("type"):
        raise Usage(
            f"{raw} on {ref.name} is a content type or an asset, not an entry. "
            "Slugs are unique across all three."
        )
    return str(roots[0])


def _singleton_entry(ref: Ref, type_slug: str) -> str:
    """The id of a singleton type's one entry, read by its fixed slug (coho-data doc 66)."""
    try:
        type_ = ref.types.get(type_slug)
    except NotFound:
        raise Usage(
            f"{type_slug!r} is not an entry id, and {ref.name} has no type with that slug. "
            "Pass an entry id, @slug, or a singleton type's slug."
        ) from None
    if not type_.singleton:
        raise Usage(
            f"'{type_slug}' is a type with any number of entries, not a singleton, so it "
            f"names no one entry. Pass an entry id or @slug: `coho entry list -t {type_slug}` "
            "shows them."
        )
    slug = singleton_entry_slug(type_slug)
    try:
        return entry_id(ref, f"@{slug}")
    except NotFound as exc:
        if exc.code != "ENTRY_NOT_FOUND":
            raise
        raise NotFound(
            f"{type_slug} has no entry on {ref.name} yet: its one entry will be '{slug}'. "
            f"`coho entry create -t {type_slug}` makes it.",
            code="ENTRY_NOT_FOUND",
            status=404,
        ) from None


def reference_ids(
    ref: Ref, type_of: Callable[[], str], sets: list[tuple[str, Any]]
) -> list[tuple[str, Any]]:
    """``--set`` values, each ``@<slug>`` in a reference or asset field replaced by the id
    of the entry, or the asset, with that slug on ``ref``, in the entry's own fields and in
    its repeaters' items. ``type_of`` gives the entry's content type, and is only called,
    and the type only read, when some value names a slug: otherwise nothing is requested."""
    if not any(_names_slug(value) or _is_comma_list(value) for _, value in sets):
        return sets
    types: dict[str, dict[Any, Any]] = {}
    found: dict[str, str] = {}
    assets: dict[str, str] | None = None

    def fields_of(slug: str) -> dict[Any, Any]:
        # Effective, so a field the type inherits, or takes from a trait, is found too: a
        # subtype's `author=@priya-shah` names its parent's reference field. Each type is
        # read once, a component type as a content type is.
        if slug not in types:
            fields = ref.types.get(slug, effective=True).fields
            types[slug] = {f.get("id"): f for f in fields if isinstance(f, dict)}
        return types[slug]

    def asset_id(raw: str) -> str:
        # Assets are listed once, by the first asset slug named: the management API has
        # no by-slug read for them, and a page of 1000 covers most projects in one request.
        nonlocal assets
        if assets is None:
            assets = {a.slug: a.id for a in ref.assets.iterate(page_size=1000)}
        slug = raw[1:]
        if slug not in assets:
            raise NotFound(
                f"no asset with slug '{slug}' on {ref.name}. `coho asset list` shows the slugs.",
                code="ASSET_NOT_FOUND",
                status=404,
            )
        return assets[slug]

    def resolve(kind: Any, value: Any) -> Any:
        if not (isinstance(value, str) and value.startswith("@")):
            return value
        key = f"{kind}:{value}"
        if key not in found:
            found[key] = asset_id(value) if kind == "asset" else entry_id(ref, value)
        return found[key]

    def field_value(field: dict[str, Any], value: Any) -> Any:
        kind = field.get("type")
        if kind == "repeater":
            return items(field, value)
        if kind not in ("reference", "asset"):
            return value
        if isinstance(value, list):
            return [resolve(kind, v) for v in value]
        if isinstance(value, dict):  # localized: a value for each locale
            return {locale: field_value(field, v) for locale, v in value.items()}
        return resolve(kind, value)

    def items(repeater: dict[str, Any], value: Any) -> Any:
        if isinstance(value, dict):  # localized: a list for each locale
            return {locale: items(repeater, v) for locale, v in value.items()}
        if isinstance(value, list):
            return [item(repeater, v) for v in value]
        return value

    def item(repeater: dict[str, Any], value: Any) -> Any:
        if not (isinstance(value, dict) and _names_slug(value)):
            return value
        # The server fills in `_type` where a repeater holds one component, so do the same.
        of = repeater.get("of") or []
        component = value.get("_type") or (of[0] if len(of) == 1 else None)
        if not isinstance(component, str):
            return value
        try:
            declared = fields_of(component)
        except NotFound:
            return value  # no such component: the server's refusal says so, by path
        return {k: field_value(declared[k], v) if k in declared else v for k, v in value.items()}

    fields = fields_of(type_of())
    out: list[tuple[str, Any]] = []
    for path, value in sets:
        field = fields.get(path.split(".")[0])
        if field is not None:
            if (
                field.get("type") in ("reference", "asset")
                and field.get("many")
                and isinstance(value, str)
            ):
                # `tags=@traffic,@drainage`, or one, `tags=@traffic`: a list either way.
                value = [v.strip() for v in value.split(",") if v.strip()]
            value = field_value(field, value)
        out.append((path, value))
    return out


def _is_comma_list(value: Any) -> bool:
    return isinstance(value, str) and "," in value


def _names_slug(value: Any) -> bool:
    """Whether ``value``, or anything inside it, is a string that starts with ``@``."""
    if isinstance(value, dict):
        return any(_names_slug(v) for v in value.values())
    if isinstance(value, list):
        return any(_names_slug(v) for v in value)
    return isinstance(value, str) and value.startswith("@")


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True

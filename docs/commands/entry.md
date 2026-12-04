# entry

Entries on the current ref. See [content model](../content-model.md) for fields,
locales and ETags.

Wherever a command takes an entry `ID`, `@SLUG` names the entry with that slug on the
same ref: `coho entry put @hello-world --set rank=3`. The CLI looks the slug up (one
request, the delivery contract's `entries-by-slug` read through the BFF) and carries on
with the id. Slugs are unique per ref across entries, types and assets, so a slug names
one thing at most; one that names a type or an asset is refused. Lookups work on a
branch, or an environment on one; on a tag, and for a deleted entry, use the id. Ids
are UUIDs, so none starts with `@`.

A singleton type's slug names its one entry: `coho entry get siteSettings` reads the
entry of `siteSettings`, a type marked singleton (coho-data doc 66), by its fixed slug,
`@site-settings`. The type is read first, and one with any number of entries is refused,
pointing at `coho entry list -t TYPE`. Before the entry is first written, the lookup is
`ENTRY_NOT_FOUND` with the `entry create` that makes it.

A reference field's `--set` value takes `@SLUG` too, on `entry create` and `entry put`:
`--set author=@priya-shah --set 'tags=["@traffic","@drainage"]'`. Each is looked up on
the same ref and written as the id it names; the server then checks the ids as it checks
any. Only fields the entry's content type declares as references are looked up, so a
text field set to `@something` keeps it as typed.
An asset field takes an asset's slug the same way: `--set image=@culvert --set
'downloads=["@roundabout-functionality"]'`, looked up among the ref's assets.

A field of many references or assets also takes a comma list, with no JSON:
`--set "tags=@traffic,@drainage"`, or `--set "tags=@traffic"` for a list of one. It is
the form to use on Windows: Windows PowerShell 5.1 and cmd drop the double quotes inside
a JSON list, so `'tags=["@traffic"]'` arrives as text the server refuses. Double quotes
around the whole value work in every shell. Only reference and asset fields are split,
so a text field keeps its commas.

The type is read, and slugs looked up, only when some `--set` value starts with `@` or
holds a comma. Values in `--file` are written as given.

## `coho entry list [-t TYPE] [--limit N] [--offset N] [--all]`

One page (default 100, max 1000 — out of range is refused, not clamped), or every
page with `--all`. No collection total is reported by design; `hasMore` is what a paging
client needs, and the CLI prints the next `--offset`.

```
ID        TYPE      SLUG         TITLE
0192d6…   blogPost  hello-world  Hello, world
more: --offset 100, or --all
```

## `coho entry get ID [--fields] [--at SEQ]`

The entry and its ETag. `--fields` prints only the fields object — for editing and
feeding back to `put --file`. `--at` prints it as it was at that seq (see below).

## `coho entry create -t TYPE [-s SLUG] [-f FIELDS] [--set PATH=VALUE …]`

`POST …/entries`. With no `-s`, the slug is built from `_name` in kebab-case: `Hello, World!`
becomes `hello-world`. An entry with no `_name` and no `-s` is refused before anything is sent.
For a singleton type the type is read first, and with no `-s` the server gives the entry its
fixed slug, the type's slug in kebab case: `-t siteSettings` makes `site-settings`. Any other
`-s` is refused (`VALIDATION_FAILED` at `/_slug`), and so is a second entry (`SLUG_CONFLICT`,
naming the first).

Fields come from `--file` (path, `-`, or inline JSON — either the
fields object or a document with a `fields` key) and/or `--set`.

`--set path=value` sets a dotted path; the value is parsed as JSON when it parses and
taken as a string otherwise:

```
--set title.en-US="Hello"      # string
--set rank=3                   # number
--set featured=true            # boolean
--set tags='["a","b"]'         # array
--set author=0192…             # reference (a node id)
```

`--set-file path=FILE` is `--set` with the value read from a file, as UTF-8 (a byte order
mark is skipped): JSON when it parses, the file's text otherwise. It is for a value no
shell passes intact, such as a list of repeater items in Windows PowerShell 5.1, which
drops the double quotes inside an argument, and for a long text such as a markdown body:

```
--set-file citations=entries/citations/hello.json   # a JSON list of repeater items
--set-file body.en-US=hello.md                      # the file's text
```

`@SLUG` in a reference or asset field is looked up as for `--set`. Both may be given, on
`entry create` and `entry put`, any number of times.

That includes the fields of a repeater's items, at any depth, when the repeater is given
whole: each item's component type, by its `_type`, says which of its fields are references
and assets. `_type` may be left out where the repeater holds only one component. A text field
in an item keeps its `@`. Values in `--file` are still written as given, so to write items by
slug, give the repeater with `--set-file`:

```
$ cat blocks.json
[ { "_type": "hero", "heading": "Top", "image": "@culvert", "cta": "@hello-world" } ]
$ coho entry create -t landing -s home --set _name=home --set-file blocks=blocks.json
```

Refusals: `VALIDATION_FAILED` (each `errors[]` item printed as `path: message`),
`SLUG_CONFLICT`, `BRANCH_NOT_WRITABLE` (a tag or environment), `FORBIDDEN`.

## `coho entry put ID [-f FIELDS] [--set …] [--slug SLUG] [--if-match ETAG] [--force]`

Two modes:

- **`--set` or `--set-file` only:** read-modify-write. Reads the entry, applies the sets, writes back
  with the ETag it read. `VERSION_CONFLICT` (exit 4) if somebody wrote in between.
- **`--file`:** replaces the fields wholesale. Needs `--if-match` from your last read,
  or `--force` (reads the current ETag and overwrites). Without either, the CLI stops
  with `PRECONDITION_REQUIRED` before sending anything.

The slug carries forward; a `_slug` in the fields renames nothing. To rename, pass
`--slug`, alone or with either mode: the rename and the rest of the save are one version.

```bash
coho entry put @hello-world --slug hello-again
```

A slug another entry on the ref holds is `SLUG_CONFLICT`, and a singleton's entry keeps its
fixed slug. Links to the entry are by id, so they keep working; `@hello-world` and anything
else that looks it up by slug needs the new one.

## `coho entry delete ID [--if-match ETAG] [--force]`

Tombstones the entry — never a physical delete; the tombstone is a version with its own
ETag, which is printed. Shows how many entries still link to it and asks (`-y` skips).
Without `--if-match`, deletes the version it reads now.

## `coho entry history ID [--limit N] [--offset N] [--at SEQ]`

Versions on this ref, by `seq` descending — commit order, not wall-clock. Tombstones
included; a deleted entry still has a history. Per-ref: a feature branch shows the
trunk's history up to the branch point, then its own.

### Reading at an earlier point: `--at SEQ`

Every command that reads the ref takes `--at`, and reads it as it was at that seq: the
`SEQ` a history row prints. `entry list`, `get`, `history` and `references`, `type list`
and `get`, `trait list` and `get`, and `asset list` and `get`. Read on the row's own
`BRANCH`, so the version you get is the one the row names:

```
$ coho entry history @hello-world
SEQ   OP      VERSION   BRANCH          ACTOR     AT
1288  upsert  0192f1…   v1.2.x          0192aa…   2026-10-24T16:30:00Z
1250  upsert  0192c4…   v1.2.x          0192aa…   2026-10-20T09:12:00Z
$ coho --ref v1.2.x entry get @hello-world --at 1250
$ coho --ref v1.2.x type get blogPost --at 1250      # the type as that version met it
```

On a tag, `--at` may go back but not past the tag. A seq below zero, beyond what the
project has reached, or past the tag is refused with `AT_OUT_OF_RANGE`, which says how far
the project has got. Writing commands do not take it.

## `coho entry references ID [--at SEQ]`

What links to this entry on this ref: linking node, kind, slug, field. Complete, never
paginated — "can I delete this" needs the whole answer. Reports; never refuses.

# Rules and units

The preparation workspace is admin-only. Imported provisions, unit boundaries,
and code drafts are separate from `ReviewItem`, assignments, and judgments.
Saving preparation work does not publish new annotator tasks. The existing
annotator workspace and judgment export schema remain compatible.

## Local review

The local database has the `lift-preparation-v1` package: 68 numbered LIFT
provisions, seven competitor-guide provisions, and five course provisions.
Each starts with unit 1 covering the entire provision. Units 2–5 start disabled.
The Red and Black Zone provisions have substantive L4 and s(CASP) code plus
shared support references. Other provisions have no linked substantive code.

Open http://127.0.0.1:5000/admin and sign in with your existing local administrator.
The same workspace is [available online](https://deonticbench-annotations-314d9e7e9dc2.herokuapp.com/admin)
using your existing hosted administrator. Local and hosted accounts/drafts are
stored separately; both contain the approved 80-rule package.

1. **Rules:** filter by source/package, or search identifiers, headings, and text.
   Open **Edit units** for a provision.
2. Enter each unit's `[start, end)` indices manually. The exact source slice and
   original-text highlights preview your inputs without saving.
3. Enable any of the five slots. Each active slot needs one nonempty continuous
   range. Overlaps and gaps are allowed. Focusing its inputs emphasizes its
   source highlight. Unit sections use plain separators.
4. Click the bottom **Save all units** button to save all five definitions and
   the inclusion decision together. One invalid range rejects the whole save. Excluding
   a provision requires a reason; **Units** initially lists included rules only.
5. In **Units**, use **Open code** to edit that specific unit's L4 and s(CASP)
   drafts. Both languages are visible, each with its own editable code box and
   **Save L4** or **Save s(CASP)** button. Each save leaves the other language's
   saved code and unsaved edits alone. Blank code is allowed; drafts are not
   compiled or executed. The clickable rule heading opens unit definitions;
   **Save all units** continues to save boundaries and inclusion only.
6. Verbalization boxes and original reference modules are read-only. Saving code
   preserves the verbalization text and marks its status stale when appropriate.
   Each language has its own disabled **Verbalize** button; neither sends a
   request or changes output until the future verbalizer is implemented.
   Original modules remain separately labeled, with no automatic copy into new
   unit drafts. **← Units** preserves the list filters and page.
7. Saving a disabled slot clears its current bounds, both code drafts, and any
   stored verbalization. Earlier values remain in the expandable history and
   preparation export. Re-enabling starts with empty bounds and code.

The browser warns before leaving either language's unsaved work. Validation
failures, conflicts, session expiry, and failed requests retain the text in the
editor. Newer typing during a save remains unsaved. Copy unsaved text before
reloading a stale tab. Editors use explicit saves, with no autosave.

Verbalization generation remains a later milestone; no generator endpoint exists.
Original `english_gloss` text is not treated as generated output. The admin-only
code API supports GET/PUT at `/api/admin/preparation/units/<unit_id>/code/<language>`
for `l4` and `scasp`. PUT accepts `unit_revision`, `revision`, and `code_text`,
with CSRF protection and revision-conflict checks. It cannot accept generated text.

## Rule display numbers

Admin rule labels use `Rule 1`, `Rule 2`, etc., scoped to each document/version.
They follow stored position and ID order over current passages in the complete document, so search,
pagination, inclusion decisions, and unit changes do not renumber items. Numeric
source references appear secondarily as `Source §1.1.1`; nonnumeric references
use `Reference: zone-red`. Stored titles, identities, and export fields are
preserved. These indices label the existing provision sequence, including its
structural-heading records.

Combining passages changes that working sequence: superseded originals are
omitted, and the combined passage occupies its first original's position.
Original section numbers and links remain available through source provenance.

## Exact source indices

Offsets count Unicode code points in the imported `text_clean`, starting at 0.
The end is excluded. For example, `[7, 9)` can select `🛩️`: the plane and its
variation selector are two code points. A supplementary-plane character counts
as one code point despite occupying two JavaScript UTF-16 code units.

No normalization, trimming, paragraph splitting, or automatic segmentation is
applied to source text. Stored quotes and previews use exact slices. CRLF remains
two code points. A unit belongs to exactly one provision; source changes require
a new package version.

## Exporting and importing evidence

The portable source package is distinct from the editable preparation export.
Create a source package from the repository root, using the existing environment:

~~~bash
conda run -n calibration_env --no-capture-output python -m deonticbench2.preparation_exports --output annotation_platform/instance/lift-preparation-v1.json
~~~

The current workstation already has this file. The command refuses to overwrite
an existing file. For a later evidence revision, choose both a new explicit key
and a new output path:

~~~bash
conda run -n calibration_env --no-capture-output python -m deonticbench2.preparation_exports --dataset-key lift-preparation-v2 --output annotation_platform/instance/lift-preparation-v2.json
~~~

The exporter accepts only the local research catalogue on port 5433 and uses one
read-only, repeatable transaction. It neither migrates that database nor freezes
its draft snapshot. It exports all available versions of the three named DARPA
sources and only encodings linked to their provisions. The current inventory is
80 provisions and eight unique references. It omits credentials, local artifact
paths, unrelated FAA provisions, and `english_gloss`.

Upload the JSON using **Rules → Import a rule package**. The app validates every
identity, reference, text/code hash, and source-span quote before importing.
An exact reimport is a no-op, preserving edited definitions and drafts. A dataset
key with a different package hash returns a conflict; a new key creates another
immutable evidence copy. Imports and editor writes are transactional.

Package `schema_version: 1` contains `dataset_key`, `index_convention`, sources,
rules, encodings, links, and `content_hash`. The package hash is SHA-256 of UTF-8
JSON with sorted keys, compact separators, `ensure_ascii=False`, and the
`content_hash` field omitted. Source and code hashes cover their exact UTF-8
strings. Encoding links distinguish `substantive` from `support`; source spans
describe provision text, not offsets within a module.

**Units → Export preparation JSON** downloads a separate `kind: preparation`,
`schema_version: 2` snapshot. It includes all packages, source text/provenance,
five slot definitions, per-language code and generation metadata, references,
revisions/hashes, inclusion reasons, and preparation audit history. It does not
contain account passwords or hashes. This is a research export, not a reimport
file or a substitute for a database backup. Existing review JSON/CSV exports
retain their existing schema.

Version 2 adds `current_rule_ids` and each rule's `superseded_by_id` and
`combination` metadata. All originals remain in `rules`, including their saved
units, decisions, code, and history. Use `current_rule_ids` for the working
passage sequence; apply inclusion decisions separately. The immutable source
package retains schema version 1 and its original import hash.

## Reviewed passage combinations

A combined rule starts with one active unit covering the entire combined text.
You can split it using the existing five-slot editor. Text preserves the exact
original passages in source order, separated by two newline characters. Source
provenance lists each original passage, its original number, and its range in
the combined text. Those links open preserved, read-only definitions and code.
Superseded originals leave Rules/Units lists, including filtered lists, while
their inclusion decisions, reasons, boundaries, drafts, and audit events remain.
Stale tabs cannot save to a superseded passage.

Apply only a reviewed, versioned manifest after taking a database backup:

~~~bash
python -m flask --app lift_annotations combine-rules instance/reviewed-manifest.json
python -m flask --app lift_annotations combine-rules instance/reviewed-manifest.json --apply
~~~

The first command is a read-only dry run. The second locks the dataset and
original rules/units/drafts, rechecks the reviewed hashes and revisions, and
applies every block in one transaction. Changed decisions, unit definitions,
code, source text, or reference mappings reject the manifest. A successful
repeat is a no-op and preserves later edits to the combined units and code.
Imported encoding modules remain unchanged; linked source ranges are translated
into combined-text offsets. Separate audit events record supersession and the
curation manifest hash. Reimporting the original source package stays a no-op.

## Configuration and code organization

`configuration/admin_editor.json` contains non-secret presentation settings:
five source-highlight colors, density, pagination, and preview length. Restart
Flask after changing it and rebuild Docker images for deployment. `max_unit_slots`
and `index_convention` document persisted invariants: changing them requires an
explicit schema/data migration, not a display setting change.

The `lift_annotations/preparation/` package separates models, package validation
and import, mutations, DTOs, exports, and routes. Jinja pages live in
`templates/preparation/`. The admin JavaScript entry loads the unit-editor
module and one explicit-save helper. `styles/preparation.css` scopes density
and editor styling under `.admin-shell`. The existing annotation entry source,
templates, and review CSS are unchanged. No new UI framework or dependency was
added. Authored source files stay below 800 normally formatted lines.

The `0003` migration adds six tables and does not rewrite annotation records.
Migration `0004` limits current inclusion decisions to Included/Excluded and
refuses to proceed if unresolved Skipped records exist; audit history is retained.
Migration `0005` adds nullable supersession and curation metadata; existing source
rows remain otherwise unchanged until an explicit reviewed combination. Its
downgrade refuses to discard populated combination metadata.
All preparation writes lock the rule, then its ordered slots and language
drafts. Rule and code revisions reject stale writes with HTTP 409. Audit events
preserve before/after definitions and code; disabling never deletes history.
Downgrading refuses to discard an imported dataset. Back up before upgrades.

## Next step: deterministic verbalizer contract

Generation remains a separate implementation step, including verbalization of
the existing real Red/Black Zone encodings after their unit code is prepared.

The explicit **Verbalize** action will accept saved unit ID/revision, language,
saved code revision/hash, and the immutable reference IDs, code hashes, and
snapshot/package versions used by that code. It must reject unsaved/stale input.

Its result will contain read-only text, status, diagnostics, generator version,
vocabulary version, reference provenance, and the exact unit/code revisions and
hashes. Supported constructs will use deterministic templates; unsupported code
must produce an explicit unsupported result without inventing meaning. No code
will execute as part of an editor save. Empty/missing output, current output,
and stale output must remain distinguishable. Boundary/code changes invalidate
the corresponding generation binding. Generation history must be audited.

This checkpoint stores nullable generation fields and computes current/stale
status from the unit revision and code hash. It does not generate text or import
old prose as generated output. The following implementation will complete the
generation result/provenance contract and its versioned persistence.

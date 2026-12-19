# Tiptap rich-text integration

## Storage and trust boundaries

HTML, Tiptap JSON and Markdown were evaluated as storage formats. Tiptap JSON
is schema-specific and would make existing text, XML exchange, templates and
future extension changes brittle; storing sanitized HTML would create a second
rendering contract beside the established Markdown renderer and enlarge the
server-side sanitisation surface. Portable Markdown is therefore retained as
the canonical storage format: it is backward compatible with existing content,
survives copy/XML/API exchange as text, and covers the deliberately enabled
editor extension set through `@tiptap/markdown` round-trips. This is a storage
decision, not a trust decision — Markdown input remains untrusted until the
server renderer escapes and filters it.

In practice, the browser editor never becomes an HTML storage or rendering
authority: Tiptap loads Markdown through `@tiptap/markdown`, serializes the
edited document back to Markdown into the same textarea, and the server stores
only `sanitize_markdown_source()` output. Detail pages, previews, printable
output and generated documents render through `render_markdown()`; raw HTML
remains inert escaped text, links remain protocol-filtered, and inline images
remain limited to permission-checked `attachment:<id>` references in the same
object context.

The no-JavaScript path is the original server-rendered textarea. It accepts
the same Markdown and is submitted without any client conversion.

## Vendored dependency

- Bundle: `testorchestrator/static/vendor/tm-tiptap.js`
- Tiptap packages: exact version **3.35.2**, published 2026-12-07T07:58:27Z
- License: MIT; consolidated Tiptap/ProseMirror/linkifyjs/marked license
  text recorded in `3rdparty/licenses/tiptap-3.35.2-LICENSE.md`
- Delivery: vendored offline asset only; no CDN or runtime package download
- Vendored bundle identity: 520,618 bytes, SHA-256
  `ef85f6d0a35b12fee34b83e4b6efe4f32c021c5dc712c76288ef09d9a32087fd`

The bundle is framework-agnostic vanilla Tiptap and exposes only the small
`window.TmTiptap.createMarkdownEditor()` factory used by `ui-inline.js`.

## Deliberate extension set

Enabled document features are headings, paragraphs, bold, italic,
strikethrough, inline code, code blocks, block quotes, horizontal rules,
bulleted and numbered lists, links, pipe tables and images. Underline and
task-list extensions are deliberately disabled because the server-side Markdown
renderer does not have a corresponding portable rendering contract. External
image URLs are not part of the contract; images are attachment references so
permission and object-context checks remain enforceable.

## Current authoring surfaces

The shared Tiptap surface is the only browser rich editor. It is loaded for:

- requirement-specification scope and acceptance criteria;
- requirement descriptions (externally mastered fields remain disabled rather
  than editable when the source owns the content);
- test-case summary/objective, preconditions, postconditions and step
  action/expected-result fields, including the specification-tree quick-create
  case summary;
- suite description and details in the specification-tree edit dialog;
- project and test-plan descriptions;
- build and milestone descriptions on the plan page;
- reusable text-template content;
- execution-step actual results in the manual run panel.

Case authoring keeps the two step columns aligned in the browser while
submitting ordinary indexed textarea arrays; dynamic add/remove/reorder/
duplicate controls only alter DOM order and never bypass server-side parsing,
validation or sanitisation. Attachment image insertion is available when the
textarea is bound to an existing owning object. Unsaved new objects have no
attachment owner yet, so files are uploaded after the first save and then
embedded through the same permission-checked `attachment:<id>` contract.

### Execution actual-result migration

Execution-step actual results already stored portable Markdown, so no database
or content migration is required. The Tiptap surface consumes that Markdown in
place; pre-upgrade formatting, links, tables and same-object attachment images
continue to render through the unchanged server-side renderer in execution
history, printable output and document/report surfaces. CSV export keeps the
canonical Markdown source and now exposes per-step actual-result rows rather
than dropping step detail.

A new execution step has no attachment id before the result is submitted. For
that workflow the editor image control opens an image picker, appends the file
to the matching step-evidence input with the browser `DataTransfer` API and
inserts a temporary `upload:<percent-encoded-filename>` image reference. When
the multipart result is saved, the server first runs the unchanged central
attachment permission/type/size/storage validation for every selected file and
then rewrites only references whose filenames match images actually attached
to that exact execution step into permanent `attachment:<id>` references.
Unresolved or cross-object `upload:` references are never trusted and do not
render as images. The multi-file execution-evidence and per-step evidence
inputs themselves are unchanged.

The former passive Markdown-preview wiring, object-context preview attributes,
preview-only CSS and the preview-only POST endpoint have been removed from the
browser authoring path. If the vendored editor cannot initialize, the user
keeps the honest plain-Markdown textarea fallback (with template insertion
where applicable), not a second editor system. Server-side `render_markdown()`
remains the canonical rendering and sanitisation boundary for stored content.

### Plain-text and structured-input exclusions

These text areas were audited and deliberately remain outside the rich editor:

- execution notes: plain operational text with local-draft autosave and
  template insertion, rendered escaped rather than as rich text;
- custom-field values, inventory notes, baseline descriptions, XML mapping
  profile descriptions, automation-portal project/suite descriptions and issue
  creation descriptions: plain text or tracker/external-system payload text,
  not Drumlin rich-rendered fields;
- JSON/XML mapping fields, extension configuration, secrets, SSH keys and
  certificate payloads: structured or secret machine input where rich
  formatting would be invalid;
- test-step bulk paste: a transitional plain-text parsing format, while the
  resulting individual step fields are rich editors.

## Acceptance-criteria model decision

The current requirements data model has two distinct concepts:
`TMRequirementSpecification` is an unversioned document/container, while each
`TMRequirement` owns immutable `TMRequirementVersion` rows. There is no
requirement-specification version record to receive a new column. Acceptance
criteria are therefore stored on `TMRequirementSpecification` as optional
specification-level rich text. Requirement-version comparison exposes the
current specification acceptance criteria as explicit context, but does not
falsely represent the field as historical requirement-version content. Copy,
baseline comparison, XML exchange and generated specification documents carry
the specification-level field itself.

# 0085. Documents arrive through the relay; lyrics are timed by reference; sensitivity and rights are claims

Status: accepted (operator, 2026-10-18); amended 2026-10-19 (syllables, their
notes, and forced alignment; Door's check of an approval beyond the circle,
and World's `may_publish`; both accepted by the operator, 2026-10-19); amended
2026-10-19 by [ADR 0092](0092-internet-exposure.md) (the "circle" setting
writes `GREEN`; accepted by the operator, 2026-10-19); amended 2026-10-20 by
[ADR 0113](0113-editing-lead-sheets.md) (underlays, edited lyrics); amended
2026-11-27 (how the forced-alignment extractor, `enrich align-lyrics`, is run;
accepted by the operator, 2026-11-27)

A lead sheet joins chords, meter, form, melody, and lyrics. Specification
0.0.9 holds chords and meter ([ADR 0077](0077-chord-stacks-and-meter.md)),
and a chord sequence already places chords at a document's line and word
without copying the words. Nothing places a lyric line on a recording's
samples, so an application cannot follow the words while a recording plays,
and an ASR transcript, an LRC file, or the operator's own typed lyrics have
no contract to land in. The V2 transcription unit was not ported
([cutover plan](../proposals/cutover-plan.md)).

The documents themselves cannot reach the archive from an application. The
relay refuses an admission whose manifest lists content
([ADR 0056](0056-tailnet-relay.md)), so a lyric file, a chart, or an export
of a Google Doc can be admitted only by an operator tool on the archive
machine.

And nothing yet says who may see what. [ADR 0016](0016-disclosure.md) makes
sensitivity a claim in Traffic Light Protocol labels, [ADR 0018](0018-people-in-the-archive.md)
lets the people a recording records set their own limit, and
[ADR 0010](0010-publication.md) makes rights claims with terms; but no
contract holds either claim, and the relay serves everything to the one login
it allows. Bandmates are about to read the archive (ADR 0088): a private
conversation between takes must not reach them by accident, and a paid
tablature or a commercial recording must not go beyond them.

The operator decided the following on 2026-10-18; this record states it as
given.

- **D7.1** A timed lyric-line claim places lines and words of a lyric
  document at sample spans of a recording, and never copies the words. It
  covers the operator's own documents, LRC files, and ASR transcripts.
  Transcripts become document Artifacts.
- **D7.2** A relay route stages a document's bytes for admission, refusing
  audio and video, for the operator's login only at first. Google Docs come
  in as dated exports, each its own Artifact, with the URL kept as source.
- **D7.3** Minimal sensitivity (operator, circle, published) and rights
  (RightsStatements.org, and "licensed for personal use", such as a paid
  tablature) contracts land in 0.0.10. The relay and the applications enforce
  them before showing or sharing anything.

On accepting this record the operator added one rule: the circle is private,
for every purpose, legal ones included. It is the operator's own archive
shared with people they chose, so anything in it may be shared with the
circle whatever its rights statement; rights govern only sharing beyond the
circle.

## Decision

Four contracts, each version 1, are added by specification 0.0.10:
`archive.claim/document_source`, `archive.claim/timed_lyrics`,
`archive.claim/sensitivity`, and `archive.claim/rights`. Every rule below is
in `world/documents.py`, which uses only the standard library so that the
relay, an importer, or a client can check a proposal before Door does.

### What a document is, and where it came from

A **document** is an outside source's admitted bytes
([vocabulary](../vocabulary.md)): an Artifact like any other. Its payload
holds only its content digest and size (D-8), so what kind of bytes it is,
and where they came from, is a claim about it.

**`archive.claim/document_source` version 1** pins exactly one `document`,
the Artifact revision it describes; zero to eight `derived_from` Artifact
revisions, the content the document was made from (the recording a
transcript transcribes); zero to sixteen `work` Entity revisions of kind
`musical_work`, the Works it is about; and at most one `run`, a derivation
run version 1 Claim revision, when a machine made the document. Its payload:

```json
{
  "media_type": "text/plain",
  "kinds": ["chords", "lyrics"],
  "url": "https://docs.google.com/document/d/<id>",
  "retrieved_at": "2026-10-18T09:30:00Z",
  "filename": "Untitled song.txt"
}
```

- `media_type` (required) is one of the document types below.
- `kinds` (optional) is 1 to 10 distinct values in ascending order from
  `booklet`, `catalogue_response`, `chords`, `licence`, `lyrics`, `notes`,
  `other`, `score`, `tablature`, and `transcript`. A `transcript` pins its
  `run` and at least one `derived_from`.
- `url` (optional) is where the bytes were retrieved, an `http` or `https`
  URL of at most 2,000 characters in the characters RFC 3986 allows, as D-17
  states `document_url`. A claim with a `url` gives `retrieved_at`, an RFC
  3339 full date or UTC instant. `retrieved_at` may also stand alone, as the
  date a file was saved.
- `filename` (optional) is the name the file was given, 1 to 255 characters,
  never a path. It never identifies anything ([ADR 0027](0027-core-payloads-and-installed-contracts.md)).

As in [ADR 0042](0042-work-correspondence.md), the URL says where the bytes
came from and the Artifact is the evidence.

**Google Docs are dated exports.** A Google Doc changes in place, so the
archive never refers to "the document at this URL". Each export is its own
Artifact with its own `document_source` claim, whose `url` is the document's
canonical URL, `https://docs.google.com/document/d/<id>`, whichever view
or export URL it was copied from, and whose `retrieved_at` is the instant of
the export. Door refuses another form of a Google Docs document URL in that
field. The exports of one Google Doc are the Artifacts whose source claims
share that URL, ordered by `retrieved_at`. An export whose bytes equal an
earlier export's is the same content and admits nothing new. A plain-text
export (`text/plain`) is the one a timed lyrics claim can locate; the
operator may also keep a PDF or Word export of the same moment, as its own
Artifact.

**Transcripts are documents.** An ASR run's transcript is admitted as a
plain-text document Artifact, one line per segment, with a
`document_source` claim that pins the run and `derived_from` the recording
it transcribed, and a `timed_lyrics` claim, asserted by the run, that places
its lines and words on that recording. The words live once, in the document;
the times live once, in the claim. A transcript is lyrics only when a person
says so: by asserting a `kinds` that includes `lyrics`, or by timing it
against a Work.

### Timed lyrics

**`archive.claim/timed_lyrics` version 1** pins exactly one `document`, the
lyric document's Artifact revision; exactly one `source`, the audio
Artifact revision whose samples it counts; exactly one `stream`, an
`archive.claim/audio_stream` version 1 Claim revision about that same
Artifact revision; at most one `work`, a `musical_work` Entity revision;
at most one `run`, which a machine's claim pins; and zero to eight
`corrects`, `archive.claim/timed_lyrics` version 1 Claim revisions it
corrects. The `source` is the mix, as for chord stacks; a run that listened
to a separated vocal stem records the stem among its inputs, by its bank key
(ADR 0079).

```json
{
  "sample_rate": 48000,
  "scheme": "text",
  "alignment": {"method": "manual"},
  "lines": [
    {"line": 1, "start_sample": 576000, "end_sample": 720000,
     "words": [
       {"word": 1, "start_sample": 576000, "end_sample": 595200},
       {"word": 2, "start_sample": 595200, "end_sample": 624000}
     ]},
    {"line": 2, "start_sample": 744000, "end_sample": 912000},
    {"line": 1, "start_sample": 2880000, "end_sample": 3024000}
  ]
}
```

- `sample_rate` equals the stream's, and no span ends after its
  `sample_count`.
- `scheme` says how the document is counted: `text` or `lrc` (below).
- `alignment` (required) is how the document's lines were placed on the
  samples: `method` (1 to 200 characters; `manual` for a person tapping
  along, `lrc timestamps` for an LRC file's own times) and optional
  `max_error_samples`, at least 0. A lyric document has no samples of its
  own, so every timed lyrics claim states one.
- `lines` holds 1 to 10,000 objects, each a `line` number (from 1),
  `start_sample` and `end_sample` with `0 <= start < end`, an optional
  `end`, and optional `words`. Lines are in order of start, and may overlap:
  two voices sing at once. A line sung twice is placed twice.
- `words` holds 1 to 200 objects, each a `word` number (from 1) within that
  line, `start_sample`, `end_sample`, and an optional `end`. Words are within
  their line's span, in order, never overlapping, with strictly increasing
  numbers.
- `end` is `asserted` (also when absent) or `held`, as in a chord stacks
  span: an LRC file gives each line's start and the asserter holds it to the
  next. The payload states `hold_rule` (1 to 500 characters) exactly when
  some end is held.
- `confidence_scale` (1 to 200 characters) names what a machine's
  confidence means; then every line and word carries `confidence`, exact
  decimal text, and otherwise none does. A confidence compares only within
  its claim (INV-8).

**Locators, exactly.** The document is UTF-8, with an optional byte order
mark. A line ends at LF, CR LF, or a lone CR, and a final line break starts no
further line; `line` 1 is the first line. A word is a maximal run of
characters without the Unicode `White_Space` property; `word` 1 is a line's
first. Under `lrc`, LRC time tags (`[mm:ss.xx]` at a line's start and
`<mm:ss.xx>` within it) are not words, and line numbers still count every
line of the file, its tag lines included. Door does not read content, so it
cannot check that a numbered line exists; `check_locators` does, for an
importer or a view, and a locator that misses is an error there, never an
empty line.

**The words stay in the document.** No field of the claim holds a word, and
an unknown field is refused, so a client cannot slip a line's text into
one. This is ADR 0077's rule for chord sequences, for the same reason: the
words are the document's, under the document's own sensitivity and rights,
and a claim copied from them would carry them past both. The words are
joined only when shown (`lyric_view`), from document bytes the viewer may
see (below). The joined lines are a view, never stored.

**One document, several placements.** A lyric document may be placed on many
recordings, each placement its own claim, and on one recording by several
asserters. A correction is its own claim citing in `corrects` what it
corrects, as in ADR 0077; how the correction overlay shows it is
ADR 0082's. When a Google Doc is
exported again and its lines move, the earlier claims keep pointing at the
earlier export, which is unchanged; a placement against the new export is a
new claim.

**Untimed lyrics stay in the document.** A Work's lyrics without a recording
need no claim of this contract: the document is the lyrics, its
`document_source` names the Work, and a chord sequence locates its chords at
the document's lines and words. A lead sheet
(ADR 0084) pins the document Artifact for untimed
lyrics and a `timed_lyrics` claim for timed ones.

### The relay stages documents

**`POST /documents/stage`** takes `{media_type, content, filename?}`, with
the bytes as base64 in `content`. It is a JSON body because ADR 0056's
defence against other pages relies on every write being
`application/json`; a raw `text/plain` body is one a page on another origin
may send without asking. The relay:

1. refuses any caller but the active operator's person (`operator_only`).
   Bandmates who read and assert under ADR 0088 do not stage content;
   opening the route to them is a later decision;
2. decodes the bytes, up to 64 MiB;
3. refuses audio and video (`content_audio_or_video`): a declared
   `audio/*` or `video/*` type other than `audio/midi`, and bytes that begin
   like an audio or video container or stream (RIFF WAVE or AVI, AIFF, ISO
   base media such as MP4 and M4A, FLAC, Ogg, MP3 and ADTS frames, Matroska,
   ASF, MPEG program and transport streams, and others listed in
   `audio_or_video`), whatever type they are declared as. A zip-based
   document whose members include such bytes is refused too;
4. refuses a type not on the list below (`media_type_unsupported`), and bytes
   that are not what their type says (`content_mismatch`): text that is not
   UTF-8 or holds a NUL, a PDF without its header, a zip document without its
   marker entry;
5. adds the bytes to the staging git-annex repository on the archive machine
   ([ADR 0023](0023-admission-and-staging.md), [ADR 0070](0070-capture-import.md))
   and answers the row an admission manifest's `contents` needs (`digest`,
   `size`, `annex_key`, `staging_remote`), the canonical media type, and,
   when the content is already an Artifact's, that Artifact.

The document types are `text/plain` (lyrics, LRC, ChordPro, transcripts,
plain-text exports), `text/markdown`, `application/json` (a saved catalogue
response), `application/pdf`, `application/rtf`, Word (`.docx`) and
OpenDocument text, MusicXML (`+xml` and compressed `.mxl`),
`application/x-guitar-pro` (versions 3 to 8), `audio/midi`, `image/png`, and
`image/jpeg` (a scanned booklet or a photographed chart). It is an
allowlist: anything else is refused until a decision adds it.

**Staging admits nothing.** The client then sends an ordinary admission
through `/door/admit`. This record amends ADR 0056 so that the relay passes
an admission whose manifest lists content when, and only when, every
content row is bytes this relay staged for the same caller, and every
Artifact carrying them is described in the same batch by a
`document_source` claim stating the media type it was staged as
(`check_document_admission`). Any other content admission is still refused
as `content_not_relayed`; one whose staged Artifact is undescribed or
described as another type is `content_not_described`. Audio still enters
only through the importer ([ADR 0070](0070-capture-import.md)). Door checks
everything it checks for any content admission. Staged bytes that are never
admitted are operational state: the relay reports them, and they are removed
after seven days.

The relay still owns no archival state; the staging repository is
operational, and losing it loses only what was not yet admitted.

### Sensitivity

**`archive.claim/sensitivity` version 1** is the claim ADR 0016 describes.
It pins 1 to 1,000 `subject` revisions of distinct objects, of any shape,
and no `run`: a sensitivity is a person's, never a machine's. Its payload is
`{label, reason?}`, where `label` is a Traffic Light Protocol 2.0 label,
`RED`, `AMBER`, `GREEN`, or `CLEAR`, and `reason` is 1 to 2,000 characters.
Its envelope `agent` is the person whose limit it is: the operator for their
own, or the person the content records (ADR 0018), recorded by the operator
with that person as its author. [ADR 0088](0088-bandmates.md) keeps
sensitivity claims the operator's to send, so a bandmate with a login does
not assert one through the relay in 0.0.10; whether they should, for limits
that only narrow, is open.

The three settings of D7.3 are three of those labels, so nothing new is
invented and ADR 0016's table is unchanged:

| Application setting | Label | Furthest class ([ADR 0010](0010-publication.md)) |
|---|---|---|
| operator | RED | private: the operator only |
| circle | AMBER | circle: people chosen one by one |
| (not offered) | GREEN | service: a processor, but no one else |
| published | CLEAR | open and distribution |

`GREEN` stays admissible because ADR 0016 needs it for processors: a
recording that may go to a hosted transcription service. Service is further
out than circle, so a `GREEN` object may also be shown to the circle.
Applications offer the three settings, and show a `GREEN` claim made
elsewhere as "circle".

A label applies to the object it names, every revision of it, so revising
an object never escapes its label. For each person and object, that
person's latest sensitivity claim about the object, by Door's recording
time, is their limit: so only they lift it, by a later claim, as ADR 0018
requires, and the operator's later `CLEAR` does not lift a bandmate's
`RED`. The strictest limit of all persons wins. A judgment changes no
limit.

### Rights

**`archive.claim/rights` version 1** is one rights statement with its terms.
It pins 1 to 1,000 `subject` revisions of distinct objects, each an Artifact
or an Entity of kind `musical_work`, `recording`, or `release`, since a
composition and a recording of it have separate rights (ADR 0010); zero to
eight `holder` person or organisation Entity revisions; at most one
`licensee`, a person; at most one `document` (the licence, a receipt, a
terms page); and at most one `run`. Its payload:

```json
{
  "statement": "personal-use-licence",
  "from": "2026",
  "text": "for personal, non-commercial use only",
  "document_url": "https://tabs.example/receipt/1",
  "retrieved_at": "2026-10-18"
}
```

- `statement` (required) is a RightsStatements.org statement, by its
  identifier (`InC`, `InC-OW-EU`, `InC-EDU`, `InC-NC`, `InC-RUU`, `NoC-CR`,
  `NoC-NC`, `NoC-OKLR`, `NoC-US`, `CNE`, `UND`, `NKC`; its URI is
  `http://rightsstatements.org/vocab/<id>/1.0/`), or the one local statement,
  `personal-use-licence`: the subject was licensed to the `licensee` for
  their own use, as a paid tablature or chart is. A claim names a
  `licensee` exactly when its statement is `personal-use-licence`.
- `jurisdiction` (optional) is an ISO 3166-1 alpha-2 code.
- `from` and `until` (optional) are partial dates (`YYYY`, `YYYY-MM`, or
  `YYYY-MM-DD`): the term, such as a licence period or the year a copyright
  ends. The latest day `until` can mean is not before the earliest day `from`
  can mean.
- `text` (optional, 1 to 2,000 characters) is the terms as written.
- `document_url` and `retrieved_at` describe the pinned `document`, and are
  allowed only with one, as in ADR 0078.

The specification release ships the statements as a SKOS scheme whose
concepts are each `skos:exactMatch` the RightsStatements.org statement;
`personal-use-licence` has no match.

### Reach, and what the relay and applications enforce

**The reach of an object** is how far it may be shown or shared, computed by
World and never stored (`reach` in `world/documents.py`). It is read over the
object and everything it pins, transitively, through every revision of each
(the *closure*), and from a document to what its `document_source` says it
was made from. So a chord claim, a timed lyrics claim, or a lead sheet that
pins a recording carries that recording's limit, and a transcript carries
the limit of the recording it transcribed.

- **Sensitivity:** the furthest class is the strictest label's, over every
  object in the closure. No label means no limit from sensitivity.
- **Rights:** every Artifact, Work, recording, and release in the closure
  needs a rights claim that permits a class beyond service, or it goes no
  further than service (INV-21). A statement `InC` or `InC-*` whose
  `holder`s include the active operator permits distribution; `NoC-US`
  permits distribution; `NoC-NC` permits open; every other statement
  permits service, as does a permitting statement outside its `from` and
  `until` on the day it is read; `personal-use-licence` permits the circle
  and nothing beyond it. The strictest claim about each object wins,
  whoever asserted it.
- **The circle is private.** The circle is the operator's own archive shared
  with people they chose, as they already stream recordings to them, so
  rights never limit it: whatever its rights statement, anything (a
  copyrighted recording, its stems and renders, the machine claims read from
  it, a bought tablature) may be disclosed to the circle. The permit table
  governs only sharing beyond the circle. Sensitivity still limits the
  circle: a `RED` label, inherited through pins, keeps an object from it.

**`may_show(object, viewer, audience)`** answers whether the relay or an
application may show an object to a person reaching them as an exposure
class. The operator is always shown everything: no limit takes the
operator's own memory from them (ADR 0018). Anyone else is shown an object
only when the audience is within both limits; since rights never limit the
circle, only sensitivity can keep an object from a member. A true answer is necessary, never sufficient: the person must
also be granted the disclosure (INV-25), which ADR 0088's circle rules
decide. The relay checks it on every route that returns content or derived
media (ADR 0088, ADR 0089), and
before admitting a publication approval, once publication is built
(cutover condition 8); an application checks it before offering to share.

**The relay serves document bytes.** `GET /documents/{digest}` answers with
an admitted document's bytes, with its `document_source` media type, when
the digest is a document Artifact's content in World's selected generation
and `may_show` allows the caller. This amends ADR 0069's "never serves an
original's bytes" for documents only; it never serves an Artifact that a
`document_source` claim does not describe, and never audio or video. An
application shows timed lyrics by joining the words from these bytes.

**New nouns.** Timed lyrics, locator scheme, document source, reach, and
personal-use licence enter the [vocabulary](../vocabulary.md). None is a
subsystem: each names part of a claim, or a view of claims. They own no verb
beyond Annotation's *assert*, Enrichment's *derive*, and Door's *admit*,
enforce no new invariant (reach is how INV-21, INV-25, and INV-26 are applied
to what the relay shows), and hold no state outside the claims Door admits.

## Consequences

- The operator can type lyrics in a Google Doc, export them, and time them
  against any number of recordings from a phone, and a bandmate can follow
  them while practising, without a word of them in any claim.
- LRC files and ASR transcripts land in the same contract as a person's
  tapping, each attributed; a person's timing and a machine's coexist, and a
  correction cites what it corrects.
- A paid tablature can be admitted, used by the operator, and shared with
  the circle, and never goes beyond it. A copyrighted recording, its stems,
  and the claims read from it reach the circle as they reach the operator's
  streaming server's listeners; only publishing them waits on rights.
- A private moment in a rehearsal can be labelled RED, and every claim that
  pins that recording stays private with it.
- Inheritance through pins is strict: a lead sheet pinning a chord claim
  read from a RED recording is RED. To share the lead sheet, the operator
  pins claims from another recording, or the person who set the limit lifts
  it. This errs towards showing less.
- Publishing stays unbuilt. When it is built, nothing reaches open or
  distribution without a permitting rights claim on every Artifact and Work
  it pins, the operator's own included.
- The relay gains one write route, one read route, and five refusal codes:
  `operator_only`, `content_audio_or_video`, `media_type_unsupported`,
  `content_mismatch`, and `content_not_described`. `request_malformed`,
  `body_too_large`, and `content_not_relayed` keep their meanings.
- Raw SPARQL over `/world/query` still answers every projected claim to its
  caller. ADR 0088 keeps it the operator's: a bandmate reads only named
  views filtered by the circle's readable set, so reach is enforced on
  content routes and views.
- No invariant changes.

## Relation to other decisions

- [ADR 0010](0010-publication.md): rights are the claims it describes, with
  RightsStatements.org and terms; INV-21 is applied as reach.
- [ADR 0016](0016-disclosure.md) and [ADR 0018](0018-people-in-the-archive.md):
  sensitivity is their claim, with their labels and their lifting rule; the
  operator's override past a limit (one destination, no further than
  service) is a disclosure record, which this record does not define.
- [ADR 0023](0023-admission-and-staging.md): staging and admission are
  unchanged; the relay is one more staging host.
- [ADR 0056](0056-tailnet-relay.md): amended so that an admission listing
  content staged by the relay is relayed.
- [ADR 0069](0069-derived-media.md): amended so that document originals are
  served, by digest, under reach.
- [ADR 0077](0077-chord-stacks-and-meter.md): the same source, stream,
  alignment, held end, and locator rules; timed lyrics are the lyric sibling
  of a chord sequence's line and word locators.
- [ADR 0078](0078-contributions.md): the same document, URL, and retrieval
  fields.
- [ADR 0079](0079-machine-harmony-claims.md): stems a run listened to
  are cited by bank key in the run.
- [ADR 0082](0082-views-and-current.md): the correction overlay and
  named views of timed lyrics.
- [ADR 0084](0084-lead-sheets.md): a lead sheet pins timed lyrics claims and
  lyric documents.
- [ADR 0086](0086-notes-and-melody.md): a melody note may later point
  at a lyric word by the same locator.
- [ADR 0088](0088-bandmates.md): bandmates' logins, the
  readable set and the disclosure grant that reach is checked beside, and
  the co-writer consent (D12.2) this record leaves to it.
- [ADR 0089](0089-practice-audio-and-exports.md): bank audio is served under
  the recording's reach.

## Alternatives considered

- **Copying lyric lines into the timed claim.** It is simpler to display, but
  the words would then be in a claim with its own sensitivity, outside the
  document's rights, and a correction to a typo would be a new claim per
  placement. ADR 0077 rejected the same for chord sequences.
- **Admitting LRC or WebVTT as the timed form itself.** Their times are in
  seconds against whatever file the author had, not samples of an archive
  stream, and their words and times are inseparable; an LRC file stays a
  document, and its times become a claim with an alignment.
- **Transcripts as claims holding their text.** The transcript would be
  words in a claim, invisible to rights and to the lyric view. As a document
  it is content, with a digest, and its timing is a claim like any other.
- **A Google Doc as one Artifact revised in place.** An Artifact is content;
  bytes that change are new content. Successive exports sharing a URL keep
  every version, and old placements stay valid.
- **The relay fetching Google Docs itself.** It would need Google
  credentials on the archive machine and a route that reaches the internet;
  the operator's client exports and stages instead.
- **Raw bodies for staging.** `text/plain` is a body another origin may post
  without a preflight, which ADR 0056's origin rule relies on.
- **Three new sensitivity values (`operator`, `circle`, `published`).** ADR
  0016 already chose TLP labels with a class table; three of them are the
  three settings, and a second vocabulary would need a mapping forever.
- **A label on a contract or a kind.** ADR 0016 rejected it; every claim
  kind holds both private and shareable content.
- **Inheriting limits only from the claim's direct pins.** A lead sheet pins
  a chord claim, which pins the recording; one step would let a RED
  recording's chords reach the circle through the lead sheet.
- **Creative Commons licences as rights statements.** RightsStatements.org
  is for works that a licence does not cover, and ADR 0010 chose it. A
  later version may add licences for the operator's own works when
  publication is built.

## Amendment, 2026-10-19: syllables, their notes, and forced alignment

Status: accepted (operator, 2026-10-19). Drafted from the decisions the
operator confirmed on 2026-10-18, for specification 0.0.10, which is
unreleased, so `timed_lyrics` version 1 is amended in place. Where this
section and the text above differ, this section holds.

### Context of the amendment

Timed lyrics stop at the word. A lead sheet and its MusicXML export put
lyrics under notes a syllable at a time, and a word of three syllables over
three notes cannot be written from a word's span. Nor does anything say
which notes carry a syllable, so a melisma (one syllable over several notes)
has no extender. Machine timing so far came from ASR text, which is not the
lyric document's words.

Forced alignment of the known lyric document to the vocal stem, tried on
the experimental data, placed 50.5% of line starts within ±300 ms of the
reference timings, but those references were themselves off by 0.5 to 0.8
seconds, so the figure bounds the references as much as the aligner. About
half of the syllables had no note of the vocal line under them. It cost
about 29 seconds of wall time per minute of sung audio on the x86-64
laptop.

### Decision of the amendment

**A word may hold syllables.** A word of a `timed_lyrics` line gains
optional `syllables`: 1 to 32 objects, each a `syllable` number (from 1)
within the word, `start_char` and `end_char` (Unicode code point offsets
into the word, from 0, end exclusive), `start_sample`, `end_sample`, and
optional `confidence` and `carried_by`. Syllables lie within their word's
span, in order, never overlapping, with strictly increasing numbers and
character ranges. A syllable has no `end` of its own: a held word's hold is
its last syllable's. The locator is line, word, syllable; the characters
stay in the document, as words do, and World's `check_locators` checks that
a syllable's offsets fall within its word. Door does not read content.

```json
{"word": 2, "start_sample": 595200, "end_sample": 624000,
 "syllables": [
   {"syllable": 1, "start_char": 0, "end_char": 3, "start_sample": 595200, "end_sample": 604800,
    "carried_by": {"notes": "sha256:…(vocals)", "onsets": [595200]}},
   {"syllable": 2, "start_char": 3, "end_char": 6, "start_sample": 604800, "end_sample": 624000,
    "carried_by": {"notes": "sha256:…(vocals)", "onsets": [604800, 614400]}}
 ]}
```

**A syllable may name the notes that carry it.** A timed lyrics claim pins
zero to 8 distinct `notes`, notes version 1 Claim revisions (ADR 0086) about
the same `source` revision. `carried_by` names one pinned claim's revision
and 1 to 64 strictly increasing `onsets`, each the `onset_sample` of a note
in it; of several notes at one onset, the highest is meant. Several onsets
are a melisma, and the extender is drawn to the last. Every pinned notes
claim is named by at least one syllable. A syllable with no `carried_by` is
placed on the samples only. Where a syllable states its notes, a view that
puts syllables on notes, such as written rhythm (ADR 0086), puts it on
them, whatever a machine's alignment of the samples would choose
(confirmed by the operator, 2026-10-19). That each onset is a note of the named claim is
World's check, since it reads the pinned claim's notes.

**Machine timing is forced alignment, recorded as a run.** A machine's
timed lyrics claim comes from aligning the known lyric document to the vocal
stem, never from ASR text: an ASR transcript is a document of its own. Its
`run` (ADR 0064) uses the lyric document's revision and the stem by bank key
(ADR 0079), and its `parameters` Artifact names the aligner, its version,
the language, and the syllabification rule. Its `alignment.method` is
`forced alignment`. A person corrects it with their own claim citing it in
`corrects`.

**Exports write syllables under their notes.** The MusicXML exporter of
[ADR 0089](0089-practice-audio-and-exports.md) writes each carried syllable
as a `<lyric>` on its first note, with `<syllabic>` `single`, `begin`,
`middle`, or `end`, and `<extend>` to the last note of a melisma; LilyPond's
writes `\lyricmode` with hyphens and extenders. The words are joined from
the document only for a viewer who may see it, as `lyric_view` joins them,
so an export with lyrics reaches no further than the lyric document.

### Contract changes of the amendment

1. `archive.claim/timed_lyrics` version 1: a word gains optional
   `syllables`; the claim gains zero to 8 `notes` references; a syllable
   gains optional `carried_by`.
2. Door, by JSON Schema and profile rules: syllables ordered by number,
   within their word's span, not overlapping in samples or in characters;
   `confidence` on every line, word, and syllable exactly with a
   `confidence_scale`; `carried_by` names exactly the pinned notes claims,
   its onsets strictly increasing; pinned notes claims distinct and about
   the same `source` revision. Two existing rules grow a form for this:
   `x-archive-sequential-spans` and `x-archive-contained-spans` may each be
   a list, and may name a path to nested arrays (specification 0.0.10,
   D-18).
3. World: `check_locators` checks syllable offsets; each `carried_by` onset
   is a note of the named claim; `lyric_view` joins syllables and names
   their notes.
4. A forced-alignment extractor with a manifest (ADR 0074), whose run
   records the document, the stem, and its parameters.
5. ADR 0089's MusicXML and LilyPond exporters write the syllables.

### Consequences of the amendment

- A lead sheet can put each syllable under its note, and an export carries
  them, without a character of the lyrics in any claim.
- With about half of the syllables carried by no note, a view must place
  the rest somehow; how is
  [open](../open-questions.md#claims-and-provenance).
- A machine's alignment states no `max_error_samples` until it is measured
  against references better than those tried.
- About 29 seconds of wall time per sung minute makes alignment a run by
  request, not part of every import.
- Syllable and carried-by enter the [vocabulary](../vocabulary.md).
- No invariant changes.

### Alternatives considered in the amendment

- **Syllable text in the claim.** It would carry the words past the
  document's sensitivity and rights, which the decision above refuses.
- **A separate contract linking syllables to notes.** The link is part of
  how a line is sung, made by the same aligner from the same stem; a second
  claim would have to repeat every locator.
- **Timing from ASR output.** ASR guesses words; the document has them.
  Aligning the known words gives timings for the operator's text, not a
  transcription to reconcile.
- **Linking a syllable to a Work-level melody item.** The timed claim is of
  one recording; the untimed tune has no samples to align. Syllables under
  a Work's melody wait on the note-by-note alignment already left open.

## Amendment, 2026-10-19: Door checks an approval beyond the circle, and World says whether it may still publish

Status: accepted (operator, 2026-10-19), from the review of the 0.0.10
implementation, for specification 0.0.10, which is unreleased. Where this
section and the text above differ, this section holds.

### Context of the amendment

The decision above computes reach and says the relay checks it "before
admitting a publication approval, once publication is built". The review
asked where that check lives. A publication approval version 1 names a
destination and nothing about its class, and Door "records `destination`
exactly and does not check it against policy" (D-13), so Door could admit
an approval to a website for a copyrighted recording or a co-written song
nobody consented to share. And a check made only at admission is stale by
the time anything is sent: a rights claim's `until` passes, a co-writer
supersedes their consent, a sensitivity label is added.

### Decision of the amendment

**The check lives in both places.**

- **Door refuses at admission.** A publication approval version 2 states
  the `class` of its destination (ADR 0010's exposure classes), which is the
  furthest the approval reaches. When its `decision` is `approve` and its
  class is `service`, `open`, or `distribution`, `door transition` refuses
  it unless, for every covered revision: the reach of its object, computed
  as this record computes it on the UTC date of the transition, allows the
  class by sensitivity and by rights (the permit table, the strictest claim
  winning); and ADR 0088's sharing gate passes for the destination, so every
  co-written Work the covered revisions touch has every co-writer's head
  `approve` consent naming the destination exactly and covering every
  covered revision. The refusal is `proposal_refused`, naming each blocking
  object, label, statement, writer, and revision. The operator's override
  past a sensitivity limit (ADR 0016) is not defined; until it is, Door
  refuses.
- **World says whether it may still publish.** World serves `may_publish`:
  given an approval revision and a date, whether that approval still
  permits publication, and if not, everything that blocks it: the approval
  is not the head, is withdrawn, holds back, is version 1, or is to the
  circle or private; a covered object's reach no longer allows the class; a
  consent is missing, refused, superseded, or for other revisions. A
  publisher calls it at publish time, because rights can expire and
  consents change. On reach and the sharing gate, Door's refusal and
  World's answer for the same snapshot and date agree.

**A version 1 approval reaches no further than the circle.** It states no
class, so Door cannot check it; a fact that cannot be established must not
widen disclosure (S-32). It stays admissible, and the circle (ADR 0088)
reads it as before. Publishing beyond the circle needs a version 2
approval. A publication withdrawal version 2 withdraws an approval of
either version; no approval is withdrawn twice, by either version.

**0.0.10 ships no publisher.** Nothing is sent beyond the circle by this
release; the check and the view are in place for when a publisher is
built, which must call `may_publish` and must not send when it says no.

### Contract changes of the amendment

1. `archive.transition/publication_approval` version 2: version 1 with a
   required `class` (`private`, `circle`, `service`, `open`, or
   `distribution`) and the profile rule `x-archive-beyond-circle`.
2. `archive.transition/publication_withdrawal` version 2: version 1 whose
   `withdraws` pins a publication approval of version 1 or 2.
3. Door: the rule, enforced in `door transition`; both versions in the
   transition dispatch table.
4. World: the `may_publish` view; the circle's readable set reads a
   version 2 approval to the circle's destination whose class is `circle`
   as it reads version 1, and both withdrawal versions.

### Consequences of the amendment

- An approval Door admits for a destination beyond the circle was allowed
  on the day it was made; `may_publish` says whether it still is.
- Door's admission now reads rights, sensitivity, origin, consent, and
  membership claims across the snapshot, as World does; a test holds Door
  and World to the same answers.
- The relay's circle disclosures need no change.
- No invariant changes: this is how S-30 and S-32 are applied to an
  approval.

### Alternatives considered in the amendment

- **Only World, at publish time.** An approval Door admits is a record that
  the operator authorized a disclosure; admitting one the archive's own
  claims forbid makes the record say something untrue.
- **Only Door, at admission.** Rights expire and consents change; an
  approval checked once can be stale before the first byte is sent.
- **Class in policy instead of the approval.** ADR 0010 lets an approval's
  scope name a class; stating it in the approval lets Door check what the
  operator approved without reading configuration it does not hold.
- **Refusing version 1 approvals from 0.0.10 on.** The circle and the
  fixture use them, and reading them as circle-at-most closes the gap
  without breaking either.

## Amendment, 2026-10-19: the "circle" setting writes GREEN

Made on the acceptance of [ADR 0092](0092-internet-exposure.md), which
gives the reasons. Members now reach the relay over the internet through
Cloudflare, a processor of class service, and an `AMBER` limit's furthest
class is circle, so as decided above everything set to "circle" would be
withheld from every internet member. The text above is left as it was
accepted; where it disagrees with this section, this section holds.

- The settings table's "circle" row becomes `GREEN` (furthest class
  service: the circle and its processors). `AMBER` is no longer offered as
  an application setting, though it stays admissible.
- From this amendment on, the "circle" setting writes `GREEN`. Claims
  already written stay as they are: an existing `AMBER` limit stays
  tailnet-only until its author relabels it; members may relabel their own
  ([ADR 0094](0094-peoples-writes.md)), and the operator the operator's.
- Applications show an `AMBER` claim as "circle (tailnet only)".
- Cloudflare is never treated as circle to get around a limit.

## Amendment, 2026-10-20: words under a Work's tune, and edited lyrics

Made on the acceptance of [ADR 0113](0113-editing-lead-sheets.md), which
gives the reasons. The text above is left as it was accepted; where it
disagrees with this section, this section holds.

- **`archive.claim/underlay` version 1** places a lyric document's
  syllables under a Work-level melody's items by index, optionally under
  named passes of a repeat. It answers the alternative this record set
  aside ("linking a syllable to a Work-level melody item").
- A save that changes notes re-asserts, remapped, every timed lyrics claim
  linked to them; the `stale_lyric_links` view lists any it missed.
- Words edited in an application are a new plain-text document with a
  `document_source` claim `derived_from` the document they were edited
  from. A member stages one under ADR 0094's `admit`, which already opened
  `/documents/stage` to members holding it.

## Amendment, 2026-11-27: how the forced-alignment extractor is run

Status: accepted by the operator, 2026-11-27, with the merge of contract
change 4 of the amendment of 2026-10-19 and the fixes of its review. Where
this section and the text above differ, this section holds.

### Context of this amendment

Contract change 4 asks for "a forced-alignment extractor with a manifest
(ADR 0074), whose run records the document, the stem, and its parameters".
[ADR 0074](0074-extractor-contract.md) left two things in the way. An
extractor measures one content and the features it needs; nothing gives it
a second input, and an aligner needs the lyric document's words beside the
stem. And the feature-bank runner runs every extractor of its catalog over
every content (`run all`, the backfill), while the amendment above makes
alignment "a run by request, not part of every import", with an input only
a person can name (which document, which recording).

An operator-local trial on 2026-11-27 measured the method on the shadow's
stems and references: torchaudio's `WAV2VEC2_ASR_BASE_960H` (fairseq
weights, MIT) in one pass with a free token at every line boundary placed
78% of line starts within ±300 ms once each reference's constant offset was
removed (the references themselves are off by up to 1.1 s), at about 13 s per
active minute on two threads (the text above, "About 29 seconds of wall
time per sung minute", measured `MMS_FA`; the cost is lower, and alignment
stays by request for the reason above, an input only a person can name); Pyphen `en_US` 2/2 with a vowel-group fallback
matched an OMR book's syllable splits on 85.8% of 7,248 words; the rule
below gave 78% of syllables a note, 29% a melisma; and a mean letter
probability below 0.10 caught the 5 of 121 alignments that were lost. The
trial's earlier aligner, `MMS_FA`, has CC-BY-NC-4.0 weights.

### Decision of this amendment

**An aligner is an extractor kept outside the catalog.** Its manifest is an
`archive-extractor/1` manifest, checked as any other, in
`enrich/aligners/<id>/` rather than `enrich/extractors/`, so the runner and
the backfill never load it. Its command names programs the operator
configures, as a model extractor's does: `${align-python}` (an interpreter
with its libraries) and `${align-weights}` (the directory holding its
checkpoint). The manifest pins the checkpoint by digest and the program
refuses any other, so weights are never bundled, and an aligner whose
weights may not be shipped is operator-local by configuration alone. The
first is `align-wav2vec2` version 1, the method above. Its threads are
one of its settings (2): another count gives other floats, so it is
another run.

**`enrich align-lyrics` runs it by request.** A person names the mix, the
lyric document, its scheme, and optionally a vocal notes claim. The command
gives the aligner the extractor request (`archive-extractor-request/1`) with
one member more, `document`: the path of the document's words by line, as
World's `document_lines` counts them, with the document's digest and
scheme. The stem is the bank's `stems/vocals` of the mix (or another stem
named), of the whole recording. The aligner runs as an extractor runs (its
own process group, a timeout) and its output directory is checked as one
is (`check_result`), but nothing is filed in the bank: its answer becomes a
claim at once, and a rerun aligns again. The words file lives only in a
scratch directory, removed when the aligner exits.

**The aligner says locators and times, never words.** Its `alignment`
output holds lines by number, words by number in their line, syllables by
code point offsets into their word, each with samples at the aligner's
rate and a mean letter probability. The command places them on the
stream's samples, checks every locator against the document, and checks
the claim with World's `check_timed_lyrics` and `check_locators` before
proposing it.

**What the run records.** The run `used` the document, the mix, its stream
claim, and the notes claim when one is given; its method is the aligner's
id and version, and its parameters carry the digest of the aligner's files,
so an edited aligner is a new run rather than `unchanged`; its software is the command's, the stem entry's, and the
aligner's. Its parameters Artifact names the aligner with every setting of
its manifest (model, weights digest, language, syllabification rule, the
silence gate), the stem by bank key (ADR 0079), the document's scheme, the
carried-by rule, the confidence gate, and how samples are placed. The claim
pins `document`, `source`, `stream`, and the notes claim when some syllable
names it; `alignment.method` is `forced alignment`, without
`max_error_samples`; `confidence_scale` names the aligner's mean letter
probability, given on every line, word, and syllable.

**Carried by.** The notes claim given is the stem's voice: its `part` is
the stem's output (`vocals` for `stems/vocals`), never a bass line or the
mix's notes. A note carries the syllable sounding at its onset: from 0.1 s
before the syllable's start to 0.1 s before the next syllable's start in its
voice, at most 3 s after its own start. A syllable's voice is its line: the
next syllable is the next in its line, or for a line's last, the first of
the next line starting at or after its line ends, so a line overlapping it
(two voices at once) never shortens its windows. Two or more notes are a
melisma. The rule is the command's and is recorded in each run.

**A lost alignment proposes nothing.** Below a mean letter probability of
0.10 the command answers `nothing_proposed` with `code` `low_confidence`. A
syllable whose placed span is empty is dropped alone; its word keeps the
others. `--dry-run` aligns and checks the claim but proposes nothing.

### Contract changes of this amendment

1. `archive-extractor-request/1` ([ADR 0074](0074-extractor-contract.md)):
   a request may hold one member more, `document` (`path`, `digest`,
   `scheme`), which only an aligner is given. An extractor of the catalog
   never receives it, and a request without it is unchanged, so the
   version stays 1 (ADR 0074's note of 2026-11-27).
2. `enrich align-lyrics`: a new command (docs/boundaries.md).
3. `enrich/aligners/`: a directory of `archive-extractor/1` manifests that
   the catalog never loads.
4. No claim, run, or World contract changes: the claim is
   `archive.claim/timed_lyrics` version 1 as amended 2026-10-19.

### Consequences of this amendment

- `enrich propose`'s `timed-lyrics` proposer still refuses with `not_yet`:
  it reads the bank only, and alignment is not a bank feature.
- An aligner's run is repeated on every request, about 13 s per active
  minute; a rerun on unchanged inputs, settings, and aligner code is
  `unchanged` (INV-5).
- Lyric text crosses into the aligner's process as a scratch file on the
  operator's machine, never into the bank or the archive.
- `align-wav2vec2` is English only; another language is another aligner.
- No invariant changes.

### Left open by this amendment

- A document's own syllables (a MusicXML lyric's `<syllabic>`, a book's
  hyphens) are not read: plain text and LRC are split by the aligner's rule.
- Section labels or chord lines inside a plain-text lyric document are
  aligned as words; a document meant for alignment holds the sung words.
- `max_error_samples` still waits on word-level references on stems.

### Alternatives considered in this amendment

- **A bank extractor over `stems/vocals` with the document's digest as a
  parameter.** Its key would name the document, but the request still could
  not carry the words, `run all` would run it with no document, and its
  entries would hold derived lyric timings in a cache that is swept.
- **An enrich proposer.** Proposers never run a program and read the bank
  only (ADR 0079).
- **The aligner inside the archive's environment.** It needs PyTorch, which
  ADR 0074 keeps out.

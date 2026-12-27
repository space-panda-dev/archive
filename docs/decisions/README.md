# Decisions

These records explain why the architecture is the way it is. Each states a
decision, the reason it needed deciding, and the alternatives it rejected. The
rejected alternatives matter most: they stop the same question from being
reopened without new information.

The set was consolidated before the first release, so each record describes a
settled theme rather than one step of the discussion that produced it. The
earlier, step-by-step records remain in Git history.

To change a decision, add a new record that supersedes the old one and mark the
old one `Status: superseded by NNNN`; do not rewrite accepted records. Undecided
matters belong in [open-questions.md](../open-questions.md), not here.

## Find a record

`python3 scripts/decisions.py` (or `make decisions`) prints each record's
number, status and title. With a topic it prints the records whose title or
status has every word given, with the whole status:

    python3 scripts/decisions.py lead sheet
    make decisions Q='lead sheet'

There is no index to edit. A committed table conflicted in most merges,
because every branch added a row to it. So the title and the Status line must
say what a reader would search for: what was decided, and what it amends. An
amended record says so on its own Status line.

## When to write one

Write a record for a choice whose rejected alternative matters, so that nobody
reopens it unknowingly, and for every change to the architecture as
[AGENTS.md](../../AGENTS.md) defines it: the vocabulary, the invariants, the
state model, the boundaries, the specification, and where a concept's code
lives.

A new route or mechanism under an existing decision needs no record. Describe
it in the README of the part it belongs to, such as
[relay/README.md](../../relay/README.md), and cite the decision it follows.

## Number, title and status

Name the file `NNNN-topic.md` with the next free number, and start it with
`# NNNN. Title`. If another branch merges that number first, take the next one:
`make check` refuses two records with one number.

The Status line starts with one of three words:

- **accepted**: `Status: accepted (operator, by merging, DATE)`. A branch
  writes the status its record will have once merged. Say also whether it is
  built, and what it amends.
- **proposed**: still undecided, and still so after a merge. Only the operator
  can accept it. `make check` refuses a proposed record that says merging
  accepts it.
- **superseded by NNNN**.

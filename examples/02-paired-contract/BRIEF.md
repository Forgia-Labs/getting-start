# Brief: notes, a tiny local note store

This is a deliberately small, generic brief used by the example. All data is placeholder data.

## Goal

Keep short notes in a local file and list them.

## What it must do

- Add a note.
- List all notes, oldest first.

## Constraints

- No server, no network access.
- Runs on Linux and macOS.

## Out of scope

Sync, encryption, multiple users, and editing or deleting notes.

## What the example walks through

One feature, `FD-001`, with one task, `SDD-001`, written as paired contracts (JSON for
tools, Markdown for people), then approved, attempted, reviewed, accepted, finalized,
closed, archived and read back from the archive. Nothing implements the notes store:
the attempt report is a recorded claim with invented results.

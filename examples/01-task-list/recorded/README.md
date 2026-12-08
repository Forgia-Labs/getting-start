# Recorded files

These files are the **checked-in example artifacts** for `../BRIEF.md`. They were
authored for this example. They were not captured from a planning-model run in this
repository, and nothing here claims a model would reproduce them. They pass Forgia's
validation.

They were written for Forgia v0.8.0, in the layout that v0.9 calls *legacy*, and are
unchanged: the same files replay on v0.9.0.

`scripts/smoke-test.sh` sends these files, as input, to Forgia's real authoring
server in a temporary project. It proves that the server accepts them unchanged,
stores them and returns them exactly (architecture and context content, and the FD and
SDD bodies, are read back and compared with what was sent), that each revision the
server reports equals the sha256 of the file it wrote, that the server validates them,
and that the CLI (`forgia validate`, `forgia status`) validates and lists them.

- `.forgia/` holds only the authored artifacts: six architecture files, one bounded
  context, `FD-001` and `SDD-001`. The rest of the vault (constitution, templates,
  guardrails) is created by Forgia itself and is deliberately not checked in.
- The approval recorded in `FD-001` (`status: approved`, `reviewed: true`, the
  reviewer field) is a **synthetic example approval**. Nobody reviewed this FD. It
  exists only because Forgia requires an approved FD before it creates an SDD.
- Server-owned fields in `FD-001` and `SDD-001`: the `created:` date is stamped by
  Forgia when the file is created, so it differs when you replay and is not compared.
  The frontmatter layout is rendered by the server; the smoke test compares the
  server-rendered files with these files with the `created:` line ignored.

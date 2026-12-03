# How jiku flow uses Jiku

Jiku owns the requirement: who asked, priority, state, visibility, hours — and its specification
(scope, proposal and acceptance criteria). The repository owns the product. This guide says what
Claude reads and writes in Jiku, and what stays in people's hands. To install the CLI and link a
repository, see [Install and set up](install.md).

## The rules

- **Through the script only.** Skills never call the `jiku` CLI directly: `jflow.py` picks the
  instance's configuration, builds the payloads, honors dry-run and logs every write.
- **In your name.** The CLI uses your token; every write is marked as done by an agent.
- **Facts, not judgments.** Claude moves a requirement to **Desarrollo** when it creates its branch
  (or reopens it with your confirmation). Approving, prioritizing, merging, deploying and closing are
  people's: Claude never sets En cola, Revisión, Resuelto or Cancelado.
- **No code in Jiku.** What Claude writes is functional plus the key technical detail (data,
  interface, flows, architecture) — never files, functions or test names. The client may read it, so
  it is in the product language.
- **Internal comments.** Every comment Claude writes is internal.
- **Read before writing.** No requirement is created twice; a specification that changed in Jiku
  since Claude started drafting it is not overwritten.

## States

| State | Meaning in jiku flow | Who moves it |
|---|---|---|
| Análisis | The request arrived | People |
| Planificación | To specify, or specified and waiting for approval | People; the plan's requirements are born here |
| En cola | Approved, waiting for its turn | People |
| Desarrollo | Implementation, verification, MR and its human review, until the merge | Claude, when it creates the branch or reopens a requirement with your confirmation |
| Revisión | In production; making sure it works and is stable | People |
| Resuelto / Cancelado | Closed | People |

Each skill checks the state it expects; in another, it warns and asks, or says so in one line and goes
on when there is nothing to decide:

| Skill | Expects | Otherwise |
|---|---|---|
| `/jflow-spec` | Planificación | Warns and asks. Revisión or Resuelto: offers to reopen it. Cancelado: stops |
| `/jflow-product-scaffold` | Planificación or En cola | Warns and asks |
| `/jflow-build` | En cola | Desarrollo (a resumption or a reopening), Análisis or Planificación: goes on — the specification marked ready is what is built — and says it in one line. Revisión or Resuelto: warns that it is merged and asks. Cancelado: stops |
| `/jflow-fix` | Desarrollo | Goes on and moves it to Desarrollo when the work starts. Cancelado: stops |

## What Claude writes

| When | What |
|---|---|
| End of `/jflow-product-discover` | The **base product** requirement («0 · Base product», «0 · Producto base» in Spanish) and one requirement per part of the plan, numbered in build order, with a draft scope, proposal and criteria, in Planificación, public. You approve the list first |
| `/jflow-spec`, and Step 1 of `/jflow-product-scaffold` | Scope, proposal and acceptance criteria, after you review the draft. It does not change the state |
| `/jflow-spec` on a requirement in Revisión or Resuelto, if you confirm | Reopens it: Desarrollo |
| `/jflow-build`, `/jflow-fix`, `/jflow-product-scaffold` creating the branch | Desarrollo |
| Start of `/jflow-fix` | A **task** under the requirement, assigned to you |
| End of `/jflow-build`, when it decided observable behavior | The decided criteria appended to the specification, under «Decided in the implementation» |
| End of `/jflow-product-scaffold`, `/jflow-product-brownfield`, `/jflow-build`, `/jflow-fix` | An internal **comment**: what the product does now, the criteria met in business terms, what was decided and fixed on the way (a security fix named as such), what was left as a separate incidencia, the verification |
| `/jflow-product-brownfield` | The adoption requirement (if you did not pass one) and one **incidencia** per security bug. Everything else goes to the adoption report in the repository, not to Jiku |
| Things seen out of scope while working | See below |
| `/jflow-release` | A comment on every released requirement: the version it shipped in. A regression failure, as an incidencia |

## Draft or ready

The last line of a requirement's description says whether it can be built:

- «Specification: draft» («Especificación: borrador») — written by the plan, generated from the
  discovery and not yet reviewed against what is built.
- «Specification: ready ({date})» («Especificación: lista») — written when `/jflow-spec` (or
  `/jflow-product-scaffold` for the base) pushes the specification.

`/jflow-build` refuses anything but ready, and `/jflow-status` lists drafts apart. A requirement created
by hand has no line until it is specified.

## What is seen out of scope

While specifying, building or verifying, Claude sees things that do not belong to the requirement. It
sorts each one with a single question: **does fixing it need a choice between alternatives a person
cares about?**

- **No — fixed on the way** (`/jflow-build`, `/jflow-fix`): an error against what the definition
  clearly says, tests or test infrastructure (an intermittent test: its cause, never a retry), tooling,
  docs, traceability, a definition row out of date when the evidence shows which is right, a security
  problem with no policy choice. It is fixed in the same branch, in its own commit, with its test, and
  listed in the MR (with its kind) and in the Jiku comment of the requirement being worked on — a
  security fix named as such: what it exposed and that it no longer does. The verifier checks each one.
  It is not on the way, even with no choice, when one of three brakes holds: it needs a migration of
  stored data, it changes what an external integrator sees, or it is a requirement of its own. Nor a
  fix the verifier rejected twice.
- **Yes, or a brake holds — to Jiku**, only what needs you:

| Seen | Goes to |
|---|---|
| Something that needs your choice, or is too big for this requirement | One internal **incidencia per subject**, in Análisis, its description starting with «Needs your definition: …» or «Too big for #{id}: …», then what was seen, how it works today and the options with a recommendation. Never several subjects or kinds in one |
| A point you chose to «Leave it as a separate incidencia and continue» | Recorded at once, with its context; the requirement goes on without it and that point keeps working as today |
| Something postponed on purpose to another requirement | A comment on that requirement (or a new one if none covers it) |
| A problem of jiku flow or the environment; an idea or a refactor | Not Jiku: the final report |

If an open requirement already covers an item, it becomes a comment there. `/jflow-spec` records what
you leave out, and the bugs it notices, without asking again, and lists them in its review. Every item
is also listed in the MR and the Jiku comment. `/jflow-status` shows open incidencias with their
origin, and `/jflow-release` lists them before tagging.

## Dry-run

`writes: false` in `_jflow/project.yaml`, or `JFLOW_JIKU_DRY_RUN=1` for one run, makes every write print
what it would send instead of sending it. Useful to try things, but the specification lives in Jiku: a
full flow needs real writes (use a test project, ideally on a non-production instance). Every write,
sent or not, is also logged in the working folder (`python3 .claude/scripts/jflow.py workdir` prints
it).

## When Jiku fails

| Situation | What happens |
|---|---|
| CLI not installed, not logged in, or the instance's config file missing | Claude tells you how to log in (`jiku --config ~/.config/jiku/config.{instance}.yaml login`, `jiku doctor`). Steps that need to read the specification stop |
| Requirement not found, or from another project | The skill stops: wrong id, no access, or not this repository's |
| A write is refused | Claude reports the error and the exact command to retry, and continues |

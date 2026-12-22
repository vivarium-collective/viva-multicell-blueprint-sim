# Actor provenance audit — the "no own assumptions" invariant

**Status:** in progress · **Date:** 2026-12-22 · **Repo:** viva-multicell-blueprint-sim
**Branch:** `feat/actor-provenance-audit`

## Intent

The final executable composite must be a **pure function of the actors and how
they are composed** — nothing in it should be an assumption of its own. Today it
is not: `actors/compile.py` (docstring, lines 2-6) states that `domain`, field
definitions, `initial_state`, mechanics and `systemic_ode` are **preserved from
the environment**, while only `cell_types`, `adhesion`, kill/transition `rules`
and field couplings are **derived from the actors**. So biological dynamics ride
along from the environment blueprint (and a few are injected as compile-time
defaults) without tracing to any actor.

This feature makes the gap **visible and checkable** before we close it, by
classifying every piece of the compiled model by where it came from.

## The invariant

> The composite = C(actors, composition) is a total, pure function. Every emitted
> value traces to (a) an **actor** capability/field, (b) a **composition**/placement
> fact, or (c) a named **substrate** the backend installs. No compile step invents
> biology; a missing input is a diagnostic, not a silent default.

## Provenance taxonomy

Every section of the compiled blueprint is one of:

| class | meaning | counts as an assumption? |
|---|---|---|
| `actor` | derived from an actor's capability / field / adhesion | no |
| `composition` | `domain` + `initial_state` — the world the actors are placed under | no (this is "how they're composed") |
| `substrate` | the mechanics backend's form (the installed substrate) | no (irreducibly shared) |
| `environment` | biological dynamics **preserved from the env blueprint**, authored by no actor | **yes — the surface** |
| `compile_default` | values **injected by the compiler** (e.g. `DEFAULT_PRICE_ODE`, `_DEFAULT_POOL`) | **yes — the surface** |

The **assumption surface** = the `environment` + `compile_default` items. The model
is *pure* iff that surface is empty.

## What's on the surface today (measured against Sego)

- **Preserved rules**: `allee`, `recovery`, `resistance` (every rule whose type is
  not `kill`/`transition`; `compile.py:262`). The largest chunk.
- **Env-preserved fields**: a field with no `kind=field` actor keeps its env PDE.
- **Recruitment economics**: `systemic_ode` (preserved, or the injected
  `DEFAULT_PRICE_ODE`) + `_DEFAULT_POOL` pool geometry.

## This PR (stage 1)

`actors/provenance.py :: assumption_surface(actors, environment) -> AssumptionSurface`
— compiles the actors and classifies every section, exposing `.surface` and
`.is_pure`, plus `to_diagnostics()` in the compiler's diagnostic shape so the
Studio can show it. Pure analysis over the *blueprint* (no engine import), so it
stays on the import-light surface. Tests pin the Sego surface (allee/recovery/
resistance + systemic_ode) and that a minimal all-actor cast is pure.

## Decisions (2026-12-22)

- **Rule capture = faithful relocation.** allee/recovery become `becomes`
  (transition) capabilities carrying their *exact* `rate_expr` plus a `kind` tag;
  resistance becomes a new `senses` verb (a per-cell scalar from a field). Move the
  exact mechanisms onto actors — do not re-derive any biology.
- **Model globals (b_h, theta, a_rf) = shared composition constants.** The
  model-wide numeric constants the rate_exprs reference are declared once (like the
  domain) and tagged `composition`, not an assumption.

## Stages (priority)

1. **Preserved rules → capabilities.**
   - **2a (done):** allee/recovery → `becomes` + `kind` (compile authors the rule
     type; reverse round-trips it; provenance derives actor-ownership from the cast).
     Surface shrinks: on Sego, allee/recovery leave the surface; `resistance` remains.
   - **2b (done):** `senses` verb → the `resistance` derived scalar. Decided: **every
     cell senses it**; compile dedups the identical capabilities into one resistance
     rule, and two definitions of one scalar are a compile error (never a silent pick).
     Reverse gives every cell the `senses` capability; provenance derives it from the
     cast. After 2a+2b the Sego **rule** surface is empty — every rule (kill,
     transition, allee, recovery, resistance) derives from the actors.
2. **Recruitment economics (done).** The single shared `systemic_ode` is carried on
   the `recruited` capability as `price_ode` (the whole document: model_ref +
   coupling + params). Compile authors systemic_ode from it before the main loop (so
   the DEFAULT_PRICE_ODE injection is skipped); identical declarations dedup across
   the recruited cast and a genuine disagreement is a compile error. Reverse lifts the
   env's systemic_ode onto every recruited capability.

> **Milestone (2026-12-22).** With stages 1 + 2a + 2b + recruitment, the **Sego
> compiled model is fully pure** — `assumption_surface(...).is_pure` is `True`: every
> emitted value is `actor` (25), `composition` (domain, initial_state) or `substrate`
> (mechanics). Nothing is the model's own biological assumption. The remaining stages
> below harden the *general* guarantee (any env, any cast), not the Sego case.

3. **Silent invented-biology defaults → diagnostics (done).** The two values the
   compiler invented when a cast was under-specified now emit a warning (the value
   still applies, so nothing breaks, but it is visible/auditable — "a missing input
   is a diagnostic, not a silent default"): a **kill `to`** that falls back to `'D'`
   (the death target), and a **latent pool `count`** that falls back to 4 (the
   reserve size). Field `decay=0.0` is *not* flagged — the absence of a decays
   capability is correctly the absence of a mechanism (provided-mechanisms-only), not
   an invented one; `dt`/`substeps` are numerical/substrate (stage 5 below).
4. **Field without a field-actor → diagnostic (done).** A compiled field whose name
   no `kind=field` actor authors has its PDE preserved from the environment; compile
   now warns ("field 'x': no field-actor authors it; its PDE is preserved from the
   environment") so the last env-leakage path is visible in the normal pipeline, not
   only when the audit is run. (Reversing a blueprint lifts every field into a
   field-actor, so a round-tripped cast like Sego stays warning-free.) This closes the
   env-leakage story: rules, recruitment and fields all either derive from the cast or
   are surfaced.

5. **Substrate config made explicit (done).** `mechanics_mapping` is the declared
   substrate-config home, but it mixes two provenances. The audit now enumerates it
   key-by-key instead of reporting one opaque `substrate` blob: `const`/`rules_const`
   (the model globals the rate_exprs reference) are **composition** constants —
   completing the earlier "globals = shared composition constants" decision — while
   every backend knob (`tension_scale`, `mcs_per_update`, `mechanics_seed`, the
   type-mappings, …) is **substrate**. On Sego this moves the `const` globals from an
   opaque substrate blob into an explicit `mechanics_mapping/const` composition item;
   the model stays `is_pure`.
6. **Adhesion totality — checked, no gap (done, by inspection).** `_adhesion_rows`
   already covers **all 27 active cell-pair contact energies** on Sego (H/I/D/M/NK/CD8
   among themselves and with medium); the substrate invents no J for any interacting
   pair. The only unspecified pairs are the dormant latent reserves (off-lattice until
   recruited, legitimately no contact energy), so a totality *warning* would be pure
   false-positive noise and is deliberately not added.

Each stage shrinks the surface; the `assumption_surface` test is the regression gate.

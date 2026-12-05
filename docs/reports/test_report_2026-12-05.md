# Test Report — 2026-12-05 (0.16.0)

Scope: the fit check (`src/tools/skill_fit.py`, rules, `verify_build` `skill_fit`, `fit_marks` on
`passives_with_stat` and `modifiers_for`), workflow texts; CI workflow. Tier: new feature — unit, integration,
end-to-end on real data. Plans: `docs/plan_skill_fit.md`, `docs/plan_ci.md`.

## Execution summary

| Suite | Passed | Failed | Skipped |
|---|---|---|---|
| **Total (`uv run pytest`)** | **2,102** | 0 | 0 |

2,015 before. `uv run ruff check src tests`: no findings. `actionlint` on `.github/workflows/ci.yml`: no findings.
The CI itself has not run yet (it runs on GitHub after a push).

## Coverage

| File | Lines | Branches | Total |
|---|---|---|---|
| `src/tools/skill_fit.py` (new) | 223 stmts, 2 missed | 106, 3 partial | 98 % |
| `src/tools/build_tools.py` | 1,256 stmts, 12 missed | 504, 14 partial | 99 % |
| **All of `src/`** | 8,556 stmts, 272 missed | 3,110, 177 partial | **96 %** |

## New tests

| File | Tests | Covers |
|---|---|---|
| `tests/unit/test_skill_fit.py` | 77 | The rules file; reading a line (tags, weapons, types, defence, situational clauses, owners, conversions); damage types from tags, conversions, an attack's weapon, gear and passives, chained sources, sources needing their own type; verdicts for a bow skill, a physical attack with and without added elemental damage, weapons, minions, conversions, situational lines; a whole passive (fits, partly, other effects, priority); 36 lines of real 0.5.5 wording, one or more per review finding |
| `tests/integration/test_skill_fit_tools.py` | 10 | `verify_build` `skill_fit` with the first skill gem and with `main_skill`, gear adding a type and a weapon, a weapon adding nothing to a spell, a minion skill, no skill gem, a wrong main skill, `fit_marks` on passives and modifiers, a support as main skill, the three tools through the MCP server |

## End-to-end on real data

| Run | Result |
|---|---|
| Lightning Arrow with the feasibility test's seven passives | Careful Aim, Kite Runner, Electrifying Nature fit; Smash, Brutal, Potent Incantation, Raw Power to replace — the same split as Path of Building (4–9 % vs 0 % of the skill's damage) |
| Leap Slam with a ring adding lightning to attacks | Electrifying Nature fits through the ring; Careful Aim and Heavy Ammunition `partly` |
| Review reproductions | Spark with a two-handed mace's added fire: no fire, the modifier not for the skill; Galvanic Shards and Fragmentation Rounds use Crossbows only; Ice Strike Quarterstaves only |
| Every passive line, five skills | Leap Slam: 528 lines not for the skill, 326 of a type it does not deal, 119 cannot judge; Raise Zombie: 1,893 cannot judge (your own damage does not reach minions); a hand-read sample of 30 flagged lines for Leap Slam: all correct |

Failures fixed during the run: the gear weapon taking both the skill's requirement and the gear's
(the gear's now wins); a minion conversion checked against the player's types; 23 review findings (see
`code_review_2026-12-05.md`).

## First CI run (push of 0.16.0, run 47466096176)

| Job | Result |
|---|---|
| ruff | passed |
| pytest Linux, Python 3.12 / 3.10 | passed |
| pytest macOS, Python 3.12 | passed |
| pytest Windows, Python 3.12 | 5 failed, 2,097 passed |

The Windows failures: two from a real bug (the lock covered the bytes its own text was written to, so the file
could not be read while locked; fixed in the lock), three from tests assuming POSIX (an extensionless `uv`
script, a Homebrew symlink layout, permission bits; those parts skipped on Windows with the reason). The fix is
verified on Linux; on Windows it is verified by the next CI run.

Not tested: the fit check in a build asked through Claude Code or Codex.

# Code Review — 2026-12-05 (0.16.0, does a passive or modifier fit the main skill)

Reviewer: an independent `reviewer` agent, then fixes by the main session. Plan: `docs/plan_skill_fit.md`.

## Scope

New: `src/tools/skill_fit.py`, `src/catalog/skill_fit.json`, `tests/unit/test_skill_fit.py`,
`tests/integration/test_skill_fit_tools.py`. Changed: `src/tools/build_tools.py` (`verify_build` →
`skill_fit`, `fit_marks`), `src/tools/mcp_server.py` (`main_skill` on three tools), `src/tools/build_workflow.py`,
`skills/poe2-advisor/SKILL.md`, docs. Also in this release: CI (`.github/workflows/ci.yml`) and two sections of
`.claude/CLAUDE.md`.

## Quality assessment

- **Design:** the facts (tags, weapon requirements, conversions, stat and modifier text) come from the data;
  the rules that read them are ours and live in one JSON file, each block with its reason. The review showed
  the first rules were too eager to say "replace": four High findings each produced wrong verdicts on real
  data. The fixed version leans to `cannot_judge` whenever the data cannot decide.
- **Security:** no network, no file writes, no stdout; user text is never compiled into a regex (the rules
  are fixed patterns). No secrets in the new files or the CI workflow. `bandit` was not available to the
  reviewer; `pip-audit` was not rerun (no new dependency).
- **Performance:** judging every passive line in the tree for one skill takes well under a second.

## Findings

| # | Severity | Finding | Resolution |
|---|---|---|---|
| 1 | High | "X% of Physical Damage Converted to Cold Damage" was not read as a conversion, so these passives and the bonuses they enable were flagged | `converted to (type)` and `of (type) damage converted` read as sources; tested on the real wording |
| 2 | High | "Attack and Cast Speed" needed both tags, so it never fitted anything | Tag phrases with any-of: Attack or Spell; "Elemental Skills" any of Fire, Cold, Lightning |
| 3 | High | Modifier facts name the page slug ("Two_Hand_Maces"), the rules the label, so gear weapons were ignored and weapon-added damage fed spells | `_class_label` turns slugs into labels before every weapon check; checked on real data (Spark with a mace's added fire no longer gets fire) |
| 4 | High | Weapon requirements matched as substrings ("bows" in "crossbows", "staves" in "quarterstaves") | Whole names (singular allowed: "Two Hand Sword") |
| 5 | High | A minion skill got every line that raises your own damage | Any skill with the Minion tag: lines not for minions are `cannot_judge` |
| 6 | Medium | Situational cuts removed requirements ("with Maces", "to your next Melee Attack") or the whole line (a clause at the start) | A clause at the start is not cut; weapons and "next … attack" inside the clause still count |
| 7 | Medium | Damage words only in the condition made a line offensive | The offensive test runs on the line without its clause |
| 8 | Medium | Defence read as damage ("Hits against you", damage reduction, maximum resistances, prevented, accuracy penalty) | Added to the defensive patterns |
| 9 | Medium | False or unconditional sources (thorns, "Attacks gain …" for a spell, situational sources, unlinked supports) | Sources pass the not-judged, tag and owner checks; situational sources are labelled "(only …)"; a note says supports count whether linked or not |
| 10 | Low | "added Cold damage" and "Extra Damage of all Elements" not read as sources | Read |
| 11 | Medium | Penalties ("reduced Spell Damage") reported as fitting; a plain fit lost its situational flag | `penalty` verdict; a penalty the skill does not get is `not_damage`, never "replace"; situational and penalty lines are kept in the output |
| 12 | Medium | A passive with a `cannot_judge` line could still be "replace" | `cannot_judge` wins over the flags; the flagged lines go to `partly` |
| 13 | Medium | "Level of all Cold Skills" judged on damage dealt, not the tag | Read as a tag requirement |
| 14 | Medium | Owners matched anywhere ("Companion Damage also apply to you") | "apply to you" is not owned; enemy accuracy lines are defence |
| 15 | Low | Fully converted skills kept physical bonuses as fitting | Physical lines are `cannot_judge` for a skill that converts 100 % of its physical damage |
| 16 | Low | The skill's description counted as a source (Flame Wall's lightning for other projectiles) | Only the skill's `extra_properties` |
| 17 | Low | Plan and code disagreed (gear by text only; accuracy as Attack; unknown lines) | Plan addendum records the choices |
| 18 | Low | `without_page` nodes got no `fit` | Marked |
| 19 | Low | Dead `or main` | Removed |
| 20 | Low | Rules cache without a lock | Kept: a double load of fixed rules is harmless |
| 21 | Low | "with this Weapon" lines fitted spells | Read as Attack |
| 22 | Low | Enemy debuffs ("Enemies you Mark take increased Damage") were defence | `cannot_judge`: they depend on another effect |
| 23 | Low | A utility gem as main skill gave empty results | `warning` when the main skill has no Attack, Spell or Minion tag and no damage type |

## Test-quality audit

The reviewer's main point: synthetic lines hid the real wording. 36 real lines from the 0.5.5 tree and
modifiers now sit in `test_real_wording`, one or more per finding, with expected verdicts for a bow, a crossbow,
a quarterstaff, a mace slam, a spell, a minion skill and a fully converted skill. A sample of 30 lines flagged
for Leap Slam on real data was read by hand after the fixes: all correct. Still not covered by tests: the
slug-to-label path on a real two-handed mace page (synthetic item pages only have Bows; checked by hand on real
data), meta skills as main skill.

## Verdict

**Approved with Notes** after the fixes (the review's verdict was Needs Revision). Note: the rules read wording;
new wording in 1.0 can fall outside them, which shows up as `cannot_judge` or a wrong verdict until a rule is added.

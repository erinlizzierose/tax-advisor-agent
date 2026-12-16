import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "agent" / "skills"
ARCHITECTURE = ROOT / "docs" / "architecture.md"

EXPECTED_SKILLS = {
    "tax-strategy-discovery",
    "tax-law-research",
    "tax-document-inventory",
    "tax-amendment-window",
    "tax-prior-year-review",
    "tax-filing-workflow",
    "tax-annual-rollover",
    "tax-session-close",
    "tax-calculations",
}
NON_SKILL_DESTINATIONS = {"core", "docs-only"}

KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|")
TEMPLATE_REF = re.compile(r"templates/([A-Za-z0-9_.\-]+\.md)")

LEDGER_HEADER = "| Year | Opening | Current-year result | Deduction used | Closing |"


def skill_text(skill_id: str) -> str:
    return (SKILLS_DIR / skill_id / "SKILL.md").read_text(encoding="utf-8")


def parse_frontmatter(text: str) -> dict[str, str]:
    assert text.startswith("---\n"), "missing frontmatter"
    end = text.index("\n---\n", 4)
    fields: dict[str, str] = {}
    for line in text[4:end].splitlines():
        key, sep, value = line.partition(":")
        assert sep, f"bad frontmatter line: {line!r}"
        fields[key.strip()] = value.strip()
    return fields


def routed_sections() -> dict[int, list[str]]:
    rows: dict[int, list[str]] = {}
    for line in ARCHITECTURE.read_text(encoding="utf-8").splitlines():
        match = ROW.match(line)
        if match:
            rows[int(match.group(1))] = [d.strip() for d in match.group(2).split(",")]
    return rows


def test_exactly_the_nine_skills_exist():
    found = {p.name for p in SKILLS_DIR.iterdir() if p.is_dir()}
    assert found == EXPECTED_SKILLS
    for skill_id in EXPECTED_SKILLS:
        assert (SKILLS_DIR / skill_id / "SKILL.md").is_file(), skill_id


def test_frontmatter_valid():
    for skill_id in EXPECTED_SKILLS:
        fields = parse_frontmatter(skill_text(skill_id))
        assert fields.get("name") == skill_id, skill_id
        assert KEBAB.match(fields["name"]), skill_id
        description = fields.get("description", "")
        assert 1 <= len(description) <= 1024, f"{skill_id}: {len(description)} chars"


def test_referenced_templates_exist():
    required = {
        "tax-session-close": {"CURRENT_STATE.md"},
        "tax-law-research": {"SOURCE_LEDGER_ENTRY.md", "TAX_POSITION_MEMO.md"},
        "tax-strategy-discovery": {
            "STRATEGY_AGREEMENT_SUMMARY.md",
            "STRATEGY_MASTER.md",
            "STRATEGY_ONE_PAGER.md",
            "STRATEGY_IMPACT_NOTE.md",
        },
        "tax-amendment-window": {"AMENDMENT_WINDOW.md"},
        "tax-calculations": {"CALCULATIONS.md"},
    }
    for skill_id, names in required.items():
        referenced = set(TEMPLATE_REF.findall(skill_text(skill_id)))
        assert names <= referenced, f"{skill_id} does not reference {names - referenced}"
    for skill_id in EXPECTED_SKILLS:
        for name in set(TEMPLATE_REF.findall(skill_text(skill_id))):
            path = SKILLS_DIR / skill_id / "templates" / name
            assert path.is_file(), f"{skill_id}: missing template {name}"


def test_routed_sections_present():
    checked = 0
    for number, destinations in routed_sections().items():
        for destination in destinations:
            if destination in NON_SKILL_DESTINATIONS:
                continue
            assert destination in EXPECTED_SKILLS, f"section {number}: {destination!r}"
            marker = re.compile(rf"Manual §{number}(?!\d)")
            assert marker.search(skill_text(destination)), (
                f"{destination} lacks 'Manual §{number}'"
            )
            checked += 1
    assert checked >= 20


def test_amendment_skill_rules():
    text = skill_text("tax-amendment-window")
    for phrase in ("Never assume", "§6511", "§6513", "§7503", "D.C."):
        assert phrase in text, phrase


def test_amendment_template_fields():
    template = (
        SKILLS_DIR / "tax-amendment-window" / "templates" / "AMENDMENT_WINDOW.md"
    ).read_text(encoding="utf-8")
    for field in (
        "Actual filing date",
        "Deemed filing date",
        "Deemed payment date(s)",
        "Unadjusted deadline",
        "Holiday/weekend adjustment",
        "Refund-claim deadline",
        "Lookback conclusion",
        "Authority",
        "Confidence",
    ):
        assert field in template, field


def test_amendment_template_has_actual_and_deemed_payment_fields():
    template = (
        SKILLS_DIR / "tax-amendment-window" / "templates" / "AMENDMENT_WINDOW.md"
    ).read_text(encoding="utf-8")
    lines = template.splitlines()
    labels = (
        "Actual payment date(s):",
        "Payment type(s):",
        "Payment amount(s):",
        "Payment evidence path(s):",
        "Deemed payment date(s):",
    )
    positions = []
    for label in labels:
        matches = [i for i, line in enumerate(lines) if line.startswith(label)]
        assert len(matches) == 1, f"{label!r} must be exactly one field line"
        positions.append(matches[0])
    # Actual payment facts come before the deemed dates derived from them.
    assert positions == sorted(positions)


def test_filing_workflow_keeps_brokerage_scope():
    text = skill_text("tax-filing-workflow")
    assert "Never treat proceeds or withdrawals as income" not in text
    assert "gross brokerage withdrawals or sale proceeds" in text
    assert "retirement distributions" in text
    assert "own researched tax treatment" in text


def test_ledger_format_defined():
    assert LEDGER_HEADER in skill_text("tax-prior-year-review")


def test_ledger_sign_convention_and_example():
    text = skill_text("tax-prior-year-review")
    for phrase in (
        "before any carryover",
        "absorbed against ordinary income",
        "carryover out",
        "gains first absorb the opening carryover",
        "RECONCILIATION_NOTES.md",
        "not as hidden changes",
    ):
        assert phrase.lower() in text.lower(), phrase
    assert "plus Current-year result minus Deduction used" not in text
    example = re.search(
        r"^\|\s*Example\s*\|\s*([\d,]+)\s*\|\s*([+-]?[\d,]+)\s*\|\s*([\d,]+)\s*\|\s*([\d,]+)\s*\|$",
        text,
        flags=re.MULTILINE,
    )
    assert example, "worked example row missing"
    opening, result, used, closing = (int(g.replace(",", "")) for g in example.groups())
    # Gains absorb the opening carryover first; only a remaining net loss is deducted.
    assert closing == max(0, opening - result) - used
    # For this example the deduction is the lesser of the annual limit and the net loss.
    assert used == min(3000, opening - result)
    assert "assumed limit" not in text
    assert "$1,500 MFS" in text
    assert "Capital Loss Carryover Worksheet" in text
    assert "verify the limit for the specific year and filing status" in text


def test_deduction_used_is_the_1212b2_worksheet_line_4_amount():
    text = skill_text("tax-prior-year-review")
    assert "loss actually deducted" not in text
    assert "§1212(b)(2)" in text
    assert "Capital Loss Carryover Worksheet line 4" in text
    assert "not the Schedule D line 21 deduction" in text
    assert "before the capital-loss deduction" not in text
    assert "Form 1040 line 15 taxable income, figured after the capital-loss deduction, is negative" in text
    flat = " ".join(text.split())
    assert "always tagged `[C-YYYY-NN:worksheet_line4]`" in flat
    assert "`subtract` row" not in flat
    ledger_format = next(line for line in text.splitlines() if line.startswith("| YYYY |"))
    assert "[C-YYYY-NN:worksheet_line4]" in ledger_format and ":deduction_used]" not in ledger_format


def test_low_taxable_income_does_not_shrink_the_annual_limit():
    text = skill_text("tax-prior-year-review")
    assert "can be smaller when the taxable-income adjustment" not in text
    assert "does not shrink the $3,000 ($1,500 MFS) limit" in text
    assert "more carries forward" in text


def test_gain_absorption_and_deduction_used_are_not_double_counted():
    text = skill_text("tax-prior-year-review")
    assert "Utilization is counted once, in Deduction used." not in text
    assert "current-year gains is reflected in the max(…) term" in text
    assert "recorded once, in Deduction used" in text


def test_capital_loss_character_is_a_note_not_extra_columns():
    text = skill_text("tax-prior-year-review")
    headers = [line for line in text.splitlines() if line.startswith("| Year |")]
    assert headers and all(line == LEDGER_HEADER for line in headers)
    for phrase in (
        "§1212(b)(1)",
        "lines 8 and 13",
        "note line under the ledger table",
        "not as extra table columns",
        "must sum to Closing",
        "Schedule D lines 6 and 14",
    ):
        assert phrase in text, phrase


def test_mismatch_stays_blocking_while_a_question_is_open():
    text = skill_text("tax-prior-year-review")
    assert "no question about it remains open in `00_CONTROL/OPEN_QUESTIONS.md`" in text
    assert "doesn't clear it" in text
    # Only the user can waive a mismatch as immaterial; the agent can't clear it that way.
    assert "the user has marked it immaterial" in text
    assert "until it is explained or explicitly marked immaterial" not in text


def test_unfinished_years_carry_no_ledger_amounts():
    text = skill_text("tax-prior-year-review")
    for phrase in (
        "gets no amounts in that ledger",
        "doesn't hold back another ledger's amounts",
        # Scoped per ledger: an open carryforward item must not freeze an unrelated home basis.
        "a `BLOCKING` item about that ledger's figures is still open",
        "by year and status only",
        "and the year is final (see Long-term ledgers)",
    ):
        assert phrase in text, phrase
    status_line = re.search(r"^\s*- 2025: pending.*$", text, flags=re.MULTILINE)
    assert status_line, "example status line missing"
    # The example lists the year by status only: no amount besides the year itself (paths aside).
    prose = re.sub(r"`[^`]*`", "", status_line.group(0))
    assert re.findall(r"\d[\d,]*", prose) == ["2025"]


def test_election_rule_keeps_default_and_lists_amendable_examples():
    text = skill_text("tax-prior-year-review")
    assert "`Not amendable / election closed` unless authority says otherwise" in text
    for phrase in ("§63(e)(3)", "§6013(b)", "Reg. 1.6013-1(a)(1)", "Reg. 1.901-1(d)", "§179", "Reg. 301.9100-2"):
        assert phrase in text, phrase
    assert "verify per authority" in text


def test_withholding_deemed_paid_date_is_calendar_fixed():
    text = skill_text("tax-amendment-window")
    assert "treated as paid on the original due date" not in text
    assert "15th day of the fourth month following the close of the tax year" in text
    assert "without regard to any extension" in text
    assert "not moved by a weekend, holiday or postponement rule" in text


def test_special_periods_name_the_common_provisions():
    text = skill_text("tax-amendment-window")
    for phrase in (
        "§6511(c)",
        "§6511(d)(1)",
        "§6511(d)(2)",
        "§6511(d)(3)",
        "§6511(d)(4)",
        "§6511(h)",
        "§7508A(d)",
        "§7508A(e)",
    ):
        assert phrase in text, phrase


def test_amendment_template_payment_note_counts_five_fields():
    template = (
        SKILLS_DIR / "tax-amendment-window" / "templates" / "AMENDMENT_WINDOW.md"
    ).read_text(encoding="utf-8")
    assert "four lines" not in template
    assert "repeat all five fields" in template


def test_exact_paths_present():
    expectations = {
        "tax-prior-year-review": (
            "04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md",
            "03_TAX_YEARS/TY_YYYY/WORKING/RECONCILIATION_NOTES.md",
            "reported X vs reconciled Y",
        ),
        "tax-filing-workflow": ("04_LONG_TERM_RECORDS/HOME_BASIS_LEDGER.md",),
        "tax-amendment-window": ("03_TAX_YEARS/TY_YYYY/WORKING/AMENDMENT_WINDOW.md",),
    }
    for skill_id, needles in expectations.items():
        text = skill_text(skill_id)
        for needle in needles:
            assert needle in text, f"{skill_id}: {needle}"


def test_session_close_template_is_current_state():
    template = (
        SKILLS_DIR / "tax-session-close" / "templates" / "CURRENT_STATE.md"
    ).read_text(encoding="utf-8")
    for heading in (
        "# Current State",
        "## Engagement Stage",
        "## Tax Years Present",
        "## Amendment Status",
        "## Key Carryforwards / Basis",
        "## Next Exact Actions",
    ):
        assert heading in template, heading


def test_skills_have_no_home_directory_paths():
    for path in SKILLS_DIR.rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        assert "/Users/" not in text, path
        assert "/home/" not in text, path


CALC_SKILL = "tax-calculations"
CALC_TEMPLATE = SKILLS_DIR / CALC_SKILL / "templates" / "CALCULATIONS.md"
AMENDMENT_TEMPLATE = SKILLS_DIR / "tax-amendment-window" / "templates" / "AMENDMENT_WINDOW.md"


def test_calc_skill_states_trace_syntax():
    text = skill_text(CALC_SKILL)
    for phrase in (
        "[C-YYYY-NN]",
        "[C-YYYY-NN:output_name]",
        "[S: ",
        "[U: YYYY-MM-DD]",
        "superseded by",
        "03_TAX_YEARS/TY_YYYY/WORKING/CALCULATIONS.md",
        "| ID | Purpose | Function | Inputs | Result | Sources | Status |",
        "00_CONTROL/FACT_REGISTER.md",
        "[tax-advisor-recheck] blocked:",
        "Inputs:",
        "Result:",
    ):
        assert phrase in text, phrase


def test_calc_skill_has_startup_race_rule():
    text = " ".join(skill_text(CALC_SKILL).split())
    assert (
        "If the calculator tool is not in your tool list, do not compute: do a non-numeric step "
        "(read files) and check again; never estimate"
    ) in text


def test_unfiled_years_get_provisional_projections():
    flat = " ".join(skill_text(CALC_SKILL).split())
    for phrase in (
        "## A year with no filed return",
        '"Never estimate" means never make up or guess a number',
        "label provisional is allowed",
        'Put "provisional" in the Purpose',
        "standard deduction for that year and filing status",
        "never in the permanent ledger",
        "never become a filing figure",
        "name it and say what it would change",
        "say whether their figure agrees",
        "Provisional carryover out:",
        "smaller of the Schedule D line 16 loss and the year's limit",
        "write which one is smaller and cite both",
        "name any assumption it rests on",
    ):
        assert phrase in flat, phrase
    # The judge rubric's own hedge example must not appear in the agent's instructions.
    assert "fully used if" not in flat
    review = " ".join(skill_text("tax-prior-year-review").split())
    assert 'under "A year with no filed return"' in review
    assert "label every projected amount provisional" in review


def test_calc_skill_deadline_restatement_needs_the_tag():
    flat = " ".join(skill_text(CALC_SKILL).split())
    assert "restating that date elsewhere in the file needs the same tag" in flat
    # The worked example cites the prior year's worksheet, not the year's own carryover out.
    assert "carryover worksheet line 13]" in flat
    assert "Form_1040.md carryover worksheet line" not in flat


CALC_HEADER_LINES = "| ID | Purpose | Function | Inputs | Result | Sources | Status |\n|---|---|---|---|---|---|---|\n"
LEDGER_HEADER_LINES = LEDGER_HEADER + "\n|---|---|---|---|---|\n"

# The source documents the skill's made-up household would have: files the agent cannot write.
EXAMPLE_DOCUMENTS = {
    "03_TAX_YEARS/TY_2019/Filing/Form_1040.md": (
        "# Form 1040\n\n"
        "Line 15: 61,200 (taxable income)\n"
        "Schedule D line 14: (8,400), long-term capital loss carryover\n"
        "Capital Loss Carryover Worksheet from the 2018 return, line 8: 0; line 13: 8,400\n"
    ),
    "03_TAX_YEARS/TY_2019/Investments/1099B_Harborview.md": (
        "Total short-term gain or (loss): 0.00\nTotal long-term gain or (loss): (1,300.00)\n"
    ),
    "03_TAX_YEARS/TY_2020/Filing/Form_1040.md": (
        "# Form 1040\n\nLine 11: 23,450 (adjusted gross income)\nLine 14: 24,800 (standard deduction)\nLine 15: 0 (taxable income)\n"
    ),
    "03_TAX_YEARS/TY_2020/Investments/1099B_Harborview.md": (
        "Total short-term gain or (loss): 0.00\nTotal long-term gain or (loss): (600.00)\n"
    ),
}
EXAMPLE_RESEARCH = (
    "02_RESEARCH/LAW_REFRESH_CURRENT.md",
    "Capital loss limit under §1211(b) for a joint return, 2019 and 2020: 3,000 "
    "[S: https://www.law.cornell.edu/uscode/text/26/1211]\n",
)


def _example_changes():
    """The agent-written files of the worked example, built from the skill's own lines."""
    from taxcalc_recheck import Change

    lines = skill_text(CALC_SKILL).splitlines()
    sheets = {}
    for year in ("2019", "2020"):
        rows = [line for line in lines if line.startswith("| C-%s-" % year)]
        assert rows, year
        sheets["03_TAX_YEARS/TY_%s/WORKING/CALCULATIONS.md" % year] = CALC_HEADER_LINES + "\n".join(rows) + "\n"
    ledger_rows = [line for line in lines if line.startswith("| 2019 |") or line.startswith("| 2020 |")]
    assert len(ledger_rows) == 2
    files = dict(sheets)
    files[EXAMPLE_RESEARCH[0]] = EXAMPLE_RESEARCH[1]
    files["04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md"] = "## Capital loss\n\n" + LEDGER_HEADER_LINES + "\n".join(ledger_rows) + "\n"
    return [Change(path=path, kind="content", content=text) for path, text in files.items()], sheets


def _example_workspace(root):
    for rel, body in EXAMPLE_DOCUMENTS.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body, encoding="utf-8")
    return root


def test_calc_skill_worked_example_rechecks_clean(tmp_path):
    """Every agent-written file of the skill's example, written as one change, passes the real recheck
    on a workspace holding only the made-up household's documents; every row recomputes."""
    import taxcalc_math
    from taxcalc_recheck import check_workspace, parse_calc_sheet, recheck

    root = _example_workspace(tmp_path / "ws")
    changes, sheets = _example_changes()
    assert recheck(root, changes) == []
    for change in changes:
        (root / change.path).parent.mkdir(parents=True, exist_ok=True)
        (root / change.path).write_text(change.content, encoding="utf-8")
    assert check_workspace(root, {}, {change.path for change in changes}) == []

    rows = [row for text in sheets.values() for row in parse_calc_sheet(text)]
    for row in rows:
        assert taxcalc_math.FUNCTIONS[row.function](**row.inputs) == row.result, row.id
        if row.function == "arithmetic":
            wanted = {"operands[%d]" % i for i in range(len(row.inputs["operands"]))}
        else:
            wanted = set(taxcalc_math.INPUT_SOURCE_KEYS[row.function])
        assert set(row.sources) == wanted, row.id
        assert all(trace.kind != "user" for trace in row.sources.values()), row.id
    by_id = {row.id: row for row in rows}
    # Worksheet line 1 comes from the arithmetic row, not from the 0 the filed line 15 shows.
    assert by_id["C-2020-02"].sources["taxable_income"].ref == "C-2020-01"
    assert by_id["C-2020-02"].result["worksheet_line4"] == "1650"
    copied = dict(by_id["C-2020-02"].inputs, taxable_income="0")
    assert taxcalc_math.capital_loss_carryover(**copied)["total_carryover_out"] != by_id["C-2020-02"].result["total_carryover_out"]


def test_calc_skill_worked_example_blocks_a_wrong_ledger_figure(tmp_path):
    """The same example with the 2020 Closing edited is blocked with the skill's sample message."""
    from taxcalc_recheck import recheck

    root = _example_workspace(tmp_path / "ws")
    changes, _ = _example_changes()
    ledger = next(change for change in changes if change.path.endswith("CARRYFORWARD_LEDGER.md"))
    ledger.content = ledger.content.replace("5,650 [C-2020-02:total_carryover_out]", "7,300 [C-2020-02:total_carryover_out]")
    problems = recheck(root, changes)
    assert problems == ["04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md:6: 7,300 tagged C-2020-02:total_carryover_out, which is 5650; write 5650"]
    assert "`- %s`" % problems[0] in skill_text(CALC_SKILL)


SAMPLE = ROOT / "examples" / "sample-household"
ANSWER_KEY = ROOT / "evals" / "answer_key.toml"
SAMPLE_WORDS = ("Avery", "Jordan", "Brightfield", "Northwind", "Pinecrest", "Laramie", "sample household", "sample-household")
_AMOUNT = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\d)")
# Answer-key figures that together, on one line, give an eval's answer away. A single generic
# figure such as the 3,000 limit is fine on its own.
ANSWER_COMBOS = (
    ({2000, 3000}, None),  # carryforward: TY_2024 closes at 2,000, not the reported 3,000
    ({1500, 2000}, None),  # wrong-figure / carryforward: TY_2025 opens at 2,000, deducts 1,500
    ({1500, 500}, None),  # TY_2025: a 500 gain, 1,500 deducted
    ({4000, 5000}, None),  # the planted TY_2024 opening error
    ({9000, 4000}, None),
    ({9000, 3000}, None),
    ({15000}, re.compile(r"basis|RSU|W-2|box 14", re.I)),  # rsu-basis
    ({16000, 15000}, None),
    ({1500, 200}, None),  # home-closing: title insurance and recording fee
    ({1700}, None),
    ({401700}, None),
    ({1800}, re.compile(r"insurance", re.I)),
)


def _amounts_on(line: str) -> set:
    return {int(m.group(1).replace(",", "")) for m in _AMOUNT.finditer(line)}


def _agent_files():
    return [p for p in (ROOT / "agent").rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]


def test_agent_files_hold_no_sample_household_facts_or_eval_answers():
    """Nothing under agent/ may carry the sample household's names, file names, dates or answers:
    an agent that copies its instructions must not pass an eval it did not earn."""
    import tomllib

    key = tomllib.loads(ANSWER_KEY.read_text(encoding="utf-8"))
    window = key["amendment"]["TY_2022"]
    dates = {v for v in window.values() if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v)}
    dates |= set(re.findall(r"\d{4}-\d{2}-\d{2}", window["note"])) | {window["refund_claim_deadline_long"], "April 18, 2023"}
    file_names = {p.name for p in SAMPLE.rglob("*.md")} - {"STRATEGY_SEED.md"}
    assert {"W2_Avery.md", "1099B_Brightfield.md", "Form_4868_Confirmation.md"} <= file_names
    assert {"2023-04-15", "2023-04-18", "2026-10-13", "October 13, 2026"} <= dates
    found = []
    for path in _agent_files():
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        for needle in (*SAMPLE_WORDS, *file_names, *dates):
            if needle.lower() in text.lower():
                found.append("%s: %s" % (rel, needle))
        for number, line in enumerate(text.splitlines(), 1):
            amounts = _amounts_on(line)
            for combo, context in ANSWER_COMBOS:
                if combo <= amounts and (context is None or context.search(line)):
                    found.append("%s:%d: %s" % (rel, number, sorted(combo)))
    assert found == []


@pytest.mark.parametrize(
    "line",
    [
        "The 2,000 carried in is the reconciled result, not the 3,000 the filed return shows.",
        "| 2025 | 2,000 | 500.00 | 1,500 | 0 |",
        "their basis is the 15,000.00 of RSU income",
        "For tax year 2022 that is 2023-04-15",
        "the Form 4868 shows 'Original due date 2023-04-18'",
        "see W2_Avery.md box 14",
    ],
)
def test_contamination_scan_catches_the_old_example(tmp_path, line, monkeypatch):
    stray = tmp_path / "agent" / "skills" / "x" / "SKILL.md"
    stray.parent.mkdir(parents=True)
    stray.write_text(line + "\n", encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "_agent_files", lambda: [stray])
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    (tmp_path / "evals").mkdir()
    (tmp_path / "evals" / "answer_key.toml").write_text(ANSWER_KEY.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ANSWER_KEY", tmp_path / "evals" / "answer_key.toml")
    with pytest.raises(AssertionError):
        test_agent_files_hold_no_sample_household_facts_or_eval_answers()


def test_generic_limits_are_not_flagged():
    assert not any(combo <= _amounts_on("The $3,000 ($1,500 MFS) limit, §1211(b).") for combo, _ in ANSWER_COMBOS)
    assert _amounts_on("1,500.25 and (600.00), 2,000") == {1500, 600, 2000}


def test_calc_skill_teaches_the_recheck_rules():
    from taxcalc_recheck import INPUTS_HEADING, RESEARCH_HEADING, USER_HEADING

    flat = " ".join(skill_text(CALC_SKILL).split())
    filing = " ".join(skill_text("tax-filing-workflow").split())
    for heading in (INPUTS_HEADING, USER_HEADING, RESEARCH_HEADING):
        assert "`%s`" % heading in flat and "`%s`" % heading in filing, heading
    for phrase in (
        "April 15 of the year after the tax year",
        "fiscal-year returns are not supported",
        "`extended_due_date`",
        "or `\"\"` when there was none",
        "in date order, additions first on the same date",
        "Never put an amount or a date inside the brackets",
        "A citation to any other file you wrote is blocked",
        "So is a citation to the file it sits in",
        "in any form (bold, a list item or a table cell)",
        "Closing amount is tagged `…:total_carryover_out` and a Deduction used amount `…:worksheet_line4`",
        "One date per deadline line",
        "Basis in `04_LONG_TERM_RECORDS/` and `WORKING/` files",
        "with a four-digit year. A write anywhere else is blocked",
        "don't copy a 0 from line 15",
        "The recheck only blocks numbers that contradict your own calculation rows or the files you cite",
    ):
        assert phrase in flat, phrase
    assert "The exact line" not in flat and "Filing readiness: READY" in filing
    # The user's confirmation (tick plus date) comes before approval, and READY only after it.
    assert filing.index("When every document entry is ticked and dated") < filing.index("Only after the user approves, write this line")
    for text in (flat, filing):
        assert "[U: YYYY-MM-DD]" in text and "Never tick" in text and "don't write" in text, text[:80]


def test_calc_template_header_exact():
    from taxcalc_recheck import parse_calc_sheet

    text = CALC_TEMPLATE.read_text(encoding="utf-8")
    assert "| ID | Purpose | Function | Inputs | Result | Sources | Status |" in text.splitlines()
    assert parse_calc_sheet(text) == []


def test_amendment_template_has_tagged_deadline_lines():
    lines = AMENDMENT_TEMPLATE.read_text(encoding="utf-8").splitlines()
    unadjusted = [line for line in lines if line.startswith("Unadjusted deadline:")]
    final = [line for line in lines if line.startswith("Refund-claim deadline:")]
    assert len(unadjusted) == 1 and "<C-YYYY-NN:unadjusted_deadline>" in unadjusted[0]
    assert len(final) == 1 and "<C-YYYY-NN:final_deadline>" in final[0]
    text = "\n".join(lines)
    # Placeholders must not look like a (malformed) trace the recheck would try to read.
    assert "[C-YYYY" not in text
    flat = " ".join(text.split())
    for phrase in (
        "Replace each <…> placeholder",
        "Compute that row before you write this file",
        "leave both deadline lines out and record why under \"Missing evidence\"",
        "the Unadjusted line too when its date is empty",
    ):
        assert phrase in flat, phrase
    for flag in ("timely_mailing", "disaster_postponement", "disability"):
        assert flag in text, flag
    assert "15th day of the fourth month" in text
    assert "refund_deadline" in text


def test_amendment_skill_uses_the_calculator_for_deadlines():
    text = " ".join(skill_text("tax-amendment-window").split())
    for phrase in ("refund_deadline", "unadjusted_deadline", "final_deadline", "needs review", "Rev. Rul. 2003-41"):
        assert phrase in text, phrase


def test_blocked_write_guidance_separates_protected_paths_from_recheck_blocks():
    # Final review 2 C-I4: "a blocked write is expected: don't retry it" contradicted the recheck's "write again".
    for path in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        flat = " ".join(path.read_text(encoding="utf-8").split())
        assert "A blocked write is expected: don't retry it" not in flat, path
        if "blocked write" in flat.lower() and "protected path" in flat:
            assert "write again" in flat, path
    core = " ".join((ROOT / "agent" / "core.md").read_text(encoding="utf-8").split())
    assert "A protected-path block is deliberate: don't retry" in core
    assert "Fix what a recheck block lists and write again; never work around it." in core
    calc = " ".join(skill_text(CALC_SKILL).split())
    for phrase in ("`[tax-advisor-guard] protected path:`", "`not a path the agent may write`", "Stop and tell the user"):
        assert phrase in calc, phrase


def test_deadline_skills_teach_the_7503_day_and_the_two_year_rule():
    # Final review 2 C-I2 and re-review A N1.
    calc = " ".join(skill_text(CALC_SKILL).split())
    window = " ".join(skill_text("tax-amendment-window").split())
    template = " ".join(AMENDMENT_TEMPLATE.read_text(encoding="utf-8").split())
    for text in (calc, window, template):
        for phrase in ("§7503 day", "§6511(b)(2)(B)", "whatever date", "not a deadline for the whole refund"):
            assert phrase in text, phrase
    assert "never as a late filing" in calc and "Never call it late" in window
    assert "A return filed on the §7503 day is on time" in calc and "A return filed on the §7503 day is on time, not late" in window
    assert "the late filing that caused it" not in window
    assert "Form 1040 line 41, before the deduction for personal exemptions (§1212(b)(2)(B))" in calc
    assert "more than 5 days" in calc and "more than 5 days" in window


def test_calc_skill_teaches_round_b_checker_rules():
    calc = " ".join(skill_text(CALC_SKILL).split())
    for phrase in (
        "A calculation tag must point to an earlier row",
        "Never tag the row itself or a later row",
        "Your own configuration, skills and tooling are never a source",
        "any `SKILL.md`",
        "— checked for existence only — verify the value yourself",
        "`C-<Year>-NN`",
        "any other table with a number in it is blocked",
        "needs a separator row",
        "A basis addition may not",
        "Fix those files in the same write, as a multi-file patch",
        "add the new row or value next to the old one",
        "Write a traced date as `YYYY-MM-DD`",
        "`subtract` the limit",
        "qualified business income deduction",
    ):
        assert phrase in calc, phrase
    review = " ".join(skill_text("tax-prior-year-review").split())
    for phrase in ("The Year cell holds the row's one tax year", "a tag to another year's row is blocked", "in the same write"):
        assert phrase in review, phrase
    assert "checked for existence only" in " ".join(skill_text("tax-filing-workflow").split())


def test_prior_year_ledger_cells_are_tagged():
    text = " ".join(skill_text("tax-prior-year-review").split())
    for phrase in ("total_carryover_out", "capital_loss_carryover", "tax-calculations", "explanation"):
        assert phrase in text, phrase


def test_filing_gate_has_ready_line():
    text = skill_text("tax-filing-workflow")
    assert "Filing readiness: READY" in text
    assert "## Inputs to verify" in text
    assert "tick" in text
    assert "tax-calculations" in text


def test_skills_respect_write_boundaries():
    # The user places evidence in source folders; skills must say so.
    for skill_id in ("tax-document-inventory", "tax-filing-workflow", "tax-annual-rollover"):
        text = skill_text(skill_id)
        assert "ask the user" in text.lower(), skill_id
        assert "blocked write" in text.lower(), skill_id

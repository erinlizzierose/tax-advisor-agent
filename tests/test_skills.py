import re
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


SAMPLE = ROOT / "examples" / "sample-household"
CALC_HEADER_LINES = "| ID | Purpose | Function | Inputs | Result | Sources | Status |\n|---|---|---|---|---|---|---|\n"
LEDGER_HEADER_LINES = LEDGER_HEADER + "\n|---|---|---|---|---|\n"


def _prior_year_row() -> str:
    """The reconciled TY_2024 row (C-2024-03) the example's carry-in tags point to."""
    import json

    import taxcalc_math

    notes = "03_TAX_YEARS/TY_2024/WORKING/RECONCILIATION_NOTES.md"
    filed = "03_TAX_YEARS/TY_2024/Filing/Form_1040_Summary.md"
    inputs = {
        "limit": "3,000",
        "lt_carryover_in": "4,000",
        "lt_net_before_carryover": "-1,000",
        "st_carryover_in": "0",
        "st_net_before_carryover": "0",
        "taxable_income": "188,800",
    }
    result = taxcalc_math.capital_loss_carryover(**inputs)
    assert result["total_carryover_out"] == "2000"
    sources = {
        "taxable_income": "[S: %s line 15]" % filed,
        "st_net_before_carryover": "[S: %s]" % notes,
        "lt_net_before_carryover": "[S: %s 8b]" % filed,
        "st_carryover_in": "[S: %s]" % notes,
        "lt_carryover_in": "[S: %s]" % notes,
        "limit": "[S: 02_RESEARCH/LAW_REFRESH_CURRENT.md]",
    }
    compact = lambda data: json.dumps(data, separators=(",", ":"), sort_keys=True)  # noqa: E731
    return "| C-2024-03 | 2024 capital loss carryover | capital_loss_carryover | %s | %s | %s | current |" % (
        compact(inputs),
        compact(result),
        "; ".join("%s: %s" % item for item in sources.items()),
    )


@pytest.mark.xfail(strict=True, reason="wave C rewrites the example")
def test_calc_skill_worked_example_rechecks_clean(tmp_path):
    """The skill's example rows and ledger line pass the real recheck on the sample household."""
    import shutil

    import taxcalc_math
    from taxcalc_recheck import Change, parse_calc_sheet, recheck

    text = skill_text(CALC_SKILL)
    rows = [line for line in text.splitlines() if line.startswith("| C-2025-")]
    ledger_rows = [line for line in text.splitlines() if line.startswith("| 2025 |")]
    assert len(rows) >= 2 and len(ledger_rows) == 1
    assert "[C-2025-02:worksheet_line4]" in ledger_rows[0]

    root = tmp_path / "ws"
    shutil.copytree(SAMPLE, root)
    stubs = {
        "02_RESEARCH/LAW_REFRESH_CURRENT.md": "Capital loss limit, §1211(b), joint return: 3,000.\n",
        "03_TAX_YEARS/TY_2025/WORKING/RETURN_RECONSTRUCTION.md": "Projected Form 1040 line 15: 150,000.\n",
        "03_TAX_YEARS/TY_2024/WORKING/RECONCILIATION_NOTES.md": (
            "Short-term activity: 0. Reconciled carryover in: 4,000 (reported 5,000).\n"
        ),
        "03_TAX_YEARS/TY_2024/WORKING/CALCULATIONS.md": CALC_HEADER_LINES + _prior_year_row() + "\n",
    }
    for rel, body in stubs.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body, encoding="utf-8")
    changes = [
        Change(
            path="03_TAX_YEARS/TY_2025/WORKING/CALCULATIONS.md",
            kind="content",
            content=CALC_HEADER_LINES + "\n".join(rows) + "\n",
        ),
        Change(
            path="04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md",
            kind="content",
            content="## Capital loss\n\n" + LEDGER_HEADER_LINES + ledger_rows[0] + "\n",
        ),
    ]
    assert recheck(root, changes) == []

    parsed = parse_calc_sheet(CALC_HEADER_LINES + "\n".join(rows) + "\n")
    for row in parsed:
        computed = taxcalc_math.FUNCTIONS[row.function](**row.inputs)
        assert computed == row.result, row.id
        if row.function == "arithmetic":
            wanted = {"operands[%d]" % i for i in range(len(row.inputs["operands"]))}
        else:
            wanted = set(taxcalc_math.INPUT_SOURCE_KEYS[row.function])
        assert set(row.sources) == wanted, row.id
        assert all(trace.kind != "user" for trace in row.sources.values()), row.id
    carryover = next(row for row in parsed if row.function == "capital_loss_carryover")
    assert carryover.result["total_carryover_out"] == "0"
    assert carryover.result["deduction_used"] == "1500.00"
    assert carryover.result["worksheet_line4"] == "1500.00"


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

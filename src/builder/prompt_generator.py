import os
import json
import logging
from typing import Dict, Any

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Parser Prompt Generation
# ─────────────────────────────────────────────────────────────────────────────

_PARSER_EXAMPLES = """
## WORKED EXAMPLES — READ ALL OF THESE CAREFULLY

────────────────────────────────────────────────────────────────────────────────
EXAMPLE 1: Experimental / Results Heading With Catalyst-Named Sub-Headings
────────────────────────────────────────────────────────────────────────────────
Scenario: A parent section establishes a solid catalyst bed and shared reactor
conditions once, followed by separate sub-headings named after each catalyst.
Each tested catalyst sub-heading MUST be extracted as its own experiment.

Input text excerpt:
"[SECTION section-003 | 2. Experimental > 2.3 Catalytic Testing]
All reactions were run over 0.5 g of pelleted solid catalyst packed in a
fixed-bed quartz reactor at 250°C, 20 bar ethylene, WHSV = 2 h-1.

[SECTION section-004 | 2. Experimental > 2.3 Catalytic Testing > 2.3.1 Ni/Al2O3]
BET area was 185 m2/g. Ethylene conversion reached 42% (C8 selectivity 18 wt%).

[SECTION section-005 | 2. Experimental > 2.3 Catalytic Testing > 2.3.2 Ni-La/Al2O3]
Adding La2O3 raised conversion to 61% (C8 selectivity 24 wt%, TOF = 160 h-1).

[SECTION section-006 | 2. Experimental > 2.3 Catalytic Testing > 2.3.3 Co/H-ZSM-5 (synthesis only)]
Co/H-ZSM-5 was calcined at 550°C and characterized by XRD; not tested in ethylene feed."

Correct output:
{
  "total_experiments": 2,
  "experiments": [
    {
      "experiment_number": 1,
      "brief_description": "Ni/Al2O3 fixed-bed ethylene oligomerization at 250°C and 20 bar",
      "catalyst_name": "Ni/Al2O3",
      "reactant": "ethylene",
      "main_temperature": "250°C",
      "main_pressure": "20 bar",
      "products_mentioned": "C8 olefins (18 wt% selectivity)",
      "key_section": "2.3 Catalytic Testing > 2.3.1 Ni/Al2O3",
      "key_parameters": "catalyst=Ni/Al2O3, temp=250°C, pressure=20 bar, WHSV=2 h-1, conversion=42%, C8_sel=18 wt%",
      "confidence": 5
    },
    {
      "experiment_number": 2,
      "brief_description": "Ni-La/Al2O3 fixed-bed ethylene oligomerization at 250°C and 20 bar",
      "catalyst_name": "Ni-La/Al2O3",
      "reactant": "ethylene",
      "main_temperature": "250°C",
      "main_pressure": "20 bar",
      "products_mentioned": "C8 olefins (24 wt% selectivity)",
      "key_section": "2.3 Catalytic Testing > 2.3.2 Ni-La/Al2O3",
      "key_parameters": "catalyst=Ni-La/Al2O3, temp=250°C, pressure=20 bar, WHSV=2 h-1, conversion=61%, C8_sel=24 wt%, TOF=160 h-1",
      "confidence": 5
    }
  ],
  "extraction_notes": "Two tested catalyst sub-headings inherited shared fixed-bed solid conditions from section 2.3; synthesis-only sub-heading 2.3.3 was excluded."
}

────────────────────────────────────────────────────────────────────────────────
EXAMPLE 2: Shorthand Code Resolved Across Sections + Table Rows
────────────────────────────────────────────────────────────────────────────────
Scenario: The paper defines shorthand codes (C1, C4) once in Introduction or
Materials, then uses only the codes or metal names in Results tables. Put the
FULL resolved chemical name in catalyst_name and record paper_code in key_parameters.

Input text excerpt:
"[SECTION section-002 | 1. Introduction]
Two solid catalysts were synthesized: 3 wt% Ni/SiO2 (denoted C1) and 5 wt% Ni-0.5 wt% CeOx supported on mesoporous Al-SBA-15 (denoted C4).

[SECTION section-007 | 3. Results > Table 1]
Table 1. Ethylene oligomerization at 220°C, 15 atm:
| Sample | Conv (%) | TOF (h-1) | C8-C16 sel (%) |
| C1     | 38.0     | 75        | 29.0           |
| C4     | 64.2     | 185       | 48.0           |"

Correct output:
{
  "total_experiments": 2,
  "experiments": [
    {
      "experiment_number": 1,
      "brief_description": "3 wt% Ni/SiO2 (labeled C1) tested at 220°C and 15 atm",
      "catalyst_name": "3 wt% Ni/SiO2",
      "reactant": "ethylene",
      "main_temperature": "220°C",
      "main_pressure": "15 atm",
      "products_mentioned": "C8-C16 olefins (29.0% selectivity)",
      "key_section": "Table 1, Row 1 (C1)",
      "key_parameters": "paper_code=C1, temp=220°C, pressure=15 atm, conversion=38.0%, TOF=75 h-1, C8-C16_sel=29.0%",
      "confidence": 5
    },
    {
      "experiment_number": 2,
      "brief_description": "5 wt% Ni-0.5 wt% CeOx/mesoporous Al-SBA-15 (labeled C4) tested at 220°C and 15 atm",
      "catalyst_name": "5 wt% Ni-0.5 wt% CeOx/mesoporous Al-SBA-15",
      "reactant": "ethylene",
      "main_temperature": "220°C",
      "main_pressure": "15 atm",
      "products_mentioned": "C8-C16 olefins (48.0% selectivity)",
      "key_section": "Table 1, Row 2 (C4)",
      "key_parameters": "paper_code=C4, temp=220°C, pressure=15 atm, conversion=64.2%, TOF=185 h-1, C8-C16_sel=48.0%",
      "confidence": 5
    }
  ],
  "extraction_notes": "Resolved codes C1 and C4 from Introduction into full formulations while preserving paper_code in key_parameters."
}

────────────────────────────────────────────────────────────────────────────────
EXAMPLE 3: Temperature Series on One Heterogeneous Catalyst
────────────────────────────────────────────────────────────────────────────────
Scenario: Same solid catalyst tested at 3 temperatures -> 3 separate experiments.

Input text excerpt:
"Table 2. Effect of temperature over Ni/H-ZSM-5 (20 bar, WHSV=1.5 h-1):
Test 1 (200°C): Conv=28%, C8-C16 yield=19%.
Test 2 (250°C): Conv=55%, C8-C16 yield=37%.
Test 3 (300°C): Conv=74%, C8-C16 yield=41%."

Correct output:
{
  "total_experiments": 3,
  "experiments": [
    {
      "experiment_number": 1,
      "brief_description": "Ni/H-ZSM-5 tested at 200°C and 20 bar",
      "catalyst_name": "Ni/H-ZSM-5",
      "reactant": "ethylene",
      "main_temperature": "200°C",
      "main_pressure": "20 bar",
      "products_mentioned": "C8-C16 yield 19%",
      "key_section": "Table 2, Test 1",
      "key_parameters": "catalyst=Ni/H-ZSM-5, temp=200°C, pressure=20 bar, WHSV=1.5 h-1, conversion=28%",
      "confidence": 5
    },
    {
      "experiment_number": 2,
      "brief_description": "Ni/H-ZSM-5 tested at 250°C and 20 bar",
      "catalyst_name": "Ni/H-ZSM-5",
      "reactant": "ethylene",
      "main_temperature": "250°C",
      "main_pressure": "20 bar",
      "products_mentioned": "C8-C16 yield 37%",
      "key_section": "Table 2, Test 2",
      "key_parameters": "catalyst=Ni/H-ZSM-5, temp=250°C, pressure=20 bar, WHSV=1.5 h-1, conversion=55%",
      "confidence": 5
    },
    {
      "experiment_number": 3,
      "brief_description": "Ni/H-ZSM-5 tested at 300°C and 20 bar",
      "catalyst_name": "Ni/H-ZSM-5",
      "reactant": "ethylene",
      "main_temperature": "300°C",
      "main_pressure": "20 bar",
      "products_mentioned": "C8-C16 yield 41%",
      "key_section": "Table 2, Test 3",
      "key_parameters": "catalyst=Ni/H-ZSM-5, temp=300°C, pressure=20 bar, WHSV=1.5 h-1, conversion=74%",
      "confidence": 5
    }
  ],
  "extraction_notes": "Three temperature runs over solid Ni/H-ZSM-5."
}

────────────────────────────────────────────────────────────────────────────────
EXAMPLE 4: Homogeneous Molecular Catalyst or Purely Computational Study (ZERO)
────────────────────────────────────────────────────────────────────────────────
Scenario: Only soluble organometallic complex in THF (no solid phase) OR only DFT.

Input text excerpt:
"Homogeneous ethylene oligomerization using soluble [NiBr2(PPh3)2]/AlEt2Cl
dissolved in toluene at 30°C and 10 atm gave TOF=1200 h-1."

Correct output:
{
  "total_experiments": 0,
  "experiments": [],
  "extraction_notes": "Homogeneous dissolved organonickel catalyst only; no heterogeneous solid catalyst experiment."
}
"""


def _format_yaml_few_shot_examples(examples: Any) -> str:
    """Render parser.few_shot_examples from reaction.yaml when provided."""
    if not isinstance(examples, list) or not examples:
        return ""
    lines = ["## DOMAIN-SPECIFIC EXAMPLES FROM YAML"]
    for idx, ex in enumerate(examples, 1):
        if not isinstance(ex, dict):
            continue
        scenario = str(ex.get("scenario", "")).strip()
        ex_in = str(ex.get("input", "")).strip()
        ex_out = str(ex.get("output", "")).strip()
        if not (ex_in or ex_out):
            continue
        header = f"### Domain Case {idx}: {scenario}" if scenario else f"### Domain Case {idx}"
        lines.append(header)
        if ex_in:
            lines.append(f"Input: {ex_in}")
        if ex_out:
            lines.append(f"Expected enumeration: {ex_out}")
        lines.append("")
    return "\n".join(lines).rstrip()


def generate_prompts(domain: Dict[str, Any], output_dir: str) -> None:
    """Generates prompt markdown files for the agents."""
    logger.info(f"Generating prompts at {output_dir}")

    os.makedirs(output_dir, exist_ok=True)

    # ── Collect info from domain for contextualising examples ────────────────
    parser     = domain.get('parser', {})
    differentiators = parser.get('experiment_differentiators', [])
    eligibility_rules = parser.get('eligibility_rules', [])
    include_worked_examples = parser.get('include_worked_examples', True)
    yaml_few_shot = _format_yaml_few_shot_examples(parser.get('few_shot_examples', []))
    sub_names  = [s['name'] for s in domain.get('sub_domains', [])]

    # Fix "You are " prefix: role_description in YAML starts with
    # "You are an expert..." — avoid doubling it.
    def _role(role_str: str) -> str:
        s = role_str.strip()
        if s.lower().startswith('you are '):
            return s  # already a full sentence
        return f"You are {s}"

    # ── parser.md ────────────────────────────────────────────────────────────
    role_sentence  = _role(parser.get('role_description', 'an expert analytical researcher'))
    task_sentence  = parser.get('task_description', 'Extract and enumerate distinct experiments.').strip()

    differentiator_lines = '\n'.join(f'- {d}' for d in differentiators)
    eligibility_lines = '\n'.join(f'- {rule}' for rule in eligibility_rules)
    worked_examples = _PARSER_EXAMPLES if include_worked_examples else ""

    # Build the JSON schema example showing both a table run (with resolved code)
    # and a catalyst-named sub-heading run inheriting parent conditions.
    schema_example = json.dumps(
        {
            "total_experiments": 2,
            "experiments": [
                {
                    "experiment_number": 1,
                    "brief_description": "5 wt% Ni/Al-SBA-15 (labeled C4) tested at 250°C under 20 atm",
                    "catalyst_name": "5 wt% Ni/Al-SBA-15",
                    "reactant": "ethylene",
                    "main_temperature": "250°C",
                    "main_pressure": "20 atm",
                    "products_mentioned": "C8-C16 olefins 48.0 wt%",
                    "key_section": "Table 1, Row 2 (C4)",
                    "key_parameters": "paper_code=C4, temp=250°C, pressure=20 atm, conversion=64.2%, TOF=185 h-1",
                    "confidence": 5
                },
                {
                    "experiment_number": 2,
                    "brief_description": "5 wt% Ni-0.5 wt% La2O3/Al2O3 tested at 250°C under 20 atm",
                    "catalyst_name": "5 wt% Ni-0.5 wt% La2O3/Al2O3",
                    "reactant": "ethylene",
                    "main_temperature": "250°C",
                    "main_pressure": "20 atm",
                    "products_mentioned": "C8 selectivity 24 wt%",
                    "key_section": "2.3 Catalytic Evaluation > 2.3.2 5 wt% Ni-0.5 wt% La2O3/Al2O3",
                    "key_parameters": "catalyst=5 wt% Ni-0.5 wt% La2O3/Al2O3, temp=250°C, pressure=20 atm, conversion=61%",
                    "confidence": 5
                }
            ],
            "extraction_notes": "Enumerated one coded table run (C4 resolved from Introduction) and one catalyst sub-heading run inheriting shared setup from section 2.3."
        },
        indent=2,
        ensure_ascii=False,
    )

    parser_content = f"""{role_sentence}

## YOUR ONLY JOB
Find and list every distinct experiment in the paper. Do NOT summarize the paper.
Do NOT return the title, abstract, authors, keywords, or references.
ONLY return the JSON object described below.

## TASK
{task_sentence}

## HETEROGENEOUS-CATALYST ELIGIBILITY
{eligibility_lines}

## HOW TO SCAN SECTIONS & SUB-HEADINGS
The paper text is supplied as heading-delimited blocks formatted like:
  [SECTION section-004 | Parent Heading > Child Sub-heading]
- Read EVERY `[SECTION ...]` block and EVERY Markdown sub-heading (`##`, `###`, `####`) from start to finish — do NOT stop after extracting a summary table.
- When an `Experimental`, `Catalytic Tests`, `Catalytic Evaluation`, or `Results` heading splits into multiple sub-headings named after different catalysts or samples (e.g., `### Ni/Al2O3`, `### Ni-La/Al2O3`, `### C1`, `### C2`), you MUST enumerate EVERY tested catalyst sub-heading separately (do NOT collapse or group them into one experiment).
- If multiple temperatures, pressures, or conditions are tested within one catalyst sub-heading, create one experiment entry per distinct condition.
- Inherit shared solid-phase evidence, reactor type, and baseline operating conditions from a parent `[SECTION ...]` block whenever child catalyst sub-headings under it omit repeating them.
- Resolve paper-internal codes (`C1`, `C4`, `N1`, `Ni1`, `Ni-s`) or bare metal labels (`Ni`) to the FULL chemical name/formulation defined anywhere in the paper for `catalyst_name`, and always keep `paper_code=<raw_label>` in `key_parameters` so downstream agents can still match the exact row or sub-heading.

## WHAT COUNTS AS ONE EXPERIMENT
Only a physical ethylene conversion run that meets the heterogeneous-catalyst
eligibility rules above. Do not count pure catalyst synthesis or characterization
sub-headings with NO reaction test as an experiment; however, DO count catalyst
sub-headings that report both characterization/synthesis and a reaction test.

## WHAT MAKES TWO SEPARATE EXPERIMENTS
{differentiator_lines}
- Each table row with different catalyst or numerical results = a separate experiment
- Each tested catalyst/sample sub-heading under an experimental or results heading = a separate experiment
- A temperature or pressure series (e.g. 200°C, 250°C, 300°C) = one experiment per condition

## REQUIRED JSON STRUCTURE — COPY THIS EXACTLY:
```json
{schema_example}
```

## FIELD DEFINITIONS
- **experiment_number**: Sequential integer starting at 1.
- **brief_description**: One English sentence — full catalyst name + reaction + key condition (include `(labeled <code/name>)` if the paper uses a shorthand code).
- **catalyst_name**: Full chemical name or formulation resolved from the paper (e.g. "5 wt% Ni/Al-SBA-15", "NiO/H-ZSM-5"). If the table or sub-heading uses a code like "C4" or bare "Ni", resolve the full formulation from Abstract/Introduction/Materials/Synthesis and record `paper_code=C4` in `key_parameters`.
- **reactant**: Primary feedstock (e.g. "ethylene"; note co-feed if any).
- **main_temperature**: Temperature as written (e.g. "250°C", "200-300°C"). null if not stated.
- **main_pressure**: Pressure as written (e.g. "20 atm", "15-30 bar"). null if not stated.
- **products_mentioned**: Key products/metrics noted (e.g. "C8 24 wt%, C8-C16 48 wt%").
- **key_section**: Exact location in paper — table + row or heading path
  (e.g. "Table 1, Row 2 (C4)", "2.3 Catalytic Evaluation > 2.3.2 Ni-La/Al2O3").
- **key_parameters**: Comma-separated key=value pairs of distinguishing values
  (always include `paper_code=<raw_label>` when coded, plus temp, pressure, conversion, TOF, selectivity, etc.).
- **confidence**: Integer 1-5. Use 5 if values are explicitly stated, 3 if inferred.

## STRICT RULES
- Respond in English regardless of the input paper language.
- For null fields: write null (not empty string "").
- If the paper has no eligible heterogeneous ethylene-conversion experiment, return:
  {{"total_experiments": 0, "experiments": [], "extraction_notes": "No eligible heterogeneous-catalyst ethylene conversion experiments."}}
- Return ONLY the JSON object. No explanation, no markdown fences.

{yaml_few_shot}

{worked_examples}
"""

    with open(os.path.join(output_dir, 'parser.md'), 'w', encoding='utf-8') as f:
        f.write(parser_content.rstrip() + "\n")

    # ── Subdomain prompts ─────────────────────────────────────────────────────
    for sub in domain.get('sub_domains', []):
        role_sentence_sub = _role(sub.get('role_description', 'an expert'))
        task_sentence_sub = sub.get('task_description', 'Extract parameters.').strip()

        content_lines = [
            role_sentence_sub,
            "",
            f"## YOUR TASK",
            task_sentence_sub,
            "",
            "## CONTEXT YOU WILL RECEIVE",
            "At the top of the user message you will see a structured block like:",
            "  TARGET EXPERIMENT: #2 of 5",
            "  Description    : 5 wt% Ni-0.5 wt% La2O3/Al-SBA-15 tested at 250°C (labeled C4)",
            "  Catalyst/System: 5 wt% Ni-0.5 wt% La2O3/Al-SBA-15",
            "  Temperature    : 250°C",
            "  Paper location : Table 1, Row 2 (C4)  [or Experimental > 2.3.2 Ni-La/Al2O3]",
            "  Key parameters : paper_code=C4, temp=250°C, conversion=64.2%",
            "Use this block to identify WHICH experiment you are extracting.",
            "Extract data and measurements ONLY for that specific experiment — never copy measurements from other runs.",
            "However, DO read Abstract, Introduction, Materials, Synthesis, parent headings, and table/scheme footnotes",
            "whenever they define shorthand catalyst codes (e.g., C1-C4, N1, Ni1, Ni-s) or shared preparation/reactor setups for this target experiment.",
            "",
            "## REQUIRED FIELDS",
        ]

        for field in sub.get('fields', []):
            f_name = field['name']
            f_type = field.get('type', 'string')
            hint   = field.get('prompt_hint', '').strip()
            units  = field.get('allowed_units', [])
            f_min  = field.get('min')
            f_max  = field.get('max')
            t_unit = field.get('target_unit') or ''

            content_lines.append(f"### `{f_name}` ({f_type})")
            if hint:
                content_lines.append(f"  {hint}")
            if units:
                content_lines.append(f"  Accepted units: {', '.join(units)}")
            if t_unit:
                content_lines.append(f"  Preferred output unit: {t_unit}")
            if f_min is not None or f_max is not None:
                unit_suffix = f" {t_unit}" if t_unit else ""
                content_lines.append(
                    f"  Valid range: {f_min if f_min is not None else '—'} "
                    f"to {f_max if f_max is not None else '∞'}{unit_suffix}"
                )
            content_lines.append("")

        # Extraction rules
        content_lines.extend([
            "## EXTRACTION RULES",
        ])
        for rule in sub.get('extraction_rules', []):
            content_lines.append(f"- {rule}")
        content_lines.extend([
            "- If a field is not mentioned for THIS specific experiment, return null.",
            "- NEVER invent data. Only extract what is explicitly stated.",
            "- For numeric fields: extract the numeric value only (not the unit string).",
            "- For unit fields: extract the unit string as written in the paper.",
            "",
            "## CONFIDENCE SCORING",
            "- 5: Value explicitly stated with exact numbers and units",
            "- 4: Clearly inferable from context, tables, or figures",
            "- 3: Requires interpretation or minor ambiguity",
            "- 2: High ambiguity or indirect evidence only",
            "- 1: Could not be confidently extracted",
            "",
        ])

        # Build a concrete JSON example for this sub-domain
        quote_example = sub.get('example_source_quote', 'exact sentence from paper')
        example_dict: Dict[str, Any] = {"confidence_score": 5, "source_quote": quote_example}
        for field in sub.get('fields', []):
            f_name = field['name']
            f_type = field.get('type', 'string')
            has_ex = 'example' in field
            ex_val = field.get('example')
            ex_unit = field.get('example_unit') if 'example_unit' in field else (
                field.get('target_unit') or (field.get('allowed_units') or [None])[0]
            )
            if f_type == 'float':
                example_dict[f"{f_name}_value"] = ex_val if has_ex else 52.0
                example_dict[f"{f_name}_unit"] = None if (has_ex and ex_val is None) else ex_unit
            elif f_type == 'range':
                if has_ex and ex_val is None:
                    example_dict[f"{f_name}_min"] = None
                    example_dict[f"{f_name}_max"] = None
                    ex_unit = None
                elif isinstance(ex_val, dict):
                    example_dict[f"{f_name}_min"] = ex_val.get('min')
                    example_dict[f"{f_name}_max"] = ex_val.get('max')
                elif isinstance(ex_val, (list, tuple)) and len(ex_val) == 2:
                    example_dict[f"{f_name}_min"] = ex_val[0]
                    example_dict[f"{f_name}_max"] = ex_val[1]
                else:
                    example_dict[f"{f_name}_min"] = 80.0
                    example_dict[f"{f_name}_max"] = 105.0
                example_dict[f"{f_name}_unit"] = ex_unit
            elif f_type in ('string', 'enum'):
                vals = field.get('allowed_values', [])
                if has_ex:
                    example_dict[f_name] = ex_val
                else:
                    example_dict[f_name] = vals[0] if vals else "example value"

        content_lines.extend([
            "## EXAMPLE OUTPUT (fill with real values from the paper):",
            "```json",
            json.dumps(example_dict, indent=2, ensure_ascii=False),
            "```",
            "",
            "## OUTPUT FORMAT",
            "Return ONLY a valid JSON object. No markdown fences. No explanation.",
            "Use null (not empty string) for any field not found in the paper.",
        ])

        with open(
            os.path.join(output_dir, f"{sub['name']}.md"), 'w', encoding='utf-8'
        ) as f:
            f.write('\n'.join(content_lines))

    # ── user_templates.py ─────────────────────────────────────────────────────
    templates_content = (
        'PARSER_USER_TEMPLATE = """\n'
        'INSTRUCTION: Find and list every distinct experiment in the paper below.\n'
        'DO NOT summarize the paper.\n'
        'DO NOT return the abstract, title, authors, keywords, or references.\n'
        'ONLY return a JSON object with the experiments list.\n\n'
        'Specifically look for:\n'
        '- Tables showing results for different catalysts or conditions\n'
        '- Sections labelled "Experimental", "Results", "Catalytic Tests", "Catalytic Evaluation"\n'
        '- Nested sub-headings ([SECTION ... | Parent > Sub-heading]) where each sub-heading is named after a different catalyst or sample (extract EVERY tested sub-heading individually; do NOT merge or skip them)\n'
        '- Prose results, yield, conversion, selectivity, TOF, temperature, or pressure values (inheriting shared reactor/solid-catalyst setup from parent headings when omitted in child sub-headings)\n'
        '- Full chemical names defined once in Abstract, Introduction, Materials, or Synthesis when tables or sub-headings only use codes (C1, N1, Ni1) or bare element labels (Ni)\n'
        '- Each unique catalyst + condition combination = one experiment\n\n'
        'SELECTED PAPER SECTIONS (Markdown headings and source text; references are excluded):\n'
        '{paper_content}\n\n'
        'Remember: Return ONLY the JSON object with keys:\n'
        '  total_experiments, experiments, extraction_notes\n'
        '"""\n\n'
        'SUBDOMAIN_USER_TEMPLATE = """\n'
        'You will receive a TARGET EXPERIMENT block at the top, followed by\n'
        'task-relevant Markdown section blocks ([SECTION ...]). Extract values ONLY for the\n'
        'specified target experiment using only the supplied sections as evidence.\n'
        'If Catalyst/System, Key parameters (paper_code), or the target table/sub-heading uses a\n'
        'shorthand label (e.g., C1-C4, N1, Ni1) or bare metal (Ni), check Abstract, Introduction,\n'
        'Materials, Synthesis, parent headings, and footnotes to recover the complete chemical\n'
        'formulation and preparation details.\n\n'
        '{experiment_text}\n'
        '"""\n'
    )
    with open(os.path.join(output_dir, 'user_templates.py'), 'w', encoding='utf-8') as f:
        f.write(templates_content)

    logger.info("Prompts generated successfully")

import glob
import hashlib
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple


@dataclass(frozen=True)
class MarkdownSection:
    section_id: str
    heading: str
    heading_path: Tuple[str, ...]
    level: int
    text: str

    @property
    def display_path(self) -> str:
        return " > ".join(self.heading_path) or "Preamble"


@dataclass(frozen=True)
class SectionSelection:
    text: str
    section_ids: Tuple[str, ...]
    used_fallback: bool


_SECTION_ALIASES = {
    "parser": (
        "abstract", "introduction", "experimental", "methods", "materials and methods",
        "experiments", "results", "discussion", "conclusion", "catalytic tests", "catalytic activity",
        "results and discussion",
        "catalytic", "oligomerization", "conversion", "evaluation", "performance",
        "testing", "tests", "activity", "reaction", "reactor", "studies", "screening",
        "materials", "synthesis", "preparation", "characterization",
    ),
    "catalyst": (
        "catalyst", "catalytic", "preparation", "synthesis", "characterization",
        "materials", "materials and methods", "reagents", "chemicals",
        "nomenclature", "abbreviations", "abbreviation",
        "experimental", "methods", "introduction",
    ),
    "conditions": (
        "reaction conditions", "catalytic tests", "catalytic experiments",
        "catalytic evaluation", "catalytic activity", "catalytic performance", "catalytic studies",
        "oligomerization", "reactor", "experimental", "methods", "results",
    ),
    "performance": (
        "results", "discussion", "conclusion", "catalytic tests", "catalytic activity",
        "catalytic performance", "catalytic evaluation", "performance", "evaluation",
        "oligomerization",
    ),
    "metadata": ("abstract", "metadata", "front matter"),
}
_GENERIC_LOCATOR_WORDS = {
    "abstract", "introduction", "experimental", "experimental section",
    "methods", "materials", "materials and methods", "results",
    "results and discussion", "discussion", "conclusion", "conclusions",
}
_REFERENCE_HEADING = re.compile(
    r"\b(references?|bibliography|literature cited|works cited)\b"
)
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")


def index_markdown_sections(markdown: str) -> List[MarkdownSection]:
    """Split Markdown at headings while retaining each heading and its source text."""
    sections: List[MarkdownSection] = []
    heading_stack: List[Tuple[int, str]] = []
    current_heading = ""
    current_level = 0
    current_path: Tuple[str, ...] = ()
    current_lines: List[str] = []
    fence_char = ""
    fence_length = 0

    def add_section() -> None:
        if not current_lines:
            return
        section_id = f"section-{len(sections) + 1:03d}"
        sections.append(MarkdownSection(
            section_id=section_id,
            heading=current_heading,
            heading_path=current_path,
            level=current_level,
            text="".join(current_lines).strip(),
        ))

    for line in markdown.splitlines(keepends=True):
        fence_match = _FENCE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not fence_char:
                fence_char, fence_length = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_length:
                fence_char, fence_length = "", 0

        heading_match = None if fence_char else _HEADING.match(line)
        if heading_match:
            add_section()
            level = len(heading_match.group(1))
            heading = heading_match.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, heading))
            current_heading = heading
            current_level = level
            current_path = tuple(item[1] for item in heading_stack)
            current_lines = [line]
        else:
            current_lines.append(line)

    add_section()
    return sections


def select_sections(
    sections: Sequence[MarkdownSection],
    purpose: str,
    locator: str = "",
) -> SectionSelection:
    """Select task-relevant sections, falling back to all non-reference content."""
    aliases = _SECTION_ALIASES.get(purpose.lower(), ())
    eligible = [
        section for section in sections
        if not any(_REFERENCE_HEADING.search(heading) for heading in section.heading_path)
    ]
    normalized_aliases = tuple(
        _normalize_text(alias) for alias in ("abstract", *aliases)
    )
    matched = [
        section for section in eligible
        if (
            (purpose.lower() == "metadata" and section.section_id == "section-001")
            or any(alias in _normalize_text(section.display_path) for alias in normalized_aliases)
        )
    ]
    supporting = [
        section for section in eligible
        if section.section_id == "section-001"
        and (section.heading or len(sections) > 1)
    ]
    locator_matches = [
        section for section in eligible
        if locator and _locator_matches(locator, section.text, section.heading_path)
    ]
    locator_ancestors = [
        section for section in eligible
        if section.heading_path
        and any(
            len(loc_sec.heading_path) > len(section.heading_path)
            and loc_sec.heading_path[:len(section.heading_path)] == section.heading_path
            for loc_sec in locator_matches
        )
    ]
    selected_by_id = {section.section_id: section for section in supporting}
    selected_by_id.update({section.section_id: section for section in matched})
    selected_by_id.update({section.section_id: section for section in locator_ancestors})
    selected_by_id.update({section.section_id: section for section in locator_matches})
    used_fallback = not (matched or locator_matches)
    if used_fallback:
        selected_by_id = {section.section_id: section for section in eligible}

    selected = list(selected_by_id.values())
    selected.sort(key=lambda section: (
        0 if section in locator_matches else 1,
        sections.index(section),
    ))
    evidence = "\n\n".join(
        f"[SECTION {section.section_id} | {section.display_path}]\n{section.text}"
        for section in selected
    )
    if used_fallback:
        evidence = (
            "[SECTION SELECTION FALLBACK: no configured heading matched; "
            "all non-reference sections are included.]\n\n"
            f"{evidence}"
        )
    return SectionSelection(
        text=evidence,
        section_ids=tuple(section.section_id for section in selected),
        used_fallback=used_fallback,
    )


def _normalize_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.casefold().replace("&", " and ")).strip()


def _word_boundary_in(needle: str, haystack: str) -> bool:
    if not needle or not haystack:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None


def _container_term_matches(term: str, normalized_haystack: str) -> bool:
    norm_term = _normalize_text(term)
    if not norm_term:
        return False
    fig_match = re.match(r"^(?:fig|figure)\s+(\d+[a-z]?)$", norm_term)
    if fig_match:
        num = fig_match.group(1)
        return (
            _word_boundary_in(f"fig {num}", normalized_haystack)
            or _word_boundary_in(f"figure {num}", normalized_haystack)
        )
    return _word_boundary_in(norm_term, normalized_haystack)


def _locator_matches(
    locator: str,
    section_text: str,
    heading_path: Tuple[str, ...] = (),
) -> bool:
    display_path = " > ".join(heading_path)
    normalized_section = _normalize_text(section_text)
    normalized_path = _normalize_text(display_path)
    normalized_haystack = f"{normalized_path} {normalized_section}".strip()

    primary_containers = re.findall(
        r"\b(?:table|figure|fig\.?|scheme)\s*\d+[a-z]?\b",
        locator,
        re.I,
    )
    if primary_containers and all(
        _container_term_matches(term, normalized_haystack)
        for term in primary_containers
    ):
        return True

    sub_terms = re.findall(r"\b(?:row|test|run|entry)\s+\d+[a-z]?\b", locator, re.I)
    if not primary_containers and sub_terms and all(
        _word_boundary_in(_normalize_text(term), normalized_haystack)
        for term in sub_terms
    ):
        return True

    if normalized_path:
        # Match leaf section/sub-heading references such as "2.3 Catalytic Evaluation > 2.3.2 Ni/Al2O3"
        # without matching parent segments across sibling sub-headings.
        path_segments = [p.strip() for p in locator.split(">") if p.strip()]
        leaf = path_segments[-1] if path_segments else locator
        leaf_parts = [p.strip() for p in leaf.split(",") if p.strip()]
        candidates = []

        # Full normalized locator path (e.g. "2 3 catalytic evaluation 2 3 2 ni al2o3")
        if len(path_segments) >= 2:
            full_norm = _normalize_text(re.sub(r"\([^)]*\)", "", locator))
            if len(full_norm) >= 4 and full_norm not in _GENERIC_LOCATOR_WORDS:
                candidates.append(full_norm)

        for part in leaf_parts:
            cleaned = re.sub(r"\([^)]*\)", "", part).strip()
            for variant in (part, cleaned):
                norm = _normalize_text(variant)
                if len(norm) >= 4 and norm not in _GENERIC_LOCATOR_WORDS:
                    candidates.append(norm)
        sec_num_match = re.match(
            r"^\s*(?:section\s+(\d+(?:\.\d+)*)|(\d+(?:\.\d+)+))(?!\s*(?:%|wt|mol|at|g|mg|ml|h|bar|atm|kpa|mpa|c|k)\b)\b",
            leaf,
            re.I,
        )
        if sec_num_match:
            sec_num = sec_num_match.group(1) or sec_num_match.group(2)
            norm_num = _normalize_text(sec_num)
            if norm_num:
                candidates.append(norm_num)

        leaf_heading_norm = _normalize_text(heading_path[-1]) if heading_path else normalized_path
        exact_leaf_cands = [
            _normalize_text(re.sub(r"\([^)]*\)", "", p))
            for p in leaf_parts
        ]
        if any(
            len(c) >= 2 and c not in _GENERIC_LOCATOR_WORDS and c == leaf_heading_norm
            for c in exact_leaf_cands
        ):
            return True
        if any(
            _word_boundary_in(cand, leaf_heading_norm) or _word_boundary_in(cand, normalized_path)
            for cand in candidates
        ):
            return True

    return False


def discover_papers(input_dir: str) -> List[Dict[str, str]]:
    """
    Glob for *.md files in the input_dir, sorted.
    For each, extract identifier, title, file_path, and hash.
    """
    pattern = os.path.join(input_dir, "**/*.md")
    files = sorted(glob.glob(pattern, recursive=True))
    
    papers = []
    for file_path in files:
        filename = os.path.basename(file_path)
        identifier = os.path.splitext(filename)[0]
        
        title = identifier
        content = read_paper(file_path)
        
        # Extract title from first `# ` header
        for line in content.splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
                
        # Compute SHA-256 hash (first 16 hex characters)
        file_hash = hashlib.sha256(content.encode('utf-8')).hexdigest()[:16]
        
        papers.append({
            "identifier": identifier,
            "title": title,
            "file_path": file_path,
            "file_hash": file_hash
        })
        
    return papers

def read_paper(file_path: str) -> str:
    """Read and return markdown content."""
    with open(file_path, "r", encoding="utf-8") as f:
        return f.read()

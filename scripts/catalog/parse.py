# -*- coding: utf-8 -*-

"""Read the Index tables in README.md. The README is the only catalog."""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple


PUBLIC_FIELDS = (
    "category",
    "name",
    "url",
    "description",
    "auth",
    "https",
    "cors",
    "extra",
)

SOURCE_NAME = "README.md"
SECTION_NAME = "Index"
CATALOG_NOTE = (
    "由 README.md 的 Index 分类表格生成。不要手改；目录更新后请重新运行 build。"
)

INDEX_ITEM_RE = re.compile(r"^\* \[(.+)\]\(#[^)]+\)$")
HEADING_RE = re.compile(r"^### (.+)$")
LINK_RE = re.compile(r"^\[(.+)\]\((https?://[^)]+)\)$")
SEPARATOR_CELL_RE = re.compile(r"^:?-{3,}:?$")


class CatalogParseError(ValueError):
    """The README catalog tables could not be parsed faithfully."""


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_readme_path() -> Path:
    return repo_root() / "README.md"


def default_catalog_path() -> Path:
    return repo_root() / "data" / "apis.json"


def normalize_field(value: str) -> str:
    """Compare Auth, HTTPS, and CORS without the table's backticks."""
    return value.replace("`", "").strip().casefold()


def split_markdown_row(line: str) -> List[str]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    cells = [cell.strip() for cell in text.split("|")]
    while cells and cells[-1] == "":
        cells.pop()
    return cells


def _is_separator(cells: Sequence[str]) -> bool:
    return len(cells) >= 2 and all(SEPARATOR_CELL_RE.fullmatch(cell) for cell in cells)


def _is_header(cells: Sequence[str]) -> bool:
    return len(cells) >= 2 and cells[0] == "API" and cells[1] == "Description"


def parse_catalog(text: str) -> dict:
    """Parse Index categories and their API table rows.

    APILayer and MCP tables sit above the Index and are not part of this catalog.
    Every returned API is one table row. Nothing is added from elsewhere.
    """
    lines = text.splitlines()
    try:
        index_at = next(i for i, line in enumerate(lines) if line.strip() == "## Index")
    except StopIteration as exc:
        raise CatalogParseError("README 中没有 ## Index 目录") from exc

    categories: List[str] = []
    scan = index_at + 1
    while scan < len(lines):
        stripped = lines[scan].strip()
        if stripped.startswith("### "):
            break
        item = INDEX_ITEM_RE.match(stripped)
        if item:
            categories.append(item.group(1))
        scan += 1

    if not categories:
        raise CatalogParseError("Index 下没有分类")
    if len(categories) != len(set(categories)):
        raise CatalogParseError("Index 中有重复分类")

    known = set(categories)
    current: Optional[str] = None
    apis: List[dict] = []

    for offset in range(scan, len(lines)):
        raw_line = lines[offset]
        stripped = raw_line.strip()
        if stripped.startswith("## ") and not stripped.startswith("### "):
            break

        heading = HEADING_RE.match(stripped)
        if heading:
            name = heading.group(1).strip()
            if name not in known:
                raise CatalogParseError(
                    f"L{offset + 1} 分类「{name}」不在 Index 中"
                )
            current = name
            continue

        if not stripped.startswith("|"):
            continue

        cells = split_markdown_row(stripped)
        if _is_separator(cells) or _is_header(cells):
            continue
        if current is None:
            raise CatalogParseError(f"L{offset + 1} 表格行出现在分类标题之前")
        if len(cells) < 5:
            raise CatalogParseError(
                f"L{offset + 1} 列数不足（{len(cells)}），无法对应 API 表格"
            )

        link = LINK_RE.match(cells[0])
        if not link:
            raise CatalogParseError(
                f"L{offset + 1} 首列不是 Markdown 链接: {cells[0]}"
            )

        apis.append(
            {
                "category": current,
                "name": link.group(1),
                "url": link.group(2),
                "description": cells[1],
                "auth": cells[2],
                "https": cells[3],
                "cors": cells[4],
                "extra": cells[5:],
                "line": offset + 1,
            }
        )

    seen_headings = {api["category"] for api in apis}
    missing = [category for category in categories if category not in seen_headings]
    if missing:
        raise CatalogParseError("Index 中的分类没有表格条目: " + ", ".join(missing))

    return {"categories": categories, "apis": apis}


def load_catalog(path: Path) -> dict:
    return parse_catalog(path.read_text(encoding="utf-8"))


def to_public(entry: dict) -> dict:
    return {field: entry[field] for field in PUBLIC_FIELDS}


def make_payload(apis: Sequence[dict], categories: Sequence[str], subset: bool) -> dict:
    if subset:
        used = {api["category"] for api in apis}
        listed = [category for category in categories if category in used]
    else:
        listed = list(categories)
    return {
        "source": SOURCE_NAME,
        "section": SECTION_NAME,
        "note": CATALOG_NOTE,
        "api_count": len(apis),
        "category_count": len(listed),
        "categories": listed,
        "apis": [to_public(api) for api in apis],
    }


def render_json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def render_csv(apis: Sequence[dict]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(PUBLIC_FIELDS)
    for api in apis:
        public = to_public(api)
        public["extra"] = " | ".join(public["extra"])
        writer.writerow([public[field] for field in PUBLIC_FIELDS])
    return buffer.getvalue()


def filter_apis(
    apis: Sequence[dict],
    query: Optional[str] = None,
    categories: Optional[Sequence[str]] = None,
    auths: Optional[Sequence[str]] = None,
    https_values: Optional[Sequence[str]] = None,
    cors_values: Optional[Sequence[str]] = None,
    name: Optional[str] = None,
    urls: Optional[Sequence[str]] = None,
) -> List[dict]:
    category_norms = {item.casefold() for item in categories or []}
    auth_norms = {normalize_field(item) for item in auths or []}
    https_norms = {normalize_field(item) for item in https_values or []}
    cors_norms = {normalize_field(item) for item in cors_values or []}
    url_set = set(urls or [])
    folded_query = query.casefold() if query else None
    folded_name = name.casefold() if name else None

    matched: List[dict] = []
    for api in apis:
        if category_norms and api["category"].casefold() not in category_norms:
            continue
        if auth_norms and normalize_field(api["auth"]) not in auth_norms:
            continue
        if https_norms and normalize_field(api["https"]) not in https_norms:
            continue
        if cors_norms and normalize_field(api["cors"]) not in cors_norms:
            continue
        if url_set and api["url"] not in url_set:
            continue
        if folded_name and folded_name not in api["name"].casefold():
            continue
        if folded_query:
            haystack = "\n".join(
                (
                    api["category"],
                    api["name"],
                    api["url"],
                    api["description"],
                    api["auth"],
                    api["https"],
                    api["cors"],
                    " ".join(api["extra"]),
                )
            ).casefold()
            if folded_query not in haystack:
                continue
        matched.append(api)
    return matched


def parse_selector(line: str) -> Optional[tuple]:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    if "\t" in stripped:
        category, url = stripped.split("\t", 1)
        category = category.strip()
        url = url.strip()
        if not category or not url:
            raise CatalogParseError(f"选择行无效: {stripped}")
        return ("category_url", category, url)
    if stripped.startswith("http://") or stripped.startswith("https://"):
        return ("url", stripped)
    if " | " in stripped:
        category, name = stripped.split(" | ", 1)
        category = category.strip()
        name = name.strip()
        if not category or not name:
            raise CatalogParseError(f"选择行无效: {stripped}")
        return ("category_name", category, name)
    raise CatalogParseError(
        "选择行无法识别。请使用完整 URL、「分类<Tab>URL」，或「分类 | 名称」: "
        + stripped
    )


def select_apis(apis: Sequence[dict], lines: Iterable[str]) -> Tuple[List[dict], List[str]]:
    """Return catalog rows named by the selection file, plus unmatched lines.

    Unmatched lines produce no placeholder entries.
    """
    selectors = []
    for line in lines:
        parsed = parse_selector(line)
        if parsed is not None:
            selectors.append((line.strip(), parsed))
    if not selectors:
        raise CatalogParseError("选择文件里没有有效条目")

    wanted_lines = set()
    unmatched: List[str] = []
    for raw, spec in selectors:
        hits = [api["line"] for api in apis if _selector_hits(api, spec)]
        if not hits:
            unmatched.append(raw)
            continue
        wanted_lines.update(hits)

    matched = [api for api in apis if api["line"] in wanted_lines]
    return matched, unmatched


def _selector_hits(api: dict, spec: tuple) -> bool:
    kind = spec[0]
    if kind == "url":
        return api["url"] == spec[1]
    if kind == "category_url":
        return api["category"].casefold() == spec[1].casefold() and api["url"] == spec[2]
    if kind == "category_name":
        return api["category"].casefold() == spec[1].casefold() and api["name"] == spec[2]
    raise CatalogParseError(f"未知选择类型: {kind}")


def identity(api: dict) -> Tuple[str, str, str]:
    return (api["category"], api["name"], api["url"])


def filter_warnings(
    catalog: dict,
    categories: Sequence[str],
    auths: Sequence[str],
    https_values: Sequence[str],
    cors_values: Sequence[str],
    urls: Sequence[str],
) -> List[str]:
    warnings: List[str] = []
    known_categories = {category.casefold() for category in catalog["categories"]}
    unknown_categories = [item for item in categories if item.casefold() not in known_categories]
    if unknown_categories:
        warnings.append(
            "没有这些分类: " + ", ".join(unknown_categories) + "。运行 categories 查看全部分类。"
        )

    apis = catalog["apis"]
    warnings.extend(
        _unknown_value_warning("Auth", auths, {normalize_field(api["auth"]) for api in apis})
    )
    warnings.extend(
        _unknown_value_warning("HTTPS", https_values, {normalize_field(api["https"]) for api in apis})
    )
    warnings.extend(
        _unknown_value_warning("CORS", cors_values, {normalize_field(api["cors"]) for api in apis})
    )

    known_urls = {api["url"] for api in apis}
    missing_urls = [url for url in urls if url not in known_urls]
    if missing_urls:
        warnings.append("这些 URL 不在目录中: " + ", ".join(missing_urls))
    return warnings


def _unknown_value_warning(label: str, requested: Sequence[str], known: set) -> List[str]:
    unknown = [item for item in requested if normalize_field(item) not in known]
    if not unknown:
        return []
    return [f"目录中没有这些 {label} 取值: " + ", ".join(unknown)]

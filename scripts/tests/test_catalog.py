# -*- coding: utf-8 -*-

import csv
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from catalog.parse import (
    CatalogParseError,
    default_catalog_path,
    filter_apis,
    identity,
    make_payload,
    normalize_field,
    parse_catalog,
    render_csv,
    render_json,
    select_apis,
)


REPO = Path(__file__).resolve().parents[2]
README_PATH = REPO / "README.md"
README = README_PATH.read_text(encoding="utf-8")
CLI = REPO / "scripts" / "catalog" / "cli.py"


def independent_index_tables(text):
    """Count Index categories and table rows without using the catalog parser."""
    lines = text.splitlines()
    start = next(index for index, line in enumerate(lines) if line.strip() == "## Index")
    categories = []
    cursor = start + 1
    while cursor < len(lines) and not lines[cursor].strip().startswith("### "):
        stripped = lines[cursor].strip()
        if stripped.startswith("* [") and "](#" in stripped and stripped.endswith(")"):
            categories.append(stripped[stripped.find("[") + 1:stripped.find("]")])
        cursor += 1

    rows = []
    current = None
    for offset in range(cursor, len(lines)):
        stripped = lines[offset].strip()
        if stripped.startswith("## ") and not stripped.startswith("### "):
            break
        if stripped.startswith("### "):
            current = stripped[4:].strip()
            continue
        if not stripped.startswith("|"):
            continue
        body = stripped[1:] if stripped.startswith("|") else stripped
        if body.endswith("|"):
            body = body[:-1]
        cells = [part.strip() for part in body.split("|")]
        while cells and cells[-1] == "":
            cells.pop()
        if len(cells) < 2:
            continue
        if all(set(cell) <= set("-:") and "-" in cell for cell in cells):
            continue
        if cells[0] == "API" and cells[1] == "Description":
            continue
        rows.append((current, cells))
    return categories, rows


class TestCatalogParse(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.catalog = parse_catalog(README)
        cls.categories, cls.rows = independent_index_tables(README)

    def test_parsed_counts_match_readme_index(self):
        self.assertEqual(len(self.categories), 51)
        self.assertEqual(len(self.rows), 2562)
        self.assertEqual(self.catalog["categories"], self.categories)
        self.assertEqual(len(self.catalog["categories"]), 51)
        self.assertEqual(len(self.catalog["apis"]), 2562)
        self.assertEqual(len(self.catalog["apis"]), len(self.rows))

    def test_every_field_comes_from_its_table_row(self):
        self.assertEqual(len(self.catalog["apis"]), len(self.rows))
        for api, (category, cells) in zip(self.catalog["apis"], self.rows):
            self.assertEqual(api["category"], category)
            self.assertGreaterEqual(len(cells), 5)
            self.assertEqual(cells[0], "[{}]({})".format(api["name"], api["url"]))
            self.assertEqual(api["description"], cells[1])
            self.assertEqual(api["auth"], cells[2])
            self.assertEqual(api["https"], cells[3])
            self.assertEqual(api["cors"], cells[4])
            self.assertEqual(api["extra"], cells[5:])
            self.assertIn(cells[0], README)

    def test_entries_outside_the_index_are_not_added(self):
        index_text = README.split("## Index", 1)[1]
        before_index = README.split("## Index", 1)[0]
        mcp_link = "[IPstack MCP](https://ipstack.com/mcp)"
        self.assertIn(mcp_link, before_index)
        self.assertNotIn(mcp_link, index_text)
        names = {api["name"] for api in self.catalog["apis"]}
        self.assertNotIn("IPstack MCP", names)
        for api in self.catalog["apis"]:
            link = "[{}]({})".format(api["name"], api["url"])
            self.assertIn(link, index_text)
            self.assertIn(api["category"], self.catalog["categories"])

    def test_sections_before_index_are_ignored(self):
        text = "\n".join([
            "## APILayer APIs",
            "| [Invented Promo](https://example.invalid/promo) | Made up | [Run](https://example.invalid/run) |",
            "",
            "## MCP Servers",
            "| [Invented MCP](https://example.invalid/mcp) | Made up | No | `HTTP` | – |",
            "",
            "## Index",
            "* [Demo](#demo)",
            "",
            "### Demo",
            "| [Only](https://example.com/only) | Just one | No | Yes | Yes |",
            "",
            "## License",
            "after the catalog",
        ])
        catalog = parse_catalog(text)
        self.assertEqual([api["name"] for api in catalog["apis"]], ["Only"])
        self.assertEqual(catalog["apis"][0]["url"], "https://example.com/only")

    def test_trailing_empty_column_is_not_an_api_and_real_extra_is_kept(self):
        text = "\n".join([
            "## Index",
            "* [Demo](#demo)",
            "### Demo",
            "| [Padded](https://example.com/padded) | Desc | No | Yes | Yes | |",
            "| [Noted](https://example.com/noted) | Desc | No | Yes | Yes | [Postman](https://example.com/postman) |",
        ])
        catalog = parse_catalog(text)
        self.assertEqual(catalog["apis"][0]["extra"], [])
        self.assertEqual(
            catalog["apis"][1]["extra"],
            ["[Postman](https://example.com/postman)"],
        )

    def test_malformed_row_is_rejected(self):
        text = "\n".join([
            "## Index",
            "* [Demo](#demo)",
            "### Demo",
            "| not a link | Desc | No | Yes | Yes |",
        ])
        with self.assertRaises(CatalogParseError):
            parse_catalog(text)

    def test_backticks_stay_in_the_field_and_filters_ignore_them(self):
        backticked = [api for api in self.catalog["apis"] if "`" in api["auth"]]
        self.assertTrue(backticked)
        no_auth = filter_apis(self.catalog["apis"], auths=["No"])
        self.assertTrue(any(api["auth"] == "`No`" for api in no_auth))
        for api in no_auth:
            self.assertEqual(normalize_field(api["auth"]), "no")
        self.assertTrue(all(normalize_field(api["auth"]) != "no" or api in no_auth for api in self.catalog["apis"]))
        keyed = filter_apis(self.catalog["apis"], auths=["apiKey"])
        self.assertTrue(keyed)
        self.assertTrue(all(normalize_field(api["auth"]) == "apikey" for api in keyed))
        self.assertFalse(any(api["auth"] == "`No`" for api in keyed))

    def test_filters_are_a_subset_and_keep_readme_order(self):
        chosen = filter_apis(
            self.catalog["apis"],
            query="weather",
            categories=["weather"],
            https_values=["yes"],
        )
        self.assertTrue(chosen)
        self.assertLess(len(chosen), len(self.catalog["apis"]))
        positions = [self.catalog["apis"].index(api) for api in chosen]
        self.assertEqual(positions, sorted(positions))
        catalog_ids = {identity(api) for api in self.catalog["apis"]}
        for api in chosen:
            self.assertEqual(api["category"], "Weather")
            self.assertEqual(normalize_field(api["https"]), "yes")
            self.assertIn("weather", "\n".join((api["name"], api["description"], api["url"], api["category"])).casefold())
            self.assertIn(identity(api), catalog_ids)


class TestCatalogExport(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.catalog = parse_catalog(README)

    def test_full_payload_matches_parsed_rows(self):
        payload = make_payload(self.catalog["apis"], self.catalog["categories"], subset=False)
        self.assertEqual(payload["source"], "README.md")
        self.assertEqual(payload["section"], "Index")
        self.assertEqual(payload["api_count"], 2562)
        self.assertEqual(payload["category_count"], 51)
        self.assertEqual(payload["categories"], self.catalog["categories"])
        self.assertEqual(len(payload["apis"]), 2562)
        for stored, api in zip(payload["apis"], self.catalog["apis"]):
            self.assertEqual(set(stored), {"category", "name", "url", "description", "auth", "https", "cors", "extra"})
            self.assertNotIn("line", stored)
            for field in ("category", "name", "url", "description", "auth", "https", "cors", "extra"):
                self.assertEqual(stored[field], api[field])

    def test_generated_file_matches_readme_and_adds_nothing(self):
        payload = json.loads(default_catalog_path().read_text(encoding="utf-8"))
        fresh = make_payload(self.catalog["apis"], self.catalog["categories"], subset=False)
        self.assertEqual(payload, fresh)
        self.assertEqual(default_catalog_path().read_text(encoding="utf-8"), render_json(fresh))
        readme_links = set(re.findall(r"\[([^\]]+)\]\((https?://[^)]+)\)", README))
        self.assertEqual(len(payload["apis"]), len(self.catalog["apis"]))
        for api in payload["apis"]:
            self.assertIn((api["name"], api["url"]), readme_links)

    def test_filtered_json_and_csv_do_not_invent_apis(self):
        chosen = filter_apis(self.catalog["apis"], categories=["Patent"], auths=["No"])
        self.assertTrue(chosen)
        payload = make_payload(chosen, self.catalog["categories"], subset=True)
        catalog_ids = {identity(api) for api in self.catalog["apis"]}
        exported_ids = [identity(api) for api in payload["apis"]]
        self.assertEqual(exported_ids, [identity(api) for api in chosen])
        self.assertTrue(set(exported_ids) <= catalog_ids)
        self.assertEqual(payload["api_count"], len(payload["apis"]))
        self.assertTrue(all(api["category"] == "Patent" for api in payload["apis"]))
        self.assertTrue(all(normalize_field(api["auth"]) == "no" for api in payload["apis"]))

        rows = list(csv.DictReader(io.StringIO(render_csv(chosen))))
        self.assertEqual(len(rows), len(chosen))
        for row, api in zip(rows, chosen):
            self.assertEqual(row["category"], api["category"])
            self.assertEqual(row["name"], api["name"])
            self.assertEqual(row["url"], api["url"])
            self.assertEqual(row["description"], api["description"])
            self.assertEqual(row["auth"], api["auth"])
            self.assertEqual(row["https"], api["https"])
            self.assertEqual(row["cors"], api["cors"])
            self.assertEqual(row["extra"], " | ".join(api["extra"]))
            self.assertIn(identity(api), catalog_ids)

    def test_selection_drops_unknown_entries_instead_of_creating_them(self):
        sample = self.catalog["apis"][0]
        fake = "https://example.invalid/not-in-readme"
        matched, unmatched = select_apis(
            self.catalog["apis"],
            ["# comment", sample["url"], fake],
        )
        self.assertEqual(unmatched, [fake])
        self.assertTrue(matched)
        self.assertTrue(all(api["url"] == sample["url"] for api in matched))
        self.assertNotIn(fake, {api["url"] for api in matched})
        self.assertLessEqual(len(matched), len(self.catalog["apis"]))

    def test_selection_uses_only_existing_rows(self):
        sample = self.catalog["apis"][0]
        matched, unmatched = select_apis(
            self.catalog["apis"],
            ["{}	{}".format(sample["category"], sample["url"])],
        )
        expected = [
            api for api in self.catalog["apis"]
            if api["category"] == sample["category"] and api["url"] == sample["url"]
        ]
        self.assertEqual(unmatched, [])
        self.assertEqual(matched, expected)

        counts = Counter((api["category"], api["name"]) for api in self.catalog["apis"])
        (category, name), size = next(item for item in counts.items() if item[1] > 1)
        matched, unmatched = select_apis(self.catalog["apis"], ["{} | {}".format(category, name)])
        self.assertEqual(unmatched, [])
        self.assertEqual(
            [(api["category"], api["name"]) for api in matched],
            [(category, name)] * size,
        )

        url_counts = Counter(api["url"] for api in self.catalog["apis"])
        url, size = next(item for item in url_counts.items() if item[1] > 1)
        matched, unmatched = select_apis(self.catalog["apis"], [url])
        self.assertEqual(unmatched, [])
        self.assertEqual([api["url"] for api in matched], [url] * size)


class TestCatalogCli(unittest.TestCase):

    def test_count_reads_readme_from_any_directory(self):
        result = subprocess.run(
            [sys.executable, str(CLI), "count"],
            cwd=tempfile.gettempdir(),
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2562", result.stdout)
        self.assertIn("51", result.stdout)

    def test_build_check_accepts_the_generated_catalog(self):
        result = subprocess.run(
            [sys.executable, str(CLI), "build", "--check"],
            cwd=REPO,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2562", result.stdout)
        self.assertIn("51", result.stdout)

    def test_export_subset_and_reject_unknown_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "patent.json"
            exported = subprocess.run(
                [
                    sys.executable, str(CLI), "export",
                    "--format", "json",
                    "--output", str(output),
                    "--category", "Patent",
                ],
                cwd=tempfile.gettempdir(),
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(exported.returncode, 0, exported.stderr)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertGreater(payload["api_count"], 0)
            self.assertEqual(payload["api_count"], len(payload["apis"]))
            self.assertTrue(all(api["category"] == "Patent" for api in payload["apis"]))
            readme_links = set(re.findall(r"\[([^\]]+)\]\((https?://[^)]+)\)", README))
            for api in payload["apis"]:
                self.assertIn((api["name"], api["url"]), readme_links)

            select_path = Path(tmp) / "select.txt"
            select_path.write_text("https://example.invalid/made-up\n", encoding="utf-8")
            rejected = Path(tmp) / "should-not-exist.csv"
            failed = subprocess.run(
                [
                    sys.executable, str(CLI), "export",
                    "--format", "csv",
                    "--output", str(rejected),
                    "--select", str(select_path),
                ],
                cwd=REPO,
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(failed.returncode, 0)
            self.assertFalse(rejected.exists())
            self.assertIn("example.invalid/made-up", failed.stderr)
            self.assertNotIn("example.invalid/made-up", README)


if __name__ == "__main__":
    unittest.main()

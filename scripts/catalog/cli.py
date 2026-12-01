# -*- coding: utf-8 -*-

"""Search, filter, and export the public API catalog in README.md."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __name__ == "__main__" and __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from catalog.parse import (  # noqa: E402
    CatalogParseError,
    default_catalog_path,
    default_readme_path,
    filter_apis,
    filter_warnings,
    load_catalog,
    make_payload,
    render_csv,
    render_json,
    select_apis,
)


def _read_catalog(readme: str | None) -> dict:
    path = Path(readme) if readme else default_readme_path()
    if not path.is_file():
        raise CatalogParseError(f"找不到 README: {path}")
    return load_catalog(path)


def _add_filter_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "query",
        nargs="?",
        help="在分类、名称、描述、URL、Auth、HTTPS、CORS 及额外列中搜索子串，不区分大小写",
    )
    parser.add_argument("--category", action="append", default=[], help="分类名，可重复，不区分大小写")
    parser.add_argument("--auth", action="append", default=[], help="Auth，可重复；比较时忽略反引号")
    parser.add_argument("--https", action="append", default=[], help="HTTPS，可重复，例如 Yes 或 No")
    parser.add_argument("--cors", action="append", default=[], help="CORS，可重复，例如 Yes、No 或 Unknown")
    parser.add_argument("--name", help="只在 API 名称中搜索子串，不区分大小写")
    parser.add_argument("--url", action="append", default=[], help="精确匹配表格中的 URL，可重复")


def _filtered(catalog: dict, args: argparse.Namespace) -> list:
    for warning in filter_warnings(
        catalog,
        args.category,
        args.auth,
        args.https,
        args.cors,
        args.url,
    ):
        print("警告: " + warning, file=sys.stderr)
    return filter_apis(
        catalog["apis"],
        query=args.query,
        categories=args.category,
        auths=args.auth,
        https_values=args.https,
        cors_values=args.cors,
        name=args.name,
        urls=args.url,
    )


def _print_search(apis: list, catalog: dict, limit: int) -> None:
    shown = apis[:limit] if limit else apis
    print(
        f"匹配 {len(apis)} 条，显示 {len(shown)} 条"
        f"（目录共 {len(catalog['apis'])} 个 API，{len(catalog['categories'])} 个分类）"
    )
    print()
    for api in shown:
        extra = ""
        if api["extra"]:
            extra = " | 额外列 " + " | ".join(api["extra"])
        print(
            f"[{api['category']}] {api['name']} | Auth {api['auth']}"
            f" | HTTPS {api['https']} | CORS {api['cors']}{extra}"
        )
        print(f"  {api['url']}")
        print(f"  {api['description']}")
        print()


def _write_text(path: str, text: str) -> None:
    if path == "-":
        sys.stdout.write(text)
        return
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="catalog",
        description="搜索、筛选并导出自 README.md Index 表格解析出的公开 API。不访问网络，不新增条目。",
    )
    parser.add_argument("--readme", help="README 路径，默认是仓库根目录的 README.md")
    subparsers = parser.add_subparsers(dest="command", required=True)

    count = subparsers.add_parser("count", help="统计目录或当前筛选结果")
    _add_filter_args(count)

    subparsers.add_parser("categories", help="列出 Index 中的分类及每个分类的 API 数")

    search = subparsers.add_parser("search", help="搜索并筛选 API")
    _add_filter_args(search)
    search.add_argument("--limit", type=int, default=0, help="最多显示多少条，0 表示全部")
    search.add_argument("--json", action="store_true", help="用 JSON 打印筛选结果")

    export = subparsers.add_parser("export", help="把筛选或选择的 API 导出为 JSON 或 CSV")
    _add_filter_args(export)
    export.add_argument("--format", required=True, choices=("json", "csv"), help="导出格式")
    export.add_argument("--output", required=True, help="输出文件；用 - 表示写到标准输出")
    export.add_argument("--select", help="选择文件。命中不到的行会导致命令失败且不写文件")

    build = subparsers.add_parser("build", help="由 README 重新生成 data/apis.json")
    build.add_argument("--output", help="输出路径，默认 data/apis.json")
    build.add_argument("--check", action="store_true", help="只检查已生成文件是否与 README 一致")
    return parser


def main(argv: list | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        catalog = _read_catalog(args.readme)
    except CatalogParseError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    try:
        if args.command == "categories":
            counts = {category: 0 for category in catalog["categories"]}
            for api in catalog["apis"]:
                counts[api["category"]] += 1
            for category in catalog["categories"]:
                print(f"{category}\t{counts[category]}")
            print(f"合计\t{len(catalog['apis'])}\t{len(catalog['categories'])}")
            return 0

        if args.command == "build":
            payload = make_payload(catalog["apis"], catalog["categories"], subset=False)
            rendered = render_json(payload)
            output = Path(args.output) if args.output else default_catalog_path()
            if args.check:
                if not output.is_file():
                    print(f"找不到已生成文件: {output}", file=sys.stderr)
                    return 1
                current = output.read_text(encoding="utf-8")
                if current != rendered:
                    print(f"{output} 与 README 不一致。请运行 build 重新生成。", file=sys.stderr)
                    return 1
                print(
                    f"{output} 与 README 一致："
                    f"{payload['api_count']} 个 API，{payload['category_count']} 个分类"
                )
                return 0
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
            print(
                f"已写入 {output}："
                f"{payload['api_count']} 个 API，{payload['category_count']} 个分类"
            )
            return 0

        chosen = _filtered(catalog, args)
        if args.command == "count":
            if any((args.query, args.category, args.auth, args.https, args.cors, args.name, args.url)):
                print(
                    f"匹配 {len(chosen)} 条"
                    f"（目录共 {len(catalog['apis'])} 个 API，{len(catalog['categories'])} 个分类）"
                )
            else:
                print(f"目录共 {len(catalog['apis'])} 个 API，{len(catalog['categories'])} 个分类")
            return 0

        if args.command == "search":
            if args.json:
                payload = make_payload(chosen, catalog["categories"], subset=True)
                if args.limit:
                    payload["apis"] = payload["apis"][: args.limit]
                    payload["api_count"] = len(payload["apis"])
                    used = []
                    seen = set()
                    for api in payload["apis"]:
                        if api["category"] not in seen:
                            seen.add(api["category"])
                            used.append(api["category"])
                    payload["categories"] = used
                    payload["category_count"] = len(used)
                sys.stdout.write(render_json(payload))
                return 0
            _print_search(chosen, catalog, args.limit)
            return 0

        if args.command == "export":
            if args.select:
                select_path = Path(args.select)
                if not select_path.is_file():
                    print(f"找不到选择文件: {select_path}", file=sys.stderr)
                    return 1
                try:
                    chosen, unmatched = select_apis(
                        chosen, select_path.read_text(encoding="utf-8").splitlines()
                    )
                except CatalogParseError as exc:
                    print(str(exc), file=sys.stderr)
                    return 1
                if unmatched:
                    print("选择项在目录中不存在，未写入文件:", file=sys.stderr)
                    for item in unmatched:
                        print(item, file=sys.stderr)
                    return 1
            payload = make_payload(chosen, catalog["categories"], subset=True)
            if args.format == "json":
                rendered = render_json(payload)
            else:
                rendered = render_csv(payload["apis"])
            _write_text(args.output, rendered)
            if args.output != "-":
                print(
                    f"已导出 {payload['api_count']} 个 API"
                    f"（{payload['category_count']} 个分类）到 {args.output}",
                    file=sys.stderr,
                )
            return 0
    except CatalogParseError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except BrokenPipeError:
            pass
        return 0

    print(f"未知命令: {args.command}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())

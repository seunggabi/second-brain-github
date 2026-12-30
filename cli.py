"""Command line access to every memory tool, plus export, import and Obsidian import."""
import argparse
import asyncio
import json
import re
import sys

from mcp.server.fastmcp.exceptions import ToolError

import brain
import obsidian
import portability


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # The default message repeats the rejected value, which may be a secret that ends up in a log.
        known = re.match(r"(argument [\w/, -]+: )?(invalid \w+ value|invalid choice|expected [\w ]+"
                         r"|unrecognized arguments|the following arguments are required: .*)", message)
        super().error(known[0] if known else "invalid arguments")


def options(schema):
    """Translate one JSON schema property to argparse. Unusual types are entered as JSON."""
    schema = next((s for s in schema.get("anyOf", []) if s.get("type") != "null"), schema)
    if schema.get("type") == "boolean":
        return dict(action=argparse.BooleanOptionalAction)
    if schema.get("type") == "array":
        return dict(options(schema.get("items", {})), action="append")
    kind = dict(string=str, integer=int, number=float).get(schema.get("type"), json.loads)
    return dict(type=kind, choices=schema.get("enum"))


def build_parser(tools):
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--json", dest="_json", action="store_true", default=argparse.SUPPRESS,
                        help="print JSON for scripts")
    parser = Parser(prog="cli.py", description=__doc__, parents=[shared],
                                     epilog="Pass - as a text value to read it from standard input.")
    commands = parser.add_subparsers(dest="_command", required=True, metavar="command")

    def command(name, about):
        # argparse expands % in help. Abbreviated options would change meaning when a tool gains a parameter.
        about = about.replace("%", "%%")
        return commands.add_parser(name, help=about.split("\n")[0], description=about, parents=[shared],
                                   allow_abbrev=False)

    for tool in tools:
        sub, required = command(tool.name, tool.description or ""), tool.inputSchema.get("required", [])
        for name, schema in tool.inputSchema["properties"].items():
            settings = options(schema)
            if name in required and "action" not in settings:
                sub.add_argument(name, **settings)
            else:
                sub.add_argument(f"--{name}", dest=name, required=name in required, default=argparse.SUPPRESS,
                                 **settings)
    sub = command("export", "Save every note, including trash, history and links, to one private file.")
    sub.add_argument("path")
    sub.add_argument("--overwrite", action="store_true", help="replace an existing file")
    sub = command("import", "Compare an export file with your notes. Writes only with --apply.")
    sub.add_argument("path")
    sub.add_argument("--apply", action="store_true", help="write the listed notes")
    sub = command("obsidian", "Import Markdown files from an Obsidian vault. Writes only with --apply.")
    sub.add_argument("vault")
    sub.add_argument("paths", nargs="*", help="files or folders inside the vault, all of it by default")
    sub.add_argument("--project", default="default")
    sub.add_argument("--exclude", action="append", help="skip matching vault paths, for example 'Private*'")
    sub.add_argument("--apply", action="store_true", help="write the listed notes")
    return parser


def call(name, arguments):
    try:
        result = asyncio.run(brain.server.call_tool(name, arguments))
    except ToolError as error:
        raise ValueError(str(error.__cause__ or error)) from None
    # FastMCP returns a pair for tools with an output schema, and otherwise only the JSON text.
    if isinstance(result, tuple):
        return result[1].get("result", result[1])
    return json.loads(result[0].text)


def render(value, pad=""):
    if isinstance(value, dict):
        blocks = {k: isinstance(v, dict) or isinstance(v, list) and any(isinstance(i, dict) for i in v)
                  for k, v in value.items()}
        return "\n".join(f"{pad}{k}:\n{render(v, pad + '  ')}" if blocks[k]
                         else f"{pad}{k}: {render(v, pad + '  ').lstrip()}" for k, v in value.items())
    if isinstance(value, list):
        if any(isinstance(v, dict) for v in value):
            return "\n\n".join(render(v, pad) for v in value)
        return pad + (", ".join(render(v) for v in value) or "none")
    if isinstance(value, bool):
        return pad + ("yes" if value else "no")
    # Control characters in a note could otherwise change what the terminal shows.
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", str(value))
    return pad + text.replace("\n", "\n" + pad)


def main(argv=None):
    parser = build_parser(asyncio.run(brain.server.list_tools()))
    arguments = vars(parser.parse_args(argv))
    name, as_json = arguments.pop("_command"), arguments.pop("_json", False)
    try:
        if list(arguments.values()).count("-") > 1:
            raise ValueError("Only one value can come from standard input.")
        if arguments.get("path") == "-" and name in ("export", "import"):
            raise ValueError("Enter a file path. Standard input and output are not supported here.")
        arguments = {k: sys.stdin.read().removesuffix("\n") if v == "-" else v for k, v in arguments.items()}
        run = {"export": portability.export_notes, "import": portability.import_notes,
               "obsidian": obsidian.import_vault}.get(name)
        result = run(**arguments) if run else call(name, arguments)
        print(json.dumps(result, ensure_ascii=False, indent=2) if as_json else render(result))
        download = brain._download["thread"]
        if download and download.is_alive():
            # The download thread ends with this process, so leaving now would restart it on every search.
            print("Downloading the search model. This happens once. Press Ctrl+C to skip.", file=sys.stderr)
            download.join()
    except (ValueError, RuntimeError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 3 if name in ("export", "import", "obsidian") and result["refused"] else 0


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())

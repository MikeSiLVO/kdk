"""CLI entry point; run `kdk --help` for the available subcommands."""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import sys
import traceback

# kdk could not finish the run; argparse also uses 2 for a bad command line
FAILED = 2


def fail(message, as_json):
    """Report a run kdk could not finish, as the JSON error object when asked; returns 2."""
    if as_json:
        from kdk.output.payload import render_error
        print(json.dumps(render_error(message), indent=2))
    else:
        print(f"Error: {message}", file=sys.stderr)
    return FAILED


class Parser(argparse.ArgumentParser):
    """Argument parser that reports a bad command line as the JSON error object under --json."""

    def error(self, message):
        """Exit 2 after the usage, with the error object on stdout when JSON was asked for."""
        if "--json" not in sys.argv[1:]:
            super().error(message)
        self.print_usage(sys.stderr)
        sys.exit(fail(message, True))


def visible_issues(raw, args):
    """Apply the include filter and any --severity/--category narrowing."""
    from kdk.core import filter_include_warnings

    issues = raw if args.show_include_warnings else filter_include_warnings(raw)

    wanted = (args.category or "").lower()
    result = {}
    for category, rows in issues.items():
        if wanted and wanted not in category.lower():
            continue
        if args.severity:
            rows = [i for i in rows if i.get("severity") == args.severity]
        if rows:
            result[category] = rows
    return result


def exit_code(issues, args):
    """1 on errors, or warnings counted as failures, muted ones never; 0 when asked."""
    from kdk.output.payload import counts

    if args.exit_zero:
        return 0
    errors, warnings, _hints, _muted = counts(issues)
    if errors:
        return 1
    return 1 if args.strict and warnings else 0


def overrides_from(args):
    """Settings --language, --kodi-path, --release and --index set, beating both config files."""
    overrides = {}
    if args.index:
        overrides["repo_index"] = args.index
    if args.language:
        overrides["language"] = args.language
    if args.kodi_path:
        overrides["kodi_path"] = args.kodi_path
    if args.release:
        overrides["kodi_release"] = args.release
    return overrides


def cmd_validate(args):
    """Validate a skin, cache the run, report its issues and any newer kdk; returns exit code."""
    from kdk.core import CHECK_SEQUENCE, save_report, validate_skin
    from kdk.output.cache import save as save_run
    from kdk.output.payload import render_json

    skin_path = os.path.abspath(args.path)
    if not os.path.isdir(skin_path):
        return fail(f"{skin_path} is not a directory", args.json)

    overrides = overrides_from(args)

    from kdk import update
    lookup = update.Lookup() if update.cli_wanted(args) else None

    if args.json or args.quiet:
        result = validate_skin(skin_path, config_overrides=overrides, isolated=args.isolated, parallel=True)
    else:
        from kdk.output.progress import RunProgress
        with RunProgress(skin_path, len(CHECK_SEQUENCE)) as bar:
            result = validate_skin(skin_path, config_overrides=overrides, isolated=args.isolated,
                                   online=update.at_terminal(args), parallel=True, progress_callback=bar.update)

    if result["error"]:
        return fail(result["error"], args.json)

    save_run(skin_path, result, result["issues"])
    issues = visible_issues(result["issues"], args)

    if args.json:
        payload = render_json(result, issues)
        text = json.dumps(payload, indent=2)
        if args.output:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(text + "\n")
            print(f"Written: {args.output}", file=sys.stderr)
        else:
            print(text)
        return exit_code(issues, args)

    from kdk.output.browse import browse
    from kdk.output.payload import unmuted
    from kdk.output.render import console, render_github, render_issues, render_summary

    listed = unmuted(issues)
    if args.github:
        render_github(listed)

    render_summary(result, issues)

    if args.report or args.output:
        report_path = save_report(result, args.output)
        console.print(f"  [dim]Report saved: {report_path}[/]")
        console.print()

    if listed and not args.quiet:
        interactive = console.is_terminal and not args.list and sys.stdin.isatty()
        if interactive:
            browse(listed, skin_path)
        else:
            render_issues(listed, skin_path)

    newer = lookup.wait(1.0) if lookup else None
    if newer:
        from kdk import __version__
        print(f"kdk {newer} is available, this is {__version__}; {update.upgrade_hint()}", file=sys.stderr)

    return exit_code(issues, args)


def cmd_issues(args):
    """Show the issues of the last validate run of a skin; returns the exit code."""
    from kdk.output.cache import load as load_run
    from kdk.output.payload import render_json

    skin_path = os.path.abspath(args.path)
    run = load_run(skin_path)
    if not run:
        return fail(f"No cached run for {skin_path} - run 'kdk validate' first", args.json)

    issues = visible_issues(run["issues"], args)

    if args.json:
        print(json.dumps(render_json(run, issues), indent=2))
        return exit_code(issues, args)

    from kdk.output.browse import browse
    from kdk.output.payload import unmuted
    from kdk.output.render import console, render_github, render_issues, render_summary

    listed = unmuted(issues)
    if args.github:
        render_github(listed)

    console.print()
    console.print(f"  [bold]{run['skin_name']}[/]  [dim]validated {run['timestamp']}[/]")
    console.print()

    if args.browse and console.is_terminal and sys.stdin.isatty():
        browse(listed, skin_path)
    else:
        render_issues(listed, skin_path)

    if args.summary:
        render_summary(run, issues)

    return exit_code(issues, args)


def compare_side(path, args):
    """Payload and error for one side: a saved `validate --json` run, or the skin validated now."""
    from kdk.core import validate_skin
    from kdk.output.payload import render_json

    path = os.path.abspath(path)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                run = json.load(f)
        except (OSError, ValueError) as e:
            return None, f"{path} is not a saved kdk run: {e}"
        if not isinstance(run, dict) or "categories" not in run:
            return None, f"{path} is not a saved kdk run"
        return run, None
    if not os.path.isdir(path):
        return None, f"{path} is neither a skin folder nor a saved run"
    result = validate_skin(path, config_overrides=overrides_from(args), isolated=args.isolated, parallel=True)
    if result["error"]:
        return None, result["error"]
    return render_json(result, visible_issues(result["issues"], args)), None


def cmd_compare(args):
    """Compare head with base or none; returns 1 on a new non-hint finding, 0 when asked."""
    from kdk.output.compare import compare, mismatch

    if len(args.paths) > 2:
        return fail("compare takes a head, or a base and a head", args.json)
    base_path, head_path = (None, args.paths[0]) if len(args.paths) == 1 else args.paths

    head, error = compare_side(head_path, args)
    if error:
        return fail(error, args.json)
    base = None
    if base_path:
        base, error = compare_side(base_path, args)
        if error:
            return fail(error, args.json)
        error = mismatch(base, head)
        if error:
            return fail(error, args.json)

    payload = compare(base, head)
    if args.json:
        text = json.dumps(payload, indent=2)
        if args.output:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(text + "\n")
            print(f"Written: {args.output}", file=sys.stderr)
        else:
            print(text)
    else:
        from kdk.output.render import render_compare
        render_compare(payload)
    blocking = any(row["status"] == "new" and row["severity"] != "hint" for row in payload["rows"])
    return 0 if args.exit_zero or not blocking else 1


def cmd_rules(args):
    """Print every rule id with what it reports, as the JSON payload when asked; returns 0."""
    from kdk.output.payload import render_rules

    payload = render_rules()
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    from rich.markup import escape

    from kdk.output.render import console

    width = max(len(rule["id"]) for rule in payload["rules"])
    for rule in payload["rules"]:
        console.print(f"  [cyan]{rule['id']:<{width}}[/]  {escape(rule['description'])}")
    return 0


def cmd_textures_pack(args):
    """Pack a folder's images into a bundle; returns 0, 1 when some were left out, 2 on failure."""
    from kdk import xbt

    hint = xbt.missing_libraries()
    if hint:
        return fail(f"Packing textures needs Pillow and lzallright: {hint}", False)
    folder = os.path.abspath(args.folder)
    if not os.path.isdir(folder):
        return fail(f"{folder} is not a folder", False)
    bundle = os.path.abspath(args.output or os.path.join(folder, "Textures.xbt"))
    result = xbt.pack(folder, bundle)
    print(f"Packed {len(result.packed)} images into {bundle}")
    if result.duplicates:
        print(f"  {result.duplicates} identical to another image, stored once")
    for rel in result.unreadable:
        print(f"  left out, unreadable or its lowercase name taken: {rel}")
    return 1 if result.unreadable else 0


def cmd_textures_unpack(args):
    """Unpack a bundle into image files; returns 0, 1 when some were unreadable, 2 on failure."""
    from kdk import xbt

    hint = xbt.missing_libraries()
    if hint:
        return fail(f"Unpacking textures needs Pillow and lzallright: {hint}", False)
    bundle = os.path.abspath(args.bundle)
    folder = os.path.abspath(args.output or os.path.splitext(os.path.basename(bundle))[0])
    skin = xbt.skin_of(bundle)
    try:
        result = xbt.unpack(bundle, folder, xbt.media_names(skin) if skin else None, overwrite=args.overwrite)
    except (OSError, ValueError) as e:
        return fail(str(e), False)
    print(f"Unpacked {len(result.written)} textures into {folder}")
    if result.recased:
        print(f"  {result.recased} names took their case from the skin's XML; the rest stay lowercase")
    if result.kept:
        print(f"  {len(result.kept)} files already there were kept; --overwrite replaces them")
    for path in result.unreadable:
        print(f"  not unpacked: {path}")
    return 1 if result.unreadable else 0


def add_filters(parser):
    """Add the flags shared by `validate` and `issues`."""
    from kdk.libs.validation.constants import SEVERITIES

    parser.add_argument("--severity", choices=SEVERITIES,
                        help="Only show issues of this severity")
    parser.add_argument("--category", help="Only show categories matching this text (e.g. fonts)")
    parser.add_argument("--show-include-warnings", action="store_true",
                        help="Include warnings that come from include content (hidden by default)")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero on warnings too, not just errors")
    parser.add_argument("--exit-zero", action="store_true",
                        help="Exit 0 whenever the run finishes, issues or not; 2 still means kdk failed")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of the terminal view")
    parser.add_argument("--github", action="store_true",
                        help="Emit GitHub Actions annotations so CI shows each issue inline")


def main():
    """Run the subcommand given; returns its exit code, 2 if none was given or it crashed."""
    # a worker process of the packaged binary starts here and must not run the command again
    multiprocessing.freeze_support()
    from kdk.libs.addon.addon import Addon

    parser = Parser(
        prog="kdk",
        description="KDK - Kodi skin and add-on validation tool (CLI). kdk-gui opens the GUI, which checks skins.",
    )
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")

    subparsers = parser.add_subparsers(dest="command")

    p_validate = subparsers.add_parser("validate", help="Validate a Kodi skin")
    # SUPPRESS so omitting it here keeps the same flag given before the subcommand
    p_validate.add_argument("--debug", action="store_true", default=argparse.SUPPRESS,
                            help="Enable debug logging")
    p_validate.add_argument("path", nargs="?", default=".", help="Path to the skin addon directory")
    p_validate.add_argument("--quiet", "-q", action="store_true", help="Summary only, no issue list")
    p_validate.add_argument("--list", action="store_true", help="Print every issue instead of the picker")
    p_validate.add_argument("--report", action="store_true", help="Also save the full text report")
    p_validate.add_argument("--output", "-o", help="Write output to this path")
    p_validate.add_argument("--language", help="Language code (e.g. resource.language.en_gb)")
    p_validate.add_argument("--kodi-path", help="Path to Kodi installation")
    p_validate.add_argument("--release", choices=[r["name"] for r in Addon.RELEASES],
                            help="Kodi release to check against, instead of the one addon.xml gives")
    p_validate.add_argument("--index", metavar="DIR",
                            help="Folder holding <release>.xml.gz, the Kodi repo's add-on list to check imports against")
    p_validate.add_argument("--isolated", action="store_true",
                            help="Ignore the user config and the skin's .kdk.json")
    add_filters(p_validate)
    p_validate.set_defaults(func=cmd_validate)

    p_issues = subparsers.add_parser("issues", help="Show issues from the last validate run")
    p_issues.add_argument("--debug", action="store_true", default=argparse.SUPPRESS,
                          help="Enable debug logging")
    p_issues.add_argument("path", nargs="?", default=".", help="Path to the skin addon directory")
    p_issues.add_argument("--browse", action="store_true", help="Pick a category instead of printing everything")
    p_issues.add_argument("--summary", action="store_true", help="Append the per-category summary")
    add_filters(p_issues)
    p_issues.set_defaults(func=cmd_issues)

    p_compare = subparsers.add_parser("compare", help="Show what a head run adds, mutes or fixes against a base")
    p_compare.add_argument("--debug", action="store_true", default=argparse.SUPPRESS,
                           help="Enable debug logging")
    p_compare.add_argument("paths", nargs="+", metavar="path",
                           help="Base and head, or only head for a new skin; each a skin folder or a saved run")
    p_compare.add_argument("--output", "-o", help="Write the JSON to this path")
    p_compare.add_argument("--language", help="Language code (e.g. resource.language.en_gb)")
    p_compare.add_argument("--kodi-path", help="Path to Kodi installation")
    p_compare.add_argument("--release", choices=[r["name"] for r in Addon.RELEASES],
                           help="Kodi release to check against, instead of the one addon.xml gives")
    p_compare.add_argument("--index", metavar="DIR",
                           help="Folder holding <release>.xml.gz, the Kodi repo's add-on list to check imports against")
    p_compare.add_argument("--isolated", action="store_true",
                           help="Ignore the user config and the skin's .kdk.json")
    p_compare.add_argument("--show-include-warnings", action="store_true",
                           help="Include warnings that come from include content (hidden by default)")
    p_compare.add_argument("--exit-zero", action="store_true",
                           help="Exit 0 whenever the run finishes, new findings or not; 2 still means kdk failed")
    p_compare.add_argument("--json", action="store_true", help="Output JSON instead of the terminal view")
    p_compare.set_defaults(func=cmd_compare, severity=None, category=None)

    p_rules = subparsers.add_parser("rules", help="List every rule id with what it reports")
    p_rules.add_argument("--json", action="store_true", help="Output JSON instead of the terminal view")
    p_rules.set_defaults(func=cmd_rules)

    p_textures = subparsers.add_parser("textures", help="Pack images into a Textures.xbt, or unpack one")
    textures = p_textures.add_subparsers(dest="textures_command")
    p_textures.set_defaults(func=lambda _args: fail("name a textures command: pack or unpack", False), json=False)
    p_pack = textures.add_parser("pack", help="Pack every PNG, JPG and GIF under a folder into a bundle")
    p_pack.add_argument("folder", help="Folder of images, usually the skin's media folder")
    p_pack.add_argument("--output", "-o", help="Bundle to write (default: Textures.xbt inside the folder)")
    p_pack.set_defaults(func=cmd_textures_pack, json=False)
    p_unpack = textures.add_parser("unpack", help="Unpack a bundle back into image files")
    p_unpack.add_argument("bundle", help="The .xbt file to unpack")
    p_unpack.add_argument("--output", "-o", help="Folder to unpack into (default: the bundle's name, here)")
    p_unpack.add_argument("--overwrite", action="store_true", help="Replace files already in the folder")
    p_unpack.set_defaults(func=cmd_textures_unpack, json=False)

    from kdk.addoncheck.cli import add_parser as add_addon_parser
    add_addon_parser(subparsers)

    args = parser.parse_args()

    from kdk.output.logs import quiet_engine_logging
    quiet_engine_logging(args.debug)

    if not args.command:
        parser.print_help(sys.stderr)
        return FAILED

    try:
        return args.func(args)
    except Exception as e:
        traceback.print_exc()
        return fail(f"kdk crashed: {e!r}", args.json)


if __name__ == "__main__":
    sys.exit(main())

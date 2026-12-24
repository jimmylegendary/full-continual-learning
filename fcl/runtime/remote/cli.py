"""원격 도구의 명령 인자 해석."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path

from fcl.runtime.args import StrictParser, command_words
from fcl.runtime.remote import bootstrap as bootstrap_module
from fcl.runtime.remote import inspection, jobs
from fcl.runtime.remote.connection import (
    DEFAULT_REMOTE_DIR,
    ENV_PREFIX,
    RemoteError,
    Runner,
    UsageError,
    resolve_connection,
    subprocess_runner,
)


def build_parser() -> argparse.ArgumentParser:
    connection = StrictParser(add_help=False)
    group = connection.add_argument_group("connection (or environment variables)")
    for flag, text in (
        ("--host", "host name or IPv4 address"),
        ("--port", "SSH port"),
        ("--user", "remote user"),
        ("--key-file", "SSH private key file"),
        ("--known-hosts", "known_hosts file for this instance"),
    ):
        variable = ENV_PREFIX + flag.lstrip("-").replace("-", "_").upper()
        group.add_argument(flag, help=f"{text} [{variable}]")
    group.add_argument(
        "--remote-dir", dest="dir",
        help=f"work folder on the instance [{ENV_PREFIX}DIR] (default: {DEFAULT_REMOTE_DIR})",
    )
    group.add_argument(
        "--accept-new-host-key", action="store_true",
        help="record the key of a first-seen host in known_hosts instead of refusing",
    )
    results_help = f"local results folder [{ENV_PREFIX}RESULTS_DIR]"

    parser = StrictParser(
        prog="python -m fcl.runtime.remote",
        description="Work on an existing instance over SSH. It never creates or ends one.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    commands.add_parser(
        "inspect", parents=[connection],
        help="show OS, CPU, memory, free disk and GPU before anything is installed",
        description="Print one JSON object about an instance that need not be prepared: OS, CPU, "
        "memory, free disk of the home folder, GPUs and driver, and whether rsync and curl are "
        "there. It creates nothing on the instance and needs no Python there. A value that "
        "cannot be known is null.",
    )

    boot = commands.add_parser(
        "bootstrap", parents=[connection],
        help="install uv, sync the clean HEAD, uv sync, record facts, fetch pinned models",
        description="Prepare an existing instance. 한 원격 작업 폴더에 준비는 한 번에 하나: "
        "run only one bootstrap at a time per remote work folder. Two that overlap do not "
        "block each other and can leave a success marker that does not match what is installed. "
        "Each step prints how many seconds it took; the last line is a JSON object with the "
        "commit, the content hash and the steps.",
    )
    boot.add_argument("--variant", required=True, choices=bootstrap_module.VARIANTS)
    boot.add_argument("--repo", default=".", help="repository to send (default: .)")
    boot.add_argument(
        "--model", action="append", default=[],
        help="Hugging Face model as <org>/<name>@<commit>; repeatable",
    )
    boot.add_argument(
        "--model-file-pattern", action="append", default=[],
        help="replace the default file patterns; repeatable",
    )
    boot.add_argument("--uv-version", default=bootstrap_module.DEFAULT_UV_VERSION)
    boot.add_argument("--results-dir", help=results_help + " (optional: copy facts back)")

    run = commands.add_parser(
        "run", parents=[connection], help="start a command as a detached job",
        description="Start a command as a detached job on the code that bootstrap finished. "
        "The command must write its results under $FCL_RESULTS_DIR; files written anywhere "
        "else are not fetched. It must not write into the code folder (the next run is refused "
        "if it does) and must not be started with setsid.",
    )
    run.add_argument("--run-id", required=True)
    run.add_argument(
        "--expect", action="append", default=[], metavar="PATH",
        help="file that must be in $FCL_RESULTS_DIR when the command ends, else the run is "
        "INVALID; relative path, repeatable",
    )
    run.add_argument("job", nargs=argparse.REMAINDER, metavar="-- COMMAND ...")

    status = commands.add_parser(
        "status", parents=[connection], help="show the end marker and the log tail"
    )
    status.add_argument("--run-id", required=True)
    status.add_argument("--tail", type=int, default=20)

    fetch = commands.add_parser(
        "fetch", parents=[connection],
        help="copy a finished run and check every file against DONE",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Copy a finished run and check every file against DONE.\n"
        "The transfer compares files by content (rsync --checksum), so a file left over\n"
        "from an earlier attempt with the same size and time is replaced.\n"
        "The report keeps two answers apart: copy_ok (the copy matches DONE) and\n"
        "run_status (how the run ended: OK, FAILED or INVALID).",
        epilog="exit code:\n"
        "  0: the copy matches DONE and the run is OK\n"
        "  3: the copy matches DONE but the run is not OK\n"
        "  1: the copy does not match DONE or there is no DONE (or the transfer failed)\n"
        "  2: bad arguments",
    )
    fetch.add_argument("--run-id", required=True)
    fetch.add_argument("--results-dir", help=results_help)
    return parser


def _results_dir(options: argparse.Namespace, environ: Mapping[str, str]) -> Path | None:
    value = options.results_dir or environ.get(ENV_PREFIX + "RESULTS_DIR")
    return Path(value).expanduser().resolve() if value else None


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    runner: Runner = subprocess_runner,
) -> int:
    parser = build_parser()
    options = parser.parse_args(argv)
    environ = os.environ if environ is None else environ
    try:
        connection = resolve_connection(options, environ)
        if options.command == "inspect":
            print(json.dumps(inspection.inspect(connection, runner), indent=2))
        elif options.command == "bootstrap":
            source, steps = bootstrap_module.bootstrap(
                connection, runner, repo=options.repo, variant=options.variant,
                models=options.model, patterns=options.model_file_pattern,
                uv_version=options.uv_version,
                results_dir=_results_dir(options, environ),
            )
            print(json.dumps({"commit": source.commit, "content_sha256": source.content_sha256,
                              "steps": steps}))
        elif options.command == "run":
            command = command_words(parser, options.job)
            pid = jobs.launch(connection, runner, options.run_id, command, options.expect)
            print(json.dumps({"run_id": options.run_id, "pid": pid}))
        elif options.command == "status":
            print(jobs.status(connection, runner, options.run_id, options.tail), end="")
        else:
            results_dir = _results_dir(options, environ)
            if results_dir is None:
                raise UsageError(
                    f"missing local folder: --results-dir ({ENV_PREFIX}RESULTS_DIR)"
                )
            report = jobs.fetch(connection, runner, options.run_id, results_dir)
            print(json.dumps(report, indent=2))
            if not report["copy_ok"]:
                print("fetch failed: the copy does not match DONE", file=sys.stderr)
                return 1
            if report["run_status"] != "OK":
                print(
                    f"the copy matches DONE, but the run ended as {report['run_status']}",
                    file=sys.stderr,
                )
                return 3
    except UsageError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except RemoteError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0

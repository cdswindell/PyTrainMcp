"""Shared, bounded PyTrain startup options for the standalone launchers."""

import argparse


def add_connection_options(parser: argparse.ArgumentParser, *, require_mode: bool) -> None:
    modes = parser.add_mutually_exclusive_group(required=require_mode)
    modes.add_argument("-demo", "--demo", action="store_true", help="Use a simulated layout.")
    modes.add_argument(
        "-client",
        "--client",
        "-discover",
        "--discover",
        dest="discover",
        action="store_true",
        help="Discover an existing PyTrain server on the local network (client mode).",
    )
    modes.add_argument(
        "-server",
        "--server",
        metavar="HOST[:PORT]",
        help="Connect to an existing PyTrain server (client mode).",
    )
    modes.add_argument(
        "-base",
        "--base",
        metavar="IP[:PORT]",
        nargs="?",
        const="",
        help="Start server mode using the specified Base or discover it if omitted.",
    )
    parser.add_argument(
        "-ser2", "--ser2", action="store_true", help="Also attach LCS SER2 in Base server mode."
    )
    parser.add_argument(
        "-echo", "--echo", action="store_true", help="Echo received PyTrain commands."
    )
    parser.add_argument(
        "-debug", "--debug", action="store_true", help="Enable native PyTrain debug logging."
    )


def finalize_connection_options(
    parser: argparse.ArgumentParser, args: argparse.Namespace, *, default_client: bool
) -> argparse.Namespace:
    if args.ser2 and args.base is None:
        parser.error("-ser2 requires -base (PyTrain server mode).")
    if args.demo and (args.echo or args.debug):
        parser.error("-echo and -debug require a native PyTrain runtime; use --trace in demo chat.")
    if default_client and not (
        args.demo or args.discover or args.server is not None or args.base is not None
    ):
        args.discover = True
    return args

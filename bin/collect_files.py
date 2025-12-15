#!/usr/bin/env python3
import argparse
import os
import fnmatch
import re


def collect_files(root_dir, pattern):
    """Yield full paths of files under root_dir matching the glob pattern."""
    for dirpath, dirnames, filenames in os.walk(root_dir):
        # Sort for deterministic output
        dirnames.sort()
        filenames.sort()

        for filename in filenames:
            if fnmatch.fnmatch(filename, pattern):
                yield os.path.join(dirpath, filename)


def parse_size(size_str):
    """
    Parse a human-friendly size string into bytes.

    Examples:
        "1000" -> 1000
        "500K" -> 500 * 1024
        "1M"   -> 1 * 1024 * 1024
        "2G"   -> 2 * 1024 * 1024 * 1024
    """
    s = size_str.strip()
    m = re.fullmatch(r"(\d+)([KkMmGg]?)", s)
    if not m:
        raise argparse.ArgumentTypeError(
            f"Invalid size '{size_str}'. Use forms like 1000, 500K, 1M, 2G."
        )

    value = int(m.group(1))
    suffix = m.group(2).upper()

    if suffix == "K":
        value *= 1024
    elif suffix == "M":
        value *= 1024 ** 2
    elif suffix == "G":
        value *= 1024 ** 3

    return value


class ChunkedWriter:
    """
    Write text to one or more files, splitting when size exceeds max_bytes.

    - If max_bytes is None: write everything to base_path.
    - If max_bytes is set: write to base_path with -N before the extension:
      e.g. base.md -> base-1.md, base-2.md, ...
    """

    def __init__(self, base_path, max_bytes=None, encoding="utf-8"):
        self.base_path = base_path
        self.max_bytes = max_bytes
        self.encoding = encoding

        self.index = 1
        self.current_file = None
        self.current_size = 0  # bytes written to current file

        self._open_new_file()

    def _current_path(self):
        if self.max_bytes is None:
            # Single file mode: just use the base path
            return self.base_path

        # Split base_path into "root" and extension, then append -<index>
        root, ext = os.path.splitext(self.base_path)
        return f"{root}-{self.index}{ext}"

    def _open_new_file(self):
        if self.current_file:
            self.current_file.close()

        path = self._current_path()
        self.current_file = open(path, "w", encoding=self.encoding)
        self.current_size = 0

    def write(self, text):
        """
        Write a chunk of text. If max_bytes is set and adding this text would
        exceed the limit (and the current file already has content), roll to a
        new file first.

        Note: If a single 'text' chunk is larger than max_bytes by itself,
        it will still be written into a single file (i.e., that file may be
        larger than max_bytes).
        """
        if self.max_bytes is None:
            self.current_file.write(text)
            return

        data = text.encode(self.encoding)
        size = len(data)

        if self.current_size > 0 and self.current_size + size > self.max_bytes:
            # Start a new chunk/file
            self.index += 1
            self._open_new_file()

        self.current_file.write(text)
        self.current_size += size

    def close(self):
        if self.current_file:
            self.current_file.close()
            self.current_file = None


def write_markdown(base_output, files, root_dir, max_bytes=None, url_prefix=""):
    writer = ChunkedWriter(base_output, max_bytes=max_bytes)

    try:
        for filepath in files:
            rel_path = os.path.relpath(filepath, root_dir)
            display_path = rel_path
            if url_prefix:
                display_path = f"{url_prefix}{rel_path}"

            # Read file contents
            with open(filepath, "r", encoding="utf-8", errors="replace") as f:
                contents = f.read()

            # Build one markdown "entry" per file so we never split in the middle of a file
            entry = (
                f"## {display_path}\n\n"
                f"```text\n"
                f"{contents}\n"
                f"```\n\n"
            )

            writer.write(entry)
    finally:
        writer.close()


def write_list(files, root_dir, url_prefix="", output_path=None, consolidate=None):
    """
    Write just a list of filenames (optionally url-prefixed).

    - If output_path is None: write to stdout.
    - Else: write to the specified file.
    - If consolidate is set to N, insert a blank line after every N entries.
    """
    if consolidate is not None and consolidate <= 0:
        raise ValueError("--consolidate must be a positive integer")

    lines = []
    for filepath in files:
        rel_path = os.path.relpath(filepath, root_dir)
        display_path = f"{url_prefix}{rel_path}" if url_prefix else rel_path
        lines.append(display_path)

    if output_path is None:
        writer = None  # use print()
    else:
        writer = open(output_path, "w", encoding="utf-8")

    try:
        target = writer.write if writer is not None else None

        for i, line in enumerate(lines, start=1):
            if writer is None:
                print(line)
            else:
                target(line + "\n")

            if consolidate and i % consolidate == 0:
                if writer is None:
                    print()
                else:
                    target("\n")
    finally:
        if writer is not None:
            writer.close()


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Recurse a directory and dump matching files into one or more "
            "Markdown files, or just list them."
        )
    )
    parser.add_argument(
        "output",
        nargs="?",
        default=None,
        help=(
            "Base output markdown filename (e.g. collected.md). "
            "If --max-size is used, files like collected-1.md, collected-2.md, ... are created. "
            "If --list is used and this is omitted, the list is printed to stdout."
        ),
    )
    parser.add_argument(
        "pattern",
        help="Glob pattern for filenames (e.g. '*.rs', '*.py')",
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=".",
        help="Root directory to start recursion (default: current directory)",
    )
    parser.add_argument(
        "--max-size",
        type=parse_size,
        default=None,
        help=(
            "Maximum size per output file (markdown mode only). "
            "Accepts plain bytes or suffixes K, M, G.\n"
            "Examples: --max-size 1048576, --max-size 1M, --max-size 500K"
        ),
    )
    parser.add_argument(
        "--url-prefix",
        default="",
        help=(
            "String to prepend to each filename when outputting. "
            "Useful for turning paths into URLs, e.g. 'https://example.com/repo/'."
        ),
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help=(
            "Only output a list of matching filenames (optionally url-prefixed). "
            "No markdown, no source contents. "
            "If 'output' is omitted, the list is written to stdout."
        ),
    )
    parser.add_argument(
        "--consolidate",
        type=int,
        default=None,
        help=(
            "In --list mode, group output into blocks of N entries separated by a blank line. "
            "Useful when a consumer can only handle a limited number of URLs at once."
        ),
    )

    args = parser.parse_args()

    files = list(collect_files(args.root, args.pattern))

    # List mode
    if args.list:
        if args.max_size is not None:
            parser.error("--max-size cannot be used with --list")

        write_list(
            files,
            args.root,
            url_prefix=args.url_prefix,
            output_path=args.output,
            consolidate=args.consolidate,
        )
        return

    # Markdown mode: require an output filename
    if args.output is None:
        parser.error("output filename is required unless --list is used")

    write_markdown(
        args.output,
        files,
        args.root,
        max_bytes=args.max_size,
        url_prefix=args.url_prefix,
    )


if __name__ == "__main__":
    main()

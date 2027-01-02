"""Export a complete approved evidence packet from a local workspace."""

import argparse
from dataclasses import asdict
import json
import sys

from src import canon, context


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--strategy", required=True, choices=["full"])
    parser.add_argument("--question", required=True)
    parser.add_argument("--max-chars", type=int, default=context.DEFAULT_MAX_CHARS,
                        help="Maximum Unicode characters in the complete packet (default: %(default)s)")
    args = parser.parse_args(argv)
    try:
        packet = context.full_context(canon.resolve(args.root), args.question, args.max_chars)
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        print(f"Evidence configuration error: {exc}", file=sys.stderr)
        return 2
    if packet.status == "over_budget":
        print(json.dumps(asdict(packet), ensure_ascii=False))
        return 1
    print(packet.text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())

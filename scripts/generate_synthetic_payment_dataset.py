"""Generate a small offline synthetic payment dataset, or configured counts."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.synthetic_payment_dataset.export import export_dataset
from scripts.synthetic_payment_dataset.source import PILOT_COUNTS, TARGET_COUNTS


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New output directory; existing paths are never overwritten.")
    parser.add_argument("--seed", type=int, default=20261129)
    parser.add_argument("--target-counts", action="store_true", help="Use the planned 1,000-case targets instead of the default small pilot.")
    parser.add_argument("--count", action="append", default=[], metavar="SCENARIO=N", help="Override an individual scenario count.")
    args = parser.parse_args()
    counts = dict(TARGET_COUNTS if args.target_counts else PILOT_COUNTS)
    for override in args.count:
        try:
            name, value = override.split("=", 1)
            if name not in counts:
                raise ValueError(f"unknown scenario {name!r}")
            counts[name] = int(value)
        except ValueError as exc:
            parser.error(f"Invalid --count {override!r}: {exc}")
    manifest = export_dataset(args.output, counts, args.seed)
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

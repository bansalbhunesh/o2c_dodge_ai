"""
explore_data.py — SAP Order-to-Cash Dataset Explorer
=====================================================
Loads all JSONL entity folders, prints column names, dtypes,
null counts, basic stats, and sample rows for each.

Usage
-----
  python explore_data.py                         # defaults to ./data
  python explore_data.py --data-dir /path/to/sap-o2c-data
  python explore_data.py --entity sales_order_headers
  python explore_data.py --sample 10 --no-stats
  python explore_data.py --output report.txt

Options
-------
  --data-dir     Root folder containing entity sub-folders  [./data]
  --entity       Explore one entity only
  --sample       Number of sample rows to show              [3]
  --no-stats     Skip numeric describe() block
  --output       Tee output to a text file as well
"""

import argparse
import glob
import json
import os
import sys
import textwrap
from pathlib import Path
from typing import Optional

import pandas as pd


# ── Formatting helpers ────────────────────────────────────────────────────────

SEP_WIDE  = "=" * 72
SEP_THIN  = "─" * 72
INDENT    = "  "


def _print(*args, file=None, **kwargs):
    """Print to stdout (and optionally a file)."""
    print(*args, **kwargs)
    if file:
        print(*args, file=file, **kwargs)


def section(title: str, file=None):
    _print(f"\n{SEP_WIDE}", file=file)
    _print(f"  {title}", file=file)
    _print(SEP_WIDE, file=file)


def subsection(title: str, file=None):
    _print(f"\n{INDENT}{title}", file=file)
    _print(f"{INDENT}{SEP_THIN}", file=file)


# ── Data loading ──────────────────────────────────────────────────────────────

def load_entity(entity_dir: Path) -> pd.DataFrame:
    """
    Merge all *.jsonl part-files inside an entity folder into one DataFrame.
    Each line is a JSON object (SAP delta-lake style partitioned export).
    """
    files = sorted(entity_dir.glob("*.jsonl"))
    if not files:
        return pd.DataFrame()

    frames = []
    for f in files:
        rows = []
        with open(f, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        if rows:
            frames.append(pd.DataFrame(rows))

    if not frames:
        return pd.DataFrame()

    df = pd.concat(frames, ignore_index=True)

    # Flatten nested dicts/lists before type inference
    # SAP time fields arrive as {"hours": H, "minutes": M, "seconds": S}
    for col in df.columns:
        sample = df[col].dropna()
        if sample.empty:
            continue
        first = sample.iloc[0]
        if isinstance(first, dict):
            # Recognise SAP time structs and convert to HH:MM:SS string
            if set(first.keys()) <= {"hours", "minutes", "seconds", "nanoSeconds"}:
                def _to_time(v):
                    if not isinstance(v, dict):
                        return v
                    h = v.get("hours", 0) or 0
                    m = v.get("minutes", 0) or 0
                    s = v.get("seconds", 0) or 0
                    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}"
                df[col] = df[col].apply(lambda v: _to_time(v) if isinstance(v, dict) else v)
            else:
                # Generic dict — stringify so nunique/describe still work
                df[col] = df[col].apply(lambda v: json.dumps(v) if isinstance(v, dict) else v)
        elif isinstance(first, list):
            df[col] = df[col].apply(lambda v: json.dumps(v) if isinstance(v, list) else v)

    # Best-effort type inference: try to downcast string columns
    for col in df.select_dtypes(include=["object", "str"]).columns:
        # Try numeric
        converted = pd.to_numeric(df[col], errors="coerce")
        if converted.notna().sum() / max(len(df), 1) > 0.8:
            df[col] = converted
            continue
        # Try datetime (date-looking strings)
        if df[col].dropna().astype(str).str.match(r"^\d{4}-\d{2}-\d{2}").any():
            try:
                df[col] = pd.to_datetime(df[col], errors="coerce")
            except Exception:
                pass

    return df


def discover_entities(data_dir: Path) -> dict[str, Path]:
    """Return {entity_name: folder_path} for all sub-folders that contain JSONL files."""
    entities = {}
    for sub in sorted(data_dir.iterdir()):
        if sub.is_dir() and list(sub.glob("*.jsonl")):
            entities[sub.name] = sub
    return entities


# ── Per-entity report ─────────────────────────────────────────────────────────

def report_entity(
    name: str,
    df: pd.DataFrame,
    sample_n: int = 3,
    show_stats: bool = True,
    file=None,
):
    section(f"ENTITY: {name}  ({len(df):,} rows × {len(df.columns)} columns)", file=file)

    if df.empty:
        _print(f"{INDENT}[empty — no rows loaded]", file=file)
        return

    # ── 1. Column overview ────────────────────────────────────────────────────
    subsection("Column overview", file=file)
    null_counts = df.isnull().sum()
    null_pct    = (null_counts / len(df) * 100).round(1)
    unique_cts  = df.nunique()

    col_width = max(len(c) for c in df.columns) + 2
    header = (
        f"{INDENT}{'COLUMN':<{col_width}}"
        f"{'DTYPE':<15}"
        f"{'NULLS':>8}"
        f"{'NULL%':>8}"
        f"{'UNIQUE':>8}"
    )
    _print(header, file=file)
    _print(f"{INDENT}{'-' * (col_width + 39)}", file=file)
    for col in df.columns:
        _print(
            f"{INDENT}{col:<{col_width}}"
            f"{str(df[col].dtype):<15}"
            f"{null_counts[col]:>8,}"
            f"{null_pct[col]:>7.1f}%"
            f"{unique_cts[col]:>8,}",
            file=file,
        )

    # ── 2. Numeric stats ──────────────────────────────────────────────────────
    if show_stats:
        num_cols = df.select_dtypes(include="number").columns.tolist()
        if num_cols:
            subsection("Numeric statistics", file=file)
            stats = df[num_cols].describe().T
            stats.index.name = "column"
            _print(stats.to_string(float_format=lambda x: f"{x:,.2f}"), file=file)

    # ── 3. Categorical previews ───────────────────────────────────────────────
    cat_cols = df.select_dtypes(include=["object", "str"]).columns.tolist()
    low_card  = [c for c in cat_cols if df[c].nunique() <= 12]
    if low_card:
        subsection("Categorical value counts (≤12 unique values)", file=file)
        for col in low_card:
            counts = df[col].value_counts(dropna=False).head(12)
            vals   = ", ".join(f"{v!r}({n})" for v, n in counts.items())
            wrapped = textwrap.fill(
                vals,
                width=68,
                initial_indent=f"{INDENT}  ",
                subsequent_indent=f"{INDENT}    ",
            )
            _print(f"{INDENT}{col}:", file=file)
            _print(wrapped, file=file)

    # ── 4. Date range ─────────────────────────────────────────────────────────
    date_cols = df.select_dtypes(include=["datetime64[ns]", "datetime64[ns, UTC]"]).columns.tolist()
    if date_cols:
        subsection("Date ranges", file=file)
        for col in date_cols:
            non_null = df[col].dropna()
            if not non_null.empty:
                _print(
                    f"{INDENT}{col}: {non_null.min().date()} → {non_null.max().date()}",
                    file=file,
                )

    # ── 5. Sample rows ────────────────────────────────────────────────────────
    subsection(f"Sample rows (first {min(sample_n, len(df))})", file=file)
    sample_df = df.head(sample_n)
    # Transpose for readability when there are many columns
    if len(df.columns) > 8:
        for i, (_, row) in enumerate(sample_df.iterrows()):
            _print(f"{INDENT}Row {i}:", file=file)
            for col, val in row.items():
                _print(f"{INDENT}  {col:<40} {val}", file=file)
            if i < len(sample_df) - 1:
                _print(f"{INDENT}  {'·' * 40}", file=file)
    else:
        pd.set_option("display.max_colwidth", 40)
        pd.set_option("display.width", 120)
        _print(sample_df.to_string(index=False), file=file)


# ── Summary table ─────────────────────────────────────────────────────────────

def print_summary(entities: dict[str, pd.DataFrame], file=None):
    section("DATASET SUMMARY", file=file)
    name_w = max(len(n) for n in entities) + 2
    _print(
        f"{INDENT}{'ENTITY':<{name_w}}"
        f"{'ROWS':>8}"
        f"{'COLS':>6}"
        f"{'NULLS':>8}"
        f"{'NULL%':>8}",
        file=file,
    )
    _print(f"{INDENT}{'-' * (name_w + 30)}", file=file)
    for name, df in entities.items():
        if df.empty:
            _print(f"{INDENT}{name:<{name_w}}{'[empty]':>8}", file=file)
            continue
        total_cells = df.size
        null_cells  = df.isnull().sum().sum()
        null_pct    = null_cells / total_cells * 100 if total_cells else 0
        _print(
            f"{INDENT}{name:<{name_w}}"
            f"{len(df):>8,}"
            f"{len(df.columns):>6}"
            f"{null_cells:>8,}"
            f"{null_pct:>7.1f}%",
            file=file,
        )
    _print("", file=file)


# ── CLI ───────────────────────────────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="Explore SAP O2C JSONL datasets.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--data-dir",
        default="data",
        help="Root folder with entity sub-folders (default: ./data)",
    )
    parser.add_argument(
        "--entity",
        default=None,
        help="Explore a single entity by name",
    )
    parser.add_argument(
        "--sample",
        type=int,
        default=3,
        help="Number of sample rows to print per entity (default: 3)",
    )
    parser.add_argument(
        "--no-stats",
        action="store_true",
        help="Skip the numeric describe() block",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Also write report to this file",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    data_dir = Path(args.data_dir)

    if not data_dir.exists():
        print(f"ERROR: data directory not found: {data_dir}", file=sys.stderr)
        print("Pass --data-dir <path> pointing to the extracted sap-o2c-data folder.", file=sys.stderr)
        sys.exit(1)

    # Optional file output
    out_file = open(args.output, "w", encoding="utf-8") if args.output else None

    try:
        entity_dirs = discover_entities(data_dir)
        if not entity_dirs:
            print(f"No JSONL entity folders found in {data_dir}", file=sys.stderr)
            sys.exit(1)

        # Filter to single entity if requested
        if args.entity:
            if args.entity not in entity_dirs:
                available = ", ".join(entity_dirs.keys())
                print(f"ERROR: entity '{args.entity}' not found.\nAvailable: {available}", file=sys.stderr)
                sys.exit(1)
            entity_dirs = {args.entity: entity_dirs[args.entity]}

        # Load all
        print(f"\nLoading {len(entity_dirs)} entities from {data_dir} …", flush=True)
        loaded: dict[str, pd.DataFrame] = {}
        for name, path in entity_dirs.items():
            df = load_entity(path)
            loaded[name] = df
            print(f"  ✓ {name:<45} {len(df):>6,} rows", flush=True)

        # Summary table (skip when single entity)
        if len(loaded) > 1:
            print_summary(loaded, file=out_file)

        # Per-entity reports
        for name, df in loaded.items():
            report_entity(
                name,
                df,
                sample_n=args.sample,
                show_stats=not args.no_stats,
                file=out_file,
            )

        if out_file:
            print(f"\nReport also saved to: {args.output}")

    finally:
        if out_file:
            out_file.close()


if __name__ == "__main__":
    main()

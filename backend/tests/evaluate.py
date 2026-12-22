"""CLI evaluation script reporting the platform's four core evaluation metrics.

Usage:
    python -m tests.evaluate --mode simulated
    python -m tests.evaluate --mode stored
    python -m tests.evaluate --mode live --only-demo
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app.config import get_settings
from app.evaluation import (
    DEMO_SCENARIOS,
    format_markdown_report,
    run_benchmark_suite,
    save_evaluation_report,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate multi-agent engineering platform metrics.")
    parser.add_argument(
        "--mode",
        choices=("simulated", "stored", "live"),
        default="simulated",
        help="simulated (offline benchmark), stored (read existing runs/), or live (real CrewAI+LLM).",
    )
    parser.add_argument(
        "--output-dir",
        default="",
        help="Optional directory to write evaluation_report.json and evaluation_report.md.",
    )
    parser.add_argument(
        "--only-demo",
        action="store_true",
        help="Run only the primary e-commerce checkout demo scenario.",
    )
    args = parser.parse_args()

    out_dir = Path(args.output_dir).resolve() if args.output_dir else get_settings().runs_path
    scenarios = DEMO_SCENARIOS[:1] if args.only_demo else DEMO_SCENARIOS

    summary = run_benchmark_suite(mode=args.mode, output_dir=out_dir if args.mode == "stored" else None, scenarios=scenarios)
    json_path, md_path = save_evaluation_report(summary, out_dir)

    print(format_markdown_report(summary))
    print(f"Saved JSON report: {json_path}")
    print(f"Saved Markdown report: {md_path}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Recharger les paramètres enum de toutes les stratégies depuis les .mq5 trouvés."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
if str(_REPO / "src") not in sys.path:
    sys.path.insert(0, str(_REPO / "src"))
sys.path.insert(0, str(_REPO))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        action="append",
        dest="roots",
        help="Dossier à scanner pour des .mq5 (répétable). Défaut: MT5* à côté du repo.",
    )
    parser.add_argument("--json", action="store_true", help="Sortie JSON")
    args = parser.parse_args()

    from autobacktests.ea_import import refresh_all_params_from_mq5

    report = refresh_all_params_from_mq5(args.roots)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"Fichiers .mq5 indexés : {report['mq5_files_indexed']}")
        print(
            f"Stratégies : {report['total_strategies']} — "
            f"{report['refreshed']} OK, {report['skipped']} sans .mq5, {report['failed']} échec(s)"
        )
        for row in report["results"]:
            sid = row["strategy_id"]
            st = row["status"]
            if st == "refreshed":
                print(
                    f"  OK  {sid}: {row['param_count']} params, "
                    f"{row['enum_count']} enums — {row['mq5_path']}"
                )
            elif st == "failed":
                print(f"  ERR {sid}: {row.get('error')}")
            else:
                print(f"  —   {sid}: {row.get('reason', 'skipped')}")
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

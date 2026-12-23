"""Asks the AI all 30 questions, with and without the business rules, and prints both scores.

    python tests/run_tests.py              both rounds (60 questions)
    python tests/run_tests.py --rules-only only the round with the rules

Uses your AI key. Every answer is saved in tests/results_*.csv so you can study the mistakes.
"""
import argparse
import csv
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from dotenv import load_dotenv  # noqa: E402

from functools import partial  # noqa: E402

from agent import Analyst, ModelError, call_model, settings_from_env  # noqa: E402
from database import DuckDatabase, load_file  # noqa: E402
from grading import is_correct  # noqa: E402


def run_round(name: str, db, rules: str, questions: list[dict], model) -> dict:
    print(f"\n{name}")
    analyst = Analyst(db, rules, model)
    score = defaultdict(lambda: [0, 0])  # type -> [right, asked]
    rows = []
    for q in questions:
        answer = analyst.ask(q["question"], explain=False)
        if q["correct_sql"]:
            right = answer.status == "ok" and is_correct(db.run(q["correct_sql"]).table, answer.table)
        else:
            right = answer.status == "no_data"
        for key in (q["type"], "ALL"):
            score[key][0] += right
            score[key][1] += 1
        print(f"  {'right' if right else 'WRONG'}  {q['id']:>2}. {q['question']}")
        rows.append({
            "id": q["id"], "type": q["type"], "question": q["question"], "right": right,
            "status": answer.status, "tries": len(answer.errors) + 1, "seconds": round(answer.seconds, 1),
            "ai_sql": answer.sql, "correct_sql": q["correct_sql"], "message": answer.message,
        })
    path = ROOT / "tests" / f"results_{name.lower().replace(' ', '_')}.csv"
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    return score


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rules-only", action="store_true")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    settings = settings_from_env()
    if settings is None:
        sys.exit("No AI key found. Copy .env.example to .env and fill in AI_API_KEY and AI_MODEL.")

    model = partial(call_model, settings)
    questions = list(csv.DictReader(open(ROOT / "tests" / "questions.csv", encoding="utf-8")))
    rules = (ROOT / "business_rules.md").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "shop.duckdb"
        load_file(ROOT / "data" / "online_retail.parquet", path, "sales")
        db = DuckDatabase(path)
        try:
            rounds = {} if args.rules_only else {"Without rules": run_round("Without rules", db, "", questions, model)}
            rounds["With rules"] = run_round("With rules", db, rules, questions, model)
        except ModelError as error:
            sys.exit(f"\nStopped: {error}")
        finally:
            db.con.close()

    print("\n" + "Type".ljust(12) + "".join(name.rjust(16) for name in rounds))
    for kind in [*dict.fromkeys(q["type"] for q in questions), "ALL"]:
        print(kind.ljust(12) + "".join(f"{s[kind][0]}/{s[kind][1]}".rjust(16) for s in rounds.values()))


if __name__ == "__main__":
    main()

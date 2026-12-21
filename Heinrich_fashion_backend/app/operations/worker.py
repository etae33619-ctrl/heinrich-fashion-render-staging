import argparse

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.operations.service import run_export_jobs


def main() -> None:
    parser = argparse.ArgumentParser(description="Process a bounded batch of private report export jobs")
    parser.add_argument("--limit", type=int, default=5, help="jobs to process (1-20)")
    args = parser.parse_args()
    print(f"completed={run_export_jobs(SessionLocal, get_settings().export_storage_dir, args.limit)}")


if __name__ == "__main__":
    main()

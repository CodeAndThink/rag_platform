"""Apply the project's repeatable database setup scripts."""
import argparse

from app.config import ROOT, Settings
from app.storage import Repository


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pg-search", action="store_true", help="Cài thêm chỉ mục ParadeDB")
    args = parser.parse_args()
    scripts = ["001_public_documents.sql"]
    if args.pg_search:
        scripts.append("002_pg_search.sql")
    scripts.append("003_document_lifecycle.sql")
    scripts.append("004_document_metadata.sql")
    scripts.append("005_parent_chunks.sql")
    scripts.append("006_media_assets.sql")
    scripts.append("007_document_delete_requests.sql")
    scripts.append("008_access_control.sql")
    scripts.append("009_login_lockout.sql")
    scripts.append("010_management.sql")
    scripts.append("011_structured_data.sql")
    scripts.append("012_guest_usage.sql")
    scripts.append("013_guest_address_usage.sql")
    with Repository(Settings().database_url).connect() as conn:
        for script in scripts:
            conn.execute((ROOT / "migrations" / script).read_text(encoding="utf-8"))
            print(script)


if __name__ == "__main__":
    main()

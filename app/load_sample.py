"""Load the invented sales data used to try structured queries."""
from app.config import ROOT, Settings
from app.storage import Repository

if __name__ == "__main__":
    with Repository(Settings().database_url).connect() as conn:
        conn.execute((ROOT / "samples/sales_demo.sql").read_text(encoding="utf-8"))
        print(conn.execute("SELECT count(*) AS orders FROM analytics.sales_lines").fetchone())

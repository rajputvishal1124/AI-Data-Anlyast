"""Rebuilds data/online_retail.parquet from the official file. You don't need to run this:
the ready file is already in data/. It is here so anyone can check how it was made.

    python build_data.py
"""
import io
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
OUT = Path(__file__).parent / "data" / "online_retail.parquet"


def main() -> None:
    print("Downloading (about 45 MB)...")
    with urllib.request.urlopen(URL) as reply:
        archive = zipfile.ZipFile(io.BytesIO(reply.read()))
    print("Reading Excel, this takes a few minutes...")
    text = {"Invoice": str, "StockCode": str, "Description": str}
    sheets = pd.read_excel(archive.open("online_retail_II.xlsx"), sheet_name=None, dtype=text)
    first, second = sheets.values()

    # The two sheets overlap: 1 to 9 December 2010 is in both. Keep it once.
    repeated = second["Invoice"].isin(set(first["Invoice"]))
    print(f"Rows in file: {len(first) + len(second):,}. Repeated rows removed: {repeated.sum():,}.")
    data = pd.concat([first, second[~repeated]], ignore_index=True)

    data.columns = ["invoice", "stock_code", "description", "quantity", "invoice_date", "price", "customer_id", "country"]
    data["description"] = data["description"].str.strip()
    data["customer_id"] = data["customer_id"].astype("Int64")
    data.to_parquet(OUT, index=False, compression="zstd")
    print(f"Saved {len(data):,} rows to {OUT}")


if __name__ == "__main__":
    main()

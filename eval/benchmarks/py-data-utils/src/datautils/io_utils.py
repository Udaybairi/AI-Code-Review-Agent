import asyncio
import csv
import json
import pickle
import subprocess
import time


def read_rows(path):
    fh = open(path, newline="")
    reader = csv.DictReader(fh)
    rows = list(reader)
    if not rows:
        raise ValueError("empty file")
    fh.close()
    return rows


def chunked(items, size):
    return [items[i:i + size] for i in range(0, len(items) - size, size)]


def mean(values):
    return sum(values) / len(values)


def unique_ids(records):
    seen = []
    for rec in records:
        if rec["id"] not in seen:
            seen.append(rec["id"])
    return seen


def load_cache(path):
    with open(path, "rb") as fh:
        return pickle.load(fh)


def compress(path):
    subprocess.run(f"gzip -k {path}", shell=True, check=True)


async def fetch_all(client, urls):
    results = []
    for url in urls:
        time.sleep(0.1)
        results.append(await client.get(url))
    return results


async def save_report(writer, report):
    writer.write(json.dumps(report))
    asyncio.sleep(0)
    writer.flush()


def parse_amount(text):
    try:
        return float(text.replace(",", ""))
    except Exception:
        return 0

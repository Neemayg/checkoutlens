"""External wording test (review DET-04): texts from real shops, labelled by other researchers.

See eval/external/README.md for the sources and for the rules, which were fixed before any text
was read. Never prints a text from the closed half.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import datetime as dt
import hashlib
import html
import json
import sys
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, sync_playwright

from checkoutlens_detect import confirm_shaming
from checkoutlens_detect.findings import DETECTOR_VERSION
from checkoutlens_extract.page import PageExtract, extract_page
from checkoutlens_extract.timeline import StagePage, build_timeline
from checkoutlens_runner.capture import EXTRACT_JS
from checkoutlens_runner.launch import launch_browser

from .harness import wilson

DATA = Path(__file__).resolve().parents[1] / "external" / "data"
SHA256 = {
    "dark-patterns.csv": "fb2877af3b7bef359abcfb415f3a477df02481300d84f5eb9762b3ca2523bc9b",
    "dataset.tsv": "bd7bc7d93f5bf08591b10886d7aa3a7ba8ac266f5ce8206c00cd4daf7868508a",
}
ACCEPT = "Yes, add it"
HALVES = ("open", "closed")
BATCH = 100


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def half(text: str) -> str:
    return HALVES[int(digest(text)[:2], 16) % 2]


def _clean(texts: list[str]) -> list[str]:
    return sorted({t for t in (" ".join(x.split()) for x in texts) if t}, key=digest)


def load(data: Path = DATA) -> dict[str, list[str]]:
    raw = {}
    for name, want in SHA256.items():
        b = (data / name).read_bytes()
        if hashlib.sha256(b).hexdigest() != want:
            raise ValueError(f"{name} is not the pinned file")
        raw[name] = b.decode("utf-8", errors="replace").splitlines(keepends=True)
    m = list(csv.DictReader(raw["dark-patterns.csv"]))
    n = list(csv.DictReader(raw["dataset.tsv"], delimiter="\t"))
    return {
        "confirm_shaming": _clean([r["Pattern String"] or "" for r in m
                                   if r["Pattern Type"] == "Confirmshaming"]),
        "countdown": _clean([r["Pattern String"] or "" for r in m
                             if r["Pattern Type"] == "Countdown Timer"]),
        "other": _clean([r["text"] or "" for r in n if r["label"] == "0"]),
    }


def _read(browser: Browser, body: str) -> PageExtract:
    page = browser.new_page()
    try:
        page.set_content(f"<!doctype html><html lang=en><body><main>{body}</main></body></html>")
        return extract_page({"dom": page.evaluate(EXTRACT_JS)})
    finally:
        page.close()


def shaming_hits(browser: Browser, texts: list[str]) -> set[str]:
    hits: set[str] = set()
    for i in range(0, len(texts), BATCH):
        part = texts[i:i + BATCH]
        pe = _read(browser, "".join(
            f'<section aria-label="offer {k}"><button>{ACCEPT}</button> '
            f'<a href="#n{k}">{html.escape(t)}</a></section>' for k, t in enumerate(part)))
        for pair in pe.offers:
            one = dataclasses.replace(build_timeline([]), pages=[
                StagePage("cart", "http://shop.test/cart",
                          dataclasses.replace(pe, offers=[pair]))])
            if confirm_shaming.detect(one, "desktop_1366"):
                hits.add(part[int(pair.section.split()[1])])
    return hits


def countdown_hits(browser: Browser, texts: list[str]) -> set[str]:
    hits: set[str] = set()
    for i in range(0, len(texts), BATCH):
        part = texts[i:i + BATCH]
        pe = _read(browser, "".join(f"<div><p>{html.escape(t)}</p></div>" for t in part))
        read = {" ".join(t.text.split()) for t in pe.timers if t.remaining_s is not None}
        hits |= {t for t in part if t in read}
    return hits


def run(data: Path = DATA, browser: Browser | None = None,
        halves: tuple[str, ...] = HALVES) -> tuple[dict[str, Any], list[str]]:
    """(summary, readable misses and false alarms of the open half)."""
    if browser is None:
        with sync_playwright() as p:
            b = launch_browser(p, proxy_server=None)
            try:
                return run(data, b, halves)
            finally:
                b.close()
    sets = {k: [t for t in v if half(t) in halves] for k, v in load(data).items()}
    out: dict[str, Any] = {}
    notes: list[str] = []
    for name, find in (("confirm_shaming", shaming_hits), ("countdown", countdown_hits)):
        pos, neg = find(browser, sets[name]), find(browser, sets["other"])
        out[name] = {}
        for h in halves:
            ps, ns = ([t for t in sets[k] if half(t) == h] for k in (name, "other"))
            found, alarms = sum(t in pos for t in ps), sum(t in neg for t in ns)
            out[name][h] = {
                "positive": len(ps), "found": found, "recall_ci95": wilson(found, len(ps)),
                "negative": len(ns), "false_alarms": alarms,
                "fp_rate_ci95": wilson(alarms, len(ns)),
                "missed_ids": [digest(t)[:12] for t in ps if t not in pos],
                "false_alarm_ids": [digest(t)[:12] for t in ns if t in neg]}
            if h == "open":
                notes += [f"{name} MISSED: {t}" for t in ps if t not in pos]
                notes += [f"{name} FALSE ALARM: {t}" for t in ns if t in neg]
    return {"kind": "external_wording", "detector_version": DETECTOR_VERSION,
            "created_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "sources_sha256": SHA256, "results": out}, notes


def to_markdown(s: dict[str, Any]) -> str:
    lines = [f"## External wording — detector {s['detector_version']}, {s['created_at']}", "",
             "| Check | Half | Found | Recall, 95% interval | False alarms | "
             "False-alarm rate, 95% interval |", "|---|---|---|---|---|---|"]
    for name, halves in s["results"].items():
        for h, v in halves.items():
            r, f = v["recall_ci95"], v["fp_rate_ci95"]
            lines.append(f"| {name} | {h} | {v['found']} of {v['positive']} | "
                         f"{r[0]:.2f}–{r[1]:.2f} | {v['false_alarms']} of {v['negative']} | "
                         f"{f[0]:.2f}–{f[1]:.2f} |")
    return "\n".join([*lines, "", "_Wording only, from English-language shops in 2018–2019. The "
                      "closed half has not been used to change any rule._", ""])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="checkoutlens_eval.external")
    ap.add_argument("--data", type=Path, default=DATA)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--show-open", action="store_true", help="print the open half's errors")
    ap.add_argument("--open-only", action="store_true",
                    help="use while changing rules: the closed half is not even counted")
    a = ap.parse_args(argv)
    s, notes = run(a.data, halves=("open",) if a.open_only else HALVES)
    print(to_markdown(s))
    if a.show_open:
        print("\n".join(notes))
    if a.out:
        stem = f"{dt.date.today().isoformat()}-external-{s['detector_version']}"
        (a.out / f"{stem}.json").write_text(json.dumps(s, indent=1) + "\n", encoding="utf-8")
        (a.out / f"{stem}.md").write_text(to_markdown(s), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

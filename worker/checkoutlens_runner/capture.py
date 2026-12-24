"""Evidence capture with the privacy rules applied first (architecture §11).

- Screenshots mask every input, select and textarea, plus anything marked
  `data-cl-mask`.
- Network records keep only method, redacted URL, status, content type and a
  body hash. Headers are never read into storage. A body is kept only when its
  URL matches the target's capture patterns, and then only as redacted JSON.
- Cookies and storage state are never exported.
- Every artefact has an expiry; traces are allowed only for PatternLab.
"""

import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from playwright.sync_api import Page, Response

from . import pii
from .redact import (
    REDACTION_VERSION,
    redact_aria,
    redact_body,
    redact_strings,
    redact_text,
    redact_url,
)

DEFAULT_RETENTION_S = 30 * 24 * 3600
EXTRACT_JS = (Path(__file__).parent / "extract.js").read_text(encoding="utf-8")
MASK_SELECTOR = "input, select, textarea, [data-cl-mask]"


@dataclass
class NetworkRecord:
    method: str
    url: str
    status: int
    content_type: str
    body_sha256: str | None = None
    body: Any = None


@dataclass
class Artefact:
    kind: str                 # screenshot | aria | network | trace
    path: str                 # relative to the artefact root
    sha256: str
    bytes: int
    expires_at: float
    redaction_version: str = REDACTION_VERSION
    contains_trace: bool = False


@dataclass
class NetworkLog:
    capture_patterns: tuple[re.Pattern[str], ...] = ()
    records: list[NetworkRecord] = field(default_factory=list)

    def on_response(self, response: Response) -> None:
        req = response.request
        ctype = ""
        try:
            ctype = (response.header_value("content-type") or "").split(";")[0]
        except Exception:  # noqa: S110 - the response may be gone
            pass
        rec = NetworkRecord(req.method, redact_url(response.url), response.status, ctype)
        url_path = urlsplit(response.url).path or "/"
        if any(p.search(url_path) for p in self.capture_patterns):
            try:
                body = response.body()
                rec.body_sha256 = hashlib.sha256(body).hexdigest()
                rec.body = redact_body(body, ctype)
            except Exception:  # noqa: S110 - redirects and aborted requests have no body
                pass
        self.records.append(rec)


class ArtefactStore:
    """Writes artefacts under root/<run>/<attempt>/<device>/ with hashes and expiry."""

    def __init__(self, root: Path, run_id: str, attempt: int, device: str,
                 retention_s: float = DEFAULT_RETENTION_S) -> None:
        self.root = root
        self.rel = Path(run_id) / f"a{attempt}" / device
        (root / self.rel).mkdir(parents=True, exist_ok=True)
        self.retention_s = retention_s
        self.artefacts: list[Artefact] = []

    def write(self, kind: str, name: str, data: bytes, contains_trace: bool = False) -> Artefact:
        rel = self.rel / name
        (self.root / rel).write_bytes(data)
        a = Artefact(kind, rel.as_posix(), hashlib.sha256(data).hexdigest(), len(data),
                     time.time() + self.retention_s, contains_trace=contains_trace)
        self.artefacts.append(a)
        return a

    def write_json(self, kind: str, name: str, obj: Any) -> Artefact:
        return self.write(kind, name, json.dumps(obj, ensure_ascii=False, indent=1,
                                                 default=str).encode())

    def manifest(self) -> list[dict[str, Any]]:
        return [asdict(a) for a in self.artefacts]


SETTLE_MS = 5_000


def capture_snapshot(page: Page, store: ArtefactStore | None, idx: int,
                     typed: list[str] | None = None) -> dict[str, Any]:
    """`typed`: personal values this run entered, removed wherever the page repeats them."""
    known = pii.known_patterns(typed or [])
    # Let client-side rendering (for example a bill fetched as JSON) finish first.
    try:
        page.wait_for_load_state("networkidle", timeout=SETTLE_MS)
    except Exception:  # noqa: S110 - a page that keeps polling is captured as it is
        pass
    aria = redact_aria(page.locator("body").aria_snapshot(), known)
    snap: dict[str, Any] = {"title": redact_text(page.title(), known), "aria": aria,
                            "dom": redact_strings(page.evaluate(EXTRACT_JS), known)}
    if store is not None:
        # The smallest elements that show a name or an address are blacked out like form fields.
        mask = [page.locator(MASK_SELECTOR), page.locator("address"),
                page.get_by_text(re.compile(pii.ADDRESS)),
                *(page.get_by_text(v) for v in typed or [] if len(v) >= 3)]
        png = page.screenshot(full_page=True, mask=mask,
                              mask_color="#000000", animations="disabled")
        snap["screenshot"] = store.write("screenshot", f"step{idx:02d}.png", png).path
        snap["aria_artefact"] = store.write("aria", f"step{idx:02d}.aria.txt",
                                            aria.encode()).path
    return snap

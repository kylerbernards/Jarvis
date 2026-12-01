"""Kyler's Obsidian notes, kept on Ultron's server.

The vault lives in <data_dir>/obsidian/Ultron. Obsidian on Kyler's PC and iPhone syncs
with it through the free Remotely Save plugin over WebDAV (served by notes_dav.py at
/dav/), so Ultron can read and write notes any time, even with the PC off.

Two notes are special:
  About me.md        Kyler writes it; Ultron reads it before every reply.
  Ultron/Memory.md   Ultron rewrites it from its saved facts, so Kyler can see them.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from datetime import datetime
from pathlib import Path, PurePosixPath

from .config import Settings

VAULT_NAME = "Ultron"  # also the Remotely Save remote folder and the iPhone vault name
DAV_USER = "kyler"
ABOUT_ME = "About me.md"
MEMORY_NOTE = "Ultron/Memory.md"
MAX_READ = 60_000
ABOUT_ME_TEMPLATE = """# About me

Write anything here you want Ultron to always know about you: people, routines,
preferences, goals. Ultron reads this note before every reply.

"""
SKIP_DIRS = {".obsidian", ".trash", ".git"}


def dav_password(settings: Settings) -> str:
    """The WebDAV password Obsidian uses. OBSIDIAN_PASSWORD wins; otherwise it is derived
    from ULTRON_TOKEN so there is nothing extra to set up or lose."""
    explicit = os.environ.get("OBSIDIAN_PASSWORD", "").strip()
    if explicit:
        return explicit
    if not settings.token:
        return ""
    return hmac.new(settings.token.encode(), b"ultron-obsidian-webdav", hashlib.sha256).hexdigest()[:32]


class NoteError(ValueError):
    pass


class Notes:
    def __init__(self, settings: Settings):
        self.settings = settings

    @property
    def dav_root(self) -> Path:
        return self.settings.data_dir / "obsidian"

    @property
    def root(self) -> Path:
        return self.dav_root / VAULT_NAME

    def ensure(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        about = self.root / ABOUT_ME
        if not about.exists():
            about.write_text(ABOUT_ME_TEMPLATE, encoding="utf-8")

    # ---- paths --------------------------------------------------------------------

    def _path(self, name: str, must_exist: bool = True) -> Path:
        name = (name or "").strip().replace("\\", "/").lstrip("/")
        if not name:
            raise NoteError("Give a note name.")
        parts = PurePosixPath(name).parts
        if any(p in ("..", ".") for p in parts) or parts[0] in SKIP_DIRS:
            raise NoteError("That note path isn't allowed.")
        path = self.root.joinpath(*parts)
        if not must_exist and path.suffix.lower() != ".md":
            path = path.with_name(path.name + ".md")
        if must_exist and not path.exists() and path.suffix.lower() != ".md":
            path = path.with_name(path.name + ".md")
        if must_exist and not path.exists():
            found = self._find(name)
            if not found:
                raise NoteError(f"No note called {name!r}. Use list or search to find it.")
            path = found
        return path

    def _rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def _all_notes(self) -> list[Path]:
        self.ensure()
        out = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            out += [Path(dirpath) / f for f in filenames if f.lower().endswith(".md")]
        return sorted(out)

    def _find(self, name: str) -> Path | None:
        """Match a loose name like 'math notes' to 'School/Math notes.md'."""
        want = PurePosixPath(name).stem.lower()
        notes = self._all_notes()
        for p in notes:
            if p.stem.lower() == want:
                return p
        hits = [p for p in notes if want in p.stem.lower()]
        return hits[0] if len(hits) == 1 else None

    # ---- actions --------------------------------------------------------------------

    def list(self, folder: str = "") -> list[dict]:
        notes = self._all_notes()
        if folder:
            f = folder.strip("/").lower() + "/"
            notes = [p for p in notes if self._rel(p).lower().startswith(f)]
        notes.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return [{"note": self._rel(p), "modified": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes"),
                 "size": p.stat().st_size} for p in notes[:200]]

    def search(self, query: str, limit: int = 20) -> list[dict]:
        words = [w for w in re.findall(r"\w+", (query or "").lower()) if len(w) > 1]
        if not words:
            return self.list()[:limit]
        results = []
        for p in self._all_notes():
            text = p.read_text(encoding="utf-8", errors="replace")
            low, name = text.lower(), self._rel(p).lower()
            score = sum(low.count(w) + 5 * name.count(w) for w in words)
            if score:
                i = min((low.find(w) for w in words if w in low), default=0)
                snippet = text[max(0, i - 80): i + 160].replace("\n", " ").strip()
                results.append({"note": self._rel(p), "score": score, "snippet": snippet})
        results.sort(key=lambda r: -r["score"])
        return results[:limit]

    def read(self, name: str) -> dict:
        p = self._path(name)
        text = p.read_text(encoding="utf-8", errors="replace")
        return {"note": self._rel(p), "text": text[:MAX_READ], "truncated": len(text) > MAX_READ}

    def write(self, name: str, text: str, overwrite: bool = False) -> str:
        self.ensure()
        p = self._path(name, must_exist=False)
        if p.exists() and not overwrite:
            raise NoteError(f"{self._rel(p)} already exists. Use append, or replace to rewrite it.")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        return f"Saved {self._rel(p)}."

    def append(self, name: str, text: str) -> str:
        self.ensure()
        try:
            p = self._path(name)
        except NoteError:
            p = self._path(name, must_exist=False)
        p.parent.mkdir(parents=True, exist_ok=True)
        old = p.read_text(encoding="utf-8") if p.exists() else ""
        sep = "" if not old or old.endswith("\n") else "\n"
        p.write_text(old + sep + (text if text.endswith("\n") else text + "\n"), encoding="utf-8")
        return f"Added to {self._rel(p)}."

    def trash(self, name: str) -> str:
        """Move a note to the vault's .trash folder (Obsidian's own trash). Only after Kyler approves."""
        p = self._path(name)
        dest = self.root / ".trash" / p.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest = dest.with_name(f"{dest.stem} {datetime.now():%Y%m%d%H%M%S}{dest.suffix}")
        rel = self._rel(p)
        p.rename(dest)
        return f"Moved {rel} to the trash."

    # ---- special notes ----------------------------------------------------------------

    def about_me(self, limit: int = 4000) -> str:
        p = self.root / ABOUT_ME
        if not p.exists():
            return ""
        text = p.read_text(encoding="utf-8", errors="replace")
        text = text.replace(ABOUT_ME_TEMPLATE.strip(), "").strip()
        return text[:limit]

    def write_memory_note(self, facts: list[dict]) -> None:
        """Mirror Ultron's saved facts into a note Kyler can read in Obsidian."""
        self.ensure()
        lines = ["# What Ultron remembers", "",
                 "Ultron rewrites this note whenever it learns something. To correct or add something,",
                 f"write it in [[{ABOUT_ME[:-3]}]] or just tell Ultron.", ""]
        by_topic: dict[str, list[str]] = {}
        for f in sorted(facts, key=lambda f: f.get("id", 0)):
            by_topic.setdefault(f.get("topic") or "general", []).append(f["fact"])
        for topic, items in sorted(by_topic.items()):
            lines += [f"## {topic.capitalize()}", *[f"- {i}" for i in items], ""]
        p = self.root / MEMORY_NOTE
        p.parent.mkdir(parents=True, exist_ok=True)
        new = "\n".join(lines).rstrip() + "\n"
        if not p.exists() or p.read_text(encoding="utf-8") != new:
            p.write_text(new, encoding="utf-8")

    def status(self) -> dict:
        exists = self.root.exists()
        return {"ready": bool(dav_password(self.settings)), "notes": len(self._all_notes()) if exists else 0}

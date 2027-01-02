"""Native spell checking with aspell/hunspell detection and graceful fallback."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class SpellIssue:
    """A misspelled word found in document text."""

    word: str
    line: int
    offset: int
    suggestions: tuple[str, ...] = ()


@dataclass(frozen=True)
class SpellCheckStatus:
    """Runtime availability and active dictionary information."""

    available: bool
    backend: str | None
    language: str
    available_languages: tuple[str, ...] = ()
    message: str = ""


class SpellCheckService:
    """Spell checker that uses system hunspell/aspell when installed and degrades safely."""

    def __init__(self, language: str = "en_US", *, command_runner=None) -> None:
        self._runner = command_runner or subprocess.run
        self._backend = self._detect_backend()
        self._languages = self._discover_languages() if self._backend else ()
        self.language = self._resolve_language(language)

    def _detect_backend(self) -> str | None:
        for tool in ("hunspell", "aspell"):
            if shutil.which(tool):
                return tool
        return None

    def _discover_languages(self) -> tuple[str, ...]:
        if self._backend == "aspell":
            try:
                proc = self._runner(
                    ["aspell", "dicts"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                if proc.returncode == 0:
                    langs = tuple(sorted({line.strip() for line in proc.stdout.splitlines() if line.strip()}))
                    return langs
            except (OSError, subprocess.SubprocessError):
                return ()
        if self._backend == "hunspell":
            try:
                proc = self._runner(
                    ["hunspell", "-D"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                output = (proc.stdout or "") + "\n" + (proc.stderr or "")
                found: set[str] = set()
                for line in output.splitlines():
                    cleaned = line.strip()
                    if "/" in cleaned and not cleaned.startswith(("SEARCH", "AVAILABLE", "LOADED")):
                        stem = cleaned.rsplit("/", 1)[-1]
                        if stem:
                            found.add(stem)
                return tuple(sorted(found))
            except (OSError, subprocess.SubprocessError):
                return ()
        return ()

    def _resolve_language(self, requested: str) -> str:
        normalized = requested.replace("-", "_")
        if not self._languages:
            return normalized
        if normalized in self._languages:
            return normalized
        short = normalized.split("_", 1)[0]
        if short in self._languages:
            return short
        for candidate in self._languages:
            if candidate.startswith(f"{short}_"):
                return candidate
        return self._languages[0]

    def set_language(self, language: str) -> str:
        self.language = self._resolve_language(language)
        return self.language

    def status(self) -> SpellCheckStatus:
        if not self._backend:
            return SpellCheckStatus(
                available=False,
                backend=None,
                language=self.language,
                available_languages=(),
                message="Spell checking unavailable. Install 'aspell' or 'hunspell' with a language dictionary.",
            )
        if not self._languages:
            return SpellCheckStatus(
                available=False,
                backend=self._backend,
                language=self.language,
                available_languages=(),
                message=f"'{self._backend}' is installed, but no language dictionaries were found (e.g., install aspell-en or hunspell-en-us).",
            )
        return SpellCheckStatus(
            available=True,
            backend=self._backend,
            language=self.language,
            available_languages=self._languages,
            message=f"Using {self._backend} ({self.language})",
        )

    def check_text(self, text: str) -> list[SpellIssue]:
        """Return misspelled words and suggestions; returns [] gracefully if unavailable."""
        st = self.status()
        if not st.available or not text.strip():
            return []

        cmd = (
            ["hunspell", "-a", "-d", self.language]
            if self._backend == "hunspell"
            else ["aspell", "-a", "--lang", self.language]
        )
        # Prefix every line with '^' (terse/safe ispell pipe mode) so leading control chars aren't commands
        lines = text.replace("\r\n", "\n").split("\n")
        payload = "\n".join(f"^{line}" for line in lines) + "\n"
        try:
            proc = self._runner(
                cmd,
                input=payload,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return []

        if proc.returncode != 0:
            return []

        issues: list[SpellIssue] = []
        line_idx = 0
        out_lines = proc.stdout.splitlines()
        # First line is the version banner (@(#) ...)
        start_idx = 1 if out_lines and out_lines[0].startswith("@") else 0
        for raw in out_lines[start_idx:]:
            if not raw.strip():
                line_idx += 1
                continue
            if raw.startswith("& "):
                # Format: & <word> <count> <offset>: <sug1>, <sug2>, ...
                header, _, sug_str = raw[2:].partition(":")
                parts = header.split()
                if len(parts) >= 3 and parts[2].isdigit():
                    word = parts[0]
                    # Subtract 1 for the '^' prefix we added
                    offset = max(0, int(parts[2]) - 1)
                    suggestions = tuple(s.strip() for s in sug_str.split(",") if s.strip())[:5]
                    issues.append(
                        SpellIssue(word=word, line=line_idx, offset=offset, suggestions=suggestions)
                    )
            elif raw.startswith("# "):
                # Format: # <word> <offset> (no suggestions)
                parts = raw[2:].split()
                if len(parts) >= 2 and parts[1].isdigit():
                    issues.append(
                        SpellIssue(
                            word=parts[0],
                            line=line_idx,
                            offset=max(0, int(parts[1]) - 1),
                            suggestions=(),
                        )
                    )
        return issues

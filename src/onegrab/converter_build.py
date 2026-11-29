"""Build the one2html converter that onegrab uses.

Stock one2html 1.3.x fails on a number of real notebooks ("Malformed OneNote file data").
Version 2.0.1 (parser 2.1.0) fixes most of them, but still aborts a whole section when an ink
stroke has no pen width or height. onegrab builds 2.0.1 with that one check relaxed (missing
size falls back to 1.0), so a single odd stroke no longer loses a section.

Needs a Rust toolchain (https://rustup.rs). The binary lands in ``converter_dir()/bin``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

ONE2HTML_VERSION = "2.0.1"
PARSER_VERSION = "2.1.0"
STROKE_FILE = Path("src/one/property_set/stroke_properties_node.rs")
TOC_SRC_DIR = Path(__file__).resolve().parent / "rust" / "onegrab_toc"

# (old, new) text replacements applied to onenote_parser's stroke_properties_node.rs.
STROKE_PATCH = (
    (
        """simple::parse_f32(PropertyType::InkHeight, object)?.ok_or_else(|| {
        ErrorKind::MalformedOneNoteFileData("ink stroke properties has no height".into())
    })?;""",
        "simple::parse_f32(PropertyType::InkHeight, object)?.unwrap_or(1.0);",
    ),
    (
        """simple::parse_f32(PropertyType::InkWidth, object)?.ok_or_else(|| {
        ErrorKind::MalformedOneNoteFileData("ink stroke properties has no width".into())
    })?;""",
        "simple::parse_f32(PropertyType::InkWidth, object)?.unwrap_or(1.0);",
    ),
)


def converter_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "onegrab" / "converter"


def built_converter() -> Path:
    """Where the onegrab-built converter lives (it may not exist yet)."""
    return converter_dir() / "bin" / "one2html"


def built_toc_tool() -> Path:
    """Where the onegrab-built TOC order helper lives (it may not exist yet)."""
    return converter_dir() / "bin" / "onegrab-toc"


def find_cargo() -> str | None:
    return shutil.which("cargo") or (
        str(p) if (p := Path.home() / ".cargo" / "bin" / "cargo").is_file() else None
    )


def apply_stroke_patch(parser_dir: Path) -> None:
    """Relax the ink stroke checks in a copy of onenote_parser; raises if the source differs."""
    target = parser_dir / STROKE_FILE
    text = target.read_text(encoding="utf-8")
    for old, new in STROKE_PATCH:
        if old not in text:
            raise RuntimeError(
                f"onenote_parser {PARSER_VERSION} source does not match the expected text in "
                f"{STROKE_FILE}; cannot apply the patch"
            )
        text = text.replace(old, new)
    target.write_text(text, encoding="utf-8")


def prepare_build_dir(build_dir: Path) -> tuple[Path, Path]:
    """Populate a temporary Cargo workspace with the wrapper crate and onegrab-toc source."""
    wrapper = build_dir / "wrapper"
    (wrapper / "src").mkdir(parents=True, exist_ok=True)
    (wrapper / "src" / "lib.rs").write_text("", encoding="utf-8")
    (wrapper / "Cargo.toml").write_text(
        '[package]\nname = "wrapper"\nversion = "0.0.0"\nedition = "2021"\n\n'
        f'[dependencies]\nonenote_parser = {{ version = "={PARSER_VERSION}", '
        "default-features = false }\n",
        encoding="utf-8",
    )

    toc_dir = build_dir / "onegrab_toc"
    shutil.copytree(
        TOC_SRC_DIR,
        toc_dir,
        ignore=shutil.ignore_patterns("target", "Cargo.lock"),
        dirs_exist_ok=True,
    )
    return wrapper, toc_dir


def install_converter(log: Callable[[str], None] = print) -> Path:
    """Build and install the patched one2html and onegrab-toc. Takes about a minute on first run."""
    cargo = find_cargo()
    if not cargo:
        raise RuntimeError("Rust toolchain not found - install it from https://rustup.rs")

    def run(cmd: list[str], cwd: Path | None = None) -> str:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout)[-1500:]
            raise RuntimeError(f"{' '.join(cmd[:3])} failed:\n{tail}")
        return proc.stdout

    with tempfile.TemporaryDirectory(prefix="onegrab-build-") as tmp_s:
        tmp = Path(tmp_s)
        wrapper, toc_dir = prepare_build_dir(tmp)
        log(f"Fetching onenote_parser {PARSER_VERSION} ...")
        run([cargo, "fetch"], cwd=wrapper)
        meta = json.loads(
            run([cargo, "metadata", "--format-version", "1", "--offline"], cwd=wrapper)
        )
        manifest = next(
            Path(p["manifest_path"]) for p in meta["packages"] if p["name"] == "onenote_parser"
        )
        parser_copy = tmp / "onenote_parser"
        shutil.copytree(manifest.parent, parser_copy)
        apply_stroke_patch(parser_copy)

        patch_cfg = f"patch.crates-io.onenote_parser.path={json.dumps(str(parser_copy))}"
        root = converter_dir()

        log(f"Building one2html {ONE2HTML_VERSION} (patched) ...")
        run(
            [
                cargo, "install", "one2html", "--version", f"={ONE2HTML_VERSION}",
                "--no-default-features", "--features", "bin,onepkg",
                "--root", str(root), "--force",
                "--config", patch_cfg,
            ]
        )  # fmt: skip

        log("Building onegrab-toc ...")
        run(
            [
                cargo, "install", "--path", str(toc_dir),
                "--root", str(root), "--force",
                "--config", patch_cfg,
            ]
        )  # fmt: skip

    out = built_converter()
    if not out.is_file():
        raise RuntimeError("Build finished but the converter binary is missing")
    toc_out = built_toc_tool()
    if not toc_out.is_file():
        raise RuntimeError("Build finished but the onegrab-toc binary is missing")
    log(f"Installed {out}")
    log(f"Installed {toc_out}")
    return out

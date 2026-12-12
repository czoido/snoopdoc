"""File types shared by the map, the CLI and the agent hook."""

import re
from pathlib import Path


GROUPS = {
    "Markdown": ["md", "markdown"],
    "Documents": ["pdf", "docx", "tex", "txt"],
    "Python": ["py", "pyi", "ipynb"],
    "Web": ["js", "ts", "jsx", "tsx", "html", "css", "mjs", "cjs"],
    "Config": ["json", "yaml", "yml", "toml", "ini"],
    "Data": ["csv", "tsv", "xlsx", "parquet"],
    "Images": ["png", "jpg", "jpeg", "svg", "gif", "webp", "avif"],
}
DEFAULT_TYPES = tuple(GROUPS["Markdown"])
SKIP_FOLDERS = {".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__", "site-packages",
                ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".cache", ".ssh", ".aws", ".gnupg"}
PRIVATE_NAMES = {".netrc", ".npmrc", ".pypirc", "credentials", "credentials.json", "id_rsa", "id_ed25519",
                 "id_ecdsa", "id_dsa", ".ds_store"}


def excluded(path: Path) -> bool:
    """Keep generated internals and common credential files out of discovery and hook history."""
    name = path.name.lower()
    return (any(part.lower() in SKIP_FOLDERS for part in path.parts[:-1])
            or name in PRIVATE_NAMES or name == ".env" or name.startswith(".env.")
            or path.suffix.lower() in {".pem", ".key", ".p12", ".pfx", ".pyc"})


def extensions(value: str) -> tuple[str, ...]:
    """Normalize a comma-separated extension list. An empty tuple represents all files."""
    types = []
    for token in value.split(","):
        extension = token.strip().lower().removeprefix(".")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_+-]*", extension):
            raise ValueError("use comma-separated extensions such as md,pdf,py")
        if extension not in types:
            types.append(extension)
    return tuple(types)


def file_group(path: Path) -> str:
    extension = path.suffix.lower()[1:]
    return next((name for name, items in GROUPS.items() if extension in items), "Other")

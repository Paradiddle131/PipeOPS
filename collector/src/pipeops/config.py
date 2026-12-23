"""pipeops.yml: what no tool reports, and how this platform names its layers."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from .graph import SENSITIVITY, ConfigError

STAGES = ("source", "raw", "staging", "intermediate", "mart", "output")

DEFAULT_STAGES = {
    "raw": "raw",
    "landing": "raw",
    "seeds": "raw",
    "base": "staging",
    "bronze": "staging",
    "staging": "staging",
    "snapshots": "staging",
    "silver": "intermediate",
    "intermediate": "intermediate",
    "gold": "mart",
    "mart": "mart",
    "marts": "mart",
}

IAP = {  # Google's Identity-Aware Proxy
    "header": "x-goog-iap-jwt-assertion",
    "keys": "https://www.gstatic.com/iap/verify/public_key-jwk",
    "issuer": "https://cloud.google.com/iap",
    "sign_out": "/?gcp-iap-mode=CLEAR_LOGIN_COOKIE",
}


@dataclass
class Config:
    stages: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_STAGES))
    domains: dict[str, str] = field(default_factory=dict)
    unlabelled: str = "confidential"
    late_after_hours: float = 26
    systems: list[dict[str, Any]] = field(default_factory=list)
    consumers: list[dict[str, Any]] = field(default_factory=list)
    jobs: list[dict[str, Any]] = field(default_factory=list)
    accounts: list[str] = field(default_factory=list)  # that pipelines use to read the warehouse
    cleared: dict[str, str] = field(default_factory=dict)  # the strictest label an account or role may see
    code: list[dict[str, Any]] = field(default_factory=list)
    stand_ins: dict[str, str] = field(default_factory=dict)
    readers: dict[str, Any] = field(default_factory=dict)  # of the served canvas, and who signs them in

    @classmethod
    def load(cls, path: Path | None) -> "Config":
        if path is None:
            return cls()
        raw = yaml.safe_load(path.read_text()) or {}
        unknown = set(raw) - set(cls.__dataclass_fields__)
        if unknown:
            raise ConfigError(f"{path}: unknown settings: {', '.join(sorted(unknown))}")
        config = cls(**{**raw, "stages": {**DEFAULT_STAGES, **raw.get("stages", {})}})
        config.check(path)
        return config

    def check(self, path: Path) -> None:
        for layer, stage in self.stages.items():
            if stage not in STAGES:
                raise ConfigError(f"{path}: layer {layer} has stage {stage}; use one of {', '.join(STAGES)}")
        if self.unlabelled not in SENSITIVITY:
            raise ConfigError(f"{path}: unlabelled must be one of {', '.join(SENSITIVITY)}")
        for name, label in self.cleared.items():
            if label not in SENSITIVITY:
                raise ConfigError(f"{path}: cleared: {name}: {label} is not one of {', '.join(SENSITIVITY)}")
        _check_readers(path, self.readers)
        for rule in self.jobs:
            if "task" not in rule or ("writes" in rule) == ("builds" in rule):
                raise ConfigError(f"{path}: every job needs a task, and either writes or builds: {rule}")
        for rule in self.code:
            if "file" not in rule or not ("writes" in rule or "runs" in rule):
                raise ConfigError(
                    f"{path}: code needs a file, and the tables it writes or what it runs: {rule}"
                )
        for entry in self.systems + self.consumers:
            if "id" not in entry or "name" not in entry:
                raise ConfigError(f"{path}: every system and consumer needs an id and a name: {entry}")
            if entry.get("sensitivity", "public") not in SENSITIVITY:
                raise ConfigError(f"{path}: {entry['id']} has an unknown sensitivity: {entry['sensitivity']}")

    def domain_of(self, file: str | None) -> str | None:
        """The domain of the longest folder in `domains` that holds this file."""
        folders = [f for f in self.domains if file and file.startswith(f.rstrip("/") + "/")]
        return self.domains[max(folders, key=len)] if folders else None


def _check_readers(path: Path, readers: dict[str, Any]) -> None:
    if not readers:
        return
    if unknown := set(readers) - {*IAP, "audience", "who"}:
        raise ConfigError(f"{path}: unknown settings for readers: {', '.join(sorted(unknown))}")
    if not readers.get("audience"):
        raise ConfigError(
            f"{path}: readers need the audience of the sign-in, or a note for another site works"
        )
    address = urlsplit(readers.get("keys", IAP["keys"]))
    if address.scheme != "https" and address.hostname not in ("127.0.0.1", "localhost"):
        raise ConfigError(f"{path}: the keys of the sign-in have to come from an https address")
    if not str(readers.get("sign_out", "/")).startswith(("/", "https://")):
        raise ConfigError(f"{path}: sign_out has to be an address that starts with / or https://")
    for name, level in (readers.get("who") or {}).items():
        if level not in SENSITIVITY or "@" not in str(name):
            raise ConfigError(f"{path}: readers: {name}: {level} is not an address and a level")

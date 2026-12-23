"""Who opens the served canvas, and how much of it is for them.

Signing in is the work of something in front, such as Google's Identity-Aware Proxy or Cloudflare Access. It
sends along a signed note about who asks. Only the signature counts: anyone who reaches the port can send
a header.
"""

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from html import escape
from pathlib import Path
from typing import Any

from .config import IAP, Config
from .graph import SENSITIVITY, ConfigError

SIGNED = ["ES256", "RS256"]  # With a key that only the other side has.
REFUSAL = """<!doctype html><meta name="viewport" content="width=device-width"><title>PipeOPS</title>
<style>:root {{ color-scheme: light dark; font: 17px system-ui; margin: 35vh 24px; text-align: center }}
</style>
<p>{}{}"""
CLOCKS = 30  # Seconds that two of them may differ.


class Unknown(Exception):
    """Nobody signed in, or nothing is meant for them."""

    def __init__(self, status: int, why: str):
        super().__init__(why)
        self.status = status


@dataclass(frozen=True)
class Reader:
    name: str
    audience: str


class SignIn:
    """The `readers` in pipeops.yml. It is read again when it changes, so that whoever is taken out is out."""

    def __init__(self, path: Path, most: str):
        try:
            import jwt  # noqa: F401
        except ImportError:
            raise ConfigError("readers sign in with a signed note: install pipeops[readers]") from None
        self.path, self.most = path, most
        self._read()
        if not self.levels:
            raise ConfigError(f"{path}: readers need `who`: an address, or @ and a domain, and a level")

    def _read(self) -> None:
        stamp = self.path.stat().st_mtime_ns
        rule = Config.load(self.path).readers
        self.audience = rule.get("audience")
        self.header, self.keys, self.issuer = (rule.get(k, IAP[k]) for k in ("header", "keys", "issuer"))
        self.sign_out = rule.get("sign_out", None if "issuer" in rule else IAP["sign_out"])
        self.who = {str(name).lower(): level for name, level in (rule.get("who") or {}).items()}
        self.stamp = stamp  # At last: after a file that can't be read, the old list no longer counts.

    def refresh(self) -> None:
        if self.path.stat().st_mtime_ns != self.stamp:
            self._read()

    @property
    def levels(self) -> set[str]:
        return {self._at_most(level) for level in self.who.values()}

    def _at_most(self, level: str) -> str:
        return min(level, self.most, key=SENSITIVITY.__getitem__)

    def reader(self, headers: Mapping[str, str]) -> Reader:
        try:
            self.refresh()
        except Exception as error:
            print(f"pipeops: nobody can open the canvas: {error}", file=sys.stderr)
            raise Unknown(403, "Who may open this can't be read") from None
        name = self._signed(headers.get(self.header))
        level = self.who.get(name) or self.who.get("@" + name.rpartition("@")[2])
        if not level:
            raise Unknown(403, f"Nothing here is shared with {name}")
        return Reader(name, self._at_most(level))

    def refusal(self, error: Unknown) -> bytes:
        """A page with a way out: what is in front may still take them for signed in."""
        words = "Sign in again" if error.status == 401 else "Use another account"
        way = f'<p><a href="{escape(self.sign_out)}">{words}</a>' if self.sign_out else ""
        return REFUSAL.format(escape(str(error)), way).encode()

    def _signed(self, note: str | None) -> str:
        if not note:
            raise Unknown(401, "Open this through the address where you sign in")
        import jwt

        note = note.removeprefix("Bearer ")  # As oauth2-proxy sends it, in `authorization`.
        try:
            key = _keys(self.keys).get_signing_key_from_jwt(note).key
            said: dict[str, Any] = jwt.decode(
                note, key, SIGNED, audience=self.audience, issuer=self.issuer, leeway=CLOCKS,
                options={"require": ["exp", "iat", "aud", "iss", "email"]},
            )  # fmt: skip
        except Exception as error:  # Whatever is wrong with it, it proves nothing.
            print(f"pipeops: a sign-in was refused: {type(error).__name__}", file=sys.stderr)
            raise Unknown(401, "Your sign-in is over") from None
        name = said["email"]
        if not isinstance(name, str) or "@" not in name or said.get("email_verified") is False:
            raise Unknown(401, "Your sign-in names no address that was checked")
        return name.lower()


@cache
def _keys(address: str) -> Any:
    """They change now and then. A new one is fetched when a note names it."""
    import jwt

    return jwt.PyJWKClient(address, lifespan=3000, timeout=10)

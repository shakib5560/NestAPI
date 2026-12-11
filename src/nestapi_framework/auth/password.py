from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from nestapi_framework.common.enums import Scope
from nestapi_framework.decorators.injectable import Injectable


@Injectable(scope=Scope.SINGLETON)
class PasswordService:
    """Memory-hard `scrypt` password hasher and constant-time verifier (zero external deps)."""

    def __init__(
        self,
        *,
        n: int = 16384,
        r: int = 8,
        p: int = 1,
        dklen: int = 32,
    ) -> None:
        self._n = n
        self._r = r
        self._p = p
        self._dklen = dklen

    def hash_password(self, plain_password: str) -> str:
        """Hash `plain_password` with a random 128-bit salt using `hashlib.scrypt`."""
        salt = secrets.token_bytes(16)
        maxmem = 128 * self._n * self._r * 2
        derived = hashlib.scrypt(
            plain_password.encode("utf-8"),
            salt=salt,
            n=self._n,
            r=self._r,
            p=self._p,
            maxmem=maxmem,
            dklen=self._dklen,
        )
        salt_b64 = base64.b64encode(salt).decode("ascii")
        hash_b64 = base64.b64encode(derived).decode("ascii")
        return f"$scrypt$n={self._n},r={self._r},p={self._p}${salt_b64}${hash_b64}"

    def verify_password(self, plain_password: str, hashed_password: str) -> bool:
        """Verify `plain_password` against a `$scrypt$...` PHC string in constant time."""
        try:
            parts = hashed_password.split("$")
            if len(parts) != 5 or parts[1] != "scrypt":
                return False
            params = dict(item.split("=") for item in parts[2].split(","))
            n = int(params["n"])
            r = int(params["r"])
            p = int(params["p"])
            salt = base64.b64decode(parts[3])
            expected = base64.b64decode(parts[4])
            maxmem = 128 * n * r * 2
            candidate = hashlib.scrypt(
                plain_password.encode("utf-8"),
                salt=salt,
                n=n,
                r=r,
                p=p,
                maxmem=maxmem,
                dklen=len(expected),
            )
            return hmac.compare_digest(candidate, expected)
        except Exception:
            return False

    def needs_rehash(self, hashed_password: str) -> bool:
        """Return `True` if `hashed_password` was created with different cost parameters."""
        prefix = f"$scrypt$n={self._n},r={self._r},p={self._p}$"
        return not hashed_password.startswith(prefix)

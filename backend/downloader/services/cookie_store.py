"""Encrypted storage of the imported cookie file.

- AES-256-GCM (pycryptodomex, already installed with `yt-dlp[default]`).
- Key: YTMOVIE_COOKIES_KEY, else a `cookies.key` file (mode 0600) created in YTMOVIE_DATA_DIR.
- No clear-text cookie on disk, except the temporary copy yt-dlp must read (private 0700 folder,
  overwritten and removed as soon as the operation ends).
- Nothing here writes a cookie to a log or an error message.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import logging
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Iterator

from django.conf import settings

log = logging.getLogger("ytmovie")

MAGIC = b"YTMC1"
NONCE_LEN, TAG_LEN = 12, 16
STORE_NAME = "cookies.enc"
KEY_NAME = "cookies.key"
STALE_TEMP_SECONDS = 3600
_lock = threading.RLock()


class CookieStoreError(Exception):
    """Storage problem; `message` is meant for the user and never holds secret content."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def data_dir() -> Path:
    path = Path(settings.YTMOVIE_DATA_DIR)
    try:
        path.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(path, 0o700)
    except OSError as exc:
        raise CookieStoreError(
            "data_dir",
            f"Le dossier de données du serveur est inaccessible ({exc.strerror or exc}). Vérifiez YTMOVIE_DATA_DIR.",
        ) from exc
    return path


def store_path() -> Path:
    return data_dir() / STORE_NAME


def _aes():
    try:
        from Cryptodome.Cipher import AES
    except ImportError:
        raise CookieStoreError(
            "crypto_unavailable",
            "Le chiffrement est indisponible (pycryptodomex manquant) : les cookies ne seront pas "
            "enregistrés en clair. Installez-le avec « pip install pycryptodomex ».",
        ) from None
    return AES


def _write_private(path: Path, data: bytes, exclusive: bool = False) -> None:
    """Atomically write a file readable by its owner only."""
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if exclusive:
            os.link(tmp, path)  # fails if the file already exists (race between two start-ups)
            os.unlink(tmp)
        else:
            os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _key() -> bytes:
    configured = settings.YTMOVIE_COOKIES_KEY
    if configured:
        try:
            key = base64.urlsafe_b64decode(configured + "=" * (-len(configured) % 4))
        except (binascii.Error, ValueError):
            key = b""
        if len(key) != 32:
            raise CookieStoreError(
                "bad_key", "YTMOVIE_COOKIES_KEY est invalide : il faut 32 octets encodés en base64 URL-safe."
            )
        return key
    path = data_dir() / KEY_NAME
    with _lock:
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            try:
                _write_private(path, base64.urlsafe_b64encode(secrets.token_bytes(32)), exclusive=True)
            except FileExistsError:
                pass
            raw = path.read_bytes()
        except OSError as exc:
            raise CookieStoreError("key_unreadable", f"Clé de chiffrement illisible ({exc.strerror or exc}).") from exc
    try:
        key = base64.urlsafe_b64decode(raw.strip() + b"=" * (-len(raw.strip()) % 4))
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != 32:
        raise CookieStoreError("bad_key", "Le fichier de clé de chiffrement est corrompu.")
    return key


def encrypt(plain: bytes) -> bytes:
    nonce = secrets.token_bytes(NONCE_LEN)
    cipher = _aes().new(_key(), _aes().MODE_GCM, nonce=nonce, mac_len=TAG_LEN)
    cipher.update(MAGIC)
    body, tag = cipher.encrypt_and_digest(plain)
    return MAGIC + nonce + tag + body


def decrypt(blob: bytes) -> bytes:
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + NONCE_LEN + TAG_LEN:
        raise CookieStoreError("corrupt", "Le fichier de cookies enregistré est corrompu : réimportez-le.")
    nonce = blob[len(MAGIC) : len(MAGIC) + NONCE_LEN]
    tag = blob[len(MAGIC) + NONCE_LEN : len(MAGIC) + NONCE_LEN + TAG_LEN]
    body = blob[len(MAGIC) + NONCE_LEN + TAG_LEN :]
    cipher = _aes().new(_key(), _aes().MODE_GCM, nonce=nonce, mac_len=TAG_LEN)
    cipher.update(MAGIC)
    try:
        return cipher.decrypt_and_verify(body, tag)
    except ValueError:
        raise CookieStoreError(
            "wrong_key",
            "Impossible de déchiffrer les cookies enregistrés : la clé de chiffrement a changé ou "
            "le fichier est altéré. Réimportez vos cookies.",
        ) from None


def exists() -> bool:
    try:
        return store_path().is_file()
    except CookieStoreError:
        return False


def save(text: str) -> None:
    """Encrypt and save the cookie file (atomically replacing the previous one)."""
    blob = encrypt(text.encode("utf-8"))
    with _lock:
        try:
            _write_private(store_path(), blob)
        except OSError as exc:
            raise CookieStoreError("write", f"Enregistrement impossible ({exc.strerror or exc}).") from exc


def load() -> str | None:
    with _lock:
        try:
            blob = store_path().read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise CookieStoreError(
                "read", f"Lecture impossible du fichier de cookies ({exc.strerror or exc})."
            ) from exc
    return decrypt(blob).decode("utf-8")


def secure_delete(path: Path) -> None:
    """Overwrite the content, then delete. (On SSDs or journaling file systems overwriting is not
    guaranteed, which is why the stored file is encrypted anyway.)
    """
    try:
        size = path.stat().st_size
        with open(path, "r+b") as handle:
            handle.write(secrets.token_bytes(size))
            handle.flush()
            os.fsync(handle.fileno())
    except FileNotFoundError:
        return
    except OSError as exc:
        log.warning("Écrasement impossible avant suppression : %s", exc.strerror or exc)
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def delete() -> bool:
    """Delete the encrypted cookie file. Return False if there was none."""
    with _lock:
        path = store_path()
        if not path.exists():
            return False
        try:
            secure_delete(path)
        except OSError as exc:
            raise CookieStoreError("delete", f"Suppression impossible ({exc.strerror or exc}).") from exc
        return True


def _temp_root() -> Path:
    root = data_dir() / "tmp"
    root.mkdir(exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(root, 0o700)
    return root


def purge_stale_temp() -> None:
    """Remove forgotten temporary copies (server killed during a download)."""
    try:
        root = _temp_root()
        for folder in root.iterdir():
            if folder.is_dir() and time.time() - folder.stat().st_mtime > STALE_TEMP_SECONDS:
                for item in folder.iterdir():
                    secure_delete(item)
                folder.rmdir()
    except (OSError, CookieStoreError) as exc:
        log.warning("Nettoyage des copies temporaires de cookies impossible : %s", exc)


@contextlib.contextmanager
def plaintext_copy() -> Iterator[tuple[Path, str]]:
    """Decrypted copy (0600, folder 0700) for yt-dlp, destroyed on exit.

    Returns (path, original content). yt-dlp rewrites this file with the cookies renewed by YouTube:
    the caller can read them before destruction.
    """
    original = load()
    if original is None:
        raise CookieStoreError("missing", "Aucun fichier de cookies importé n'est enregistré.")
    purge_stale_temp()
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=_temp_root()))
    path = folder / "cookies.txt"
    try:
        os.chmod(folder, 0o700)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(original.encode("utf-8"))
        yield path, original
    finally:
        with contextlib.suppress(OSError):
            secure_delete(path)
        with contextlib.suppress(OSError):
            folder.rmdir()

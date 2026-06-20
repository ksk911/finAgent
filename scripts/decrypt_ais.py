#!/usr/bin/env python3
"""Decrypt AIS (Annual Information Statement) JSON files
downloaded from the Indian Income Tax portal.

Based on: https://gist.github.com/theamanbhargava/bded50e43ceec109925198aba9508b96

Format:
  - First 32 hex characters: 16-byte IV
  - Next 32 hex characters: 16-byte salt
  - Remaining: ciphertext (base64 or hex)
  - Key derivation: PBKDF2-HMAC-SHA256, 1000 iterations, 32-byte key
  - Cipher: AES-256-CBC with PKCS#7 padding

Usage:
    python scripts/decrypt_ais.py <PAN> <DOB_ddmmyyyy>
    python scripts/decrypt_ais.py <PAN> <DOB_ddmmyyyy> --password 'FULL_PASSWORD'
"""
import argparse
import json
import sys
import base64
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import padding, hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.backends import default_backend

# ─── Configuration ────────────────────────────────────────────────────────────
INPUT_FILE = Path.home() / "Downloads" / "XXXPJ9383X_2025-26_AIS_18062026.json"
OUTPUT_FILE = INPUT_FILE.with_name(f"{INPUT_FILE.stem}_decrypted.json")

# Known middle segment used by AIS utility (observed as of June 2026)
PASSWORD_MIDDLE = "GQ39%*g"


def _load_encrypted_payload(filepath: Path) -> tuple[bytes, bytes, bytes]:
    """Parse the encrypted file into (iv, salt, ciphertext)."""
    raw = filepath.read_text(encoding="utf-8").strip()

    # Some exports wrap the content in JSON string quotes
    if raw.startswith('"') and raw.endswith('"'):
        raw = json.loads(raw)

    if len(raw) < 64:
        raise ValueError(
            "Encrypted AIS file is too short. "
            "Expected IV(32 hex) + salt(32 hex) + ciphertext."
        )

    iv_hex = raw[:32]
    salt_hex = raw[32:64]
    ciphertext_part = raw[64:]

    try:
        iv = bytes.fromhex(iv_hex)
        salt = bytes.fromhex(salt_hex)
    except ValueError as exc:
        raise ValueError(
            "The first 64 characters of the AIS file must be hexadecimal IV + salt."
        ) from exc

    # Ciphertext can be base64 or hex
    try:
        ciphertext = base64.b64decode(ciphertext_part, validate=True)
    except Exception:
        try:
            ciphertext = bytes.fromhex(ciphertext_part)
        except ValueError as exc:
            raise ValueError(
                "Ciphertext must be valid Base64 or hexadecimal data."
            ) from exc

    if not ciphertext:
        raise ValueError("Ciphertext payload is empty.")

    return iv, salt, ciphertext


def _password_candidates(pan: str, dob: str, password_middle: str | None = None) -> list[str]:
    """Generate password candidates from PAN + DOB."""
    lower_pan = pan.lower()
    upper_pan = pan.upper()

    candidates = []
    seen = set()

    def add(candidate):
        if candidate not in seen:
            seen.add(candidate)
            candidates.append(candidate)

    if password_middle is not None:
        add(f"{lower_pan}{password_middle}{dob}")
        return candidates

    # Try the currently observed AIS utility format first, then simpler variants
    add(f"{lower_pan}{PASSWORD_MIDDLE}{dob}")
    add(f"{lower_pan}{dob}")
    add(f"{upper_pan}{dob}")

    return candidates


def _decrypt_with_password(iv: bytes, salt: bytes, ciphertext: bytes, password: str) -> str:
    """Derive key via PBKDF2 and decrypt AES-CBC ciphertext."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=1000,
        backend=default_backend(),
    )
    key = kdf.derive(password.encode("utf-8"))

    cipher = Cipher(algorithms.AES(key), modes.CBC(iv), backend=default_backend())
    decryptor = cipher.decryptor()
    padded_plaintext = decryptor.update(ciphertext) + decryptor.finalize()

    # Remove PKCS#7 padding
    unpadder = padding.PKCS7(128).unpadder()
    plaintext = unpadder.update(padded_plaintext) + unpadder.finalize()

    return plaintext.decode("utf-8")


def decrypt_ais(filepath: Path, pan: str, dob: str,
                password_middle: str | None = None,
                password: str | None = None) -> dict:
    """Decrypt an AIS JSON file and return parsed JSON data."""
    iv, salt, ciphertext = _load_encrypted_payload(filepath)

    if password is not None:
        candidates = [password]
    else:
        candidates = _password_candidates(pan, dob, password_middle=password_middle)

    last_error = None
    plaintext = None

    for candidate in candidates:
        try:
            plaintext = _decrypt_with_password(iv, salt, ciphertext, candidate)
            print(f"  ✓ Password worked: {candidate[:4]}{'*' * (len(candidate) - 4)}")
            break
        except Exception as exc:
            last_error = exc

    if plaintext is None:
        raise ValueError(
            "Decryption failed. Check PAN, DOB, and that the AIS file is the "
            "encrypted utility JSON. Try --password if auto-detection fails."
        ) from last_error

    try:
        data = json.loads(plaintext)
    except json.JSONDecodeError as exc:
        # Write raw output for debugging
        debug_path = filepath.with_name(f"{filepath.stem}_raw_decrypted.txt")
        debug_path.write_text(plaintext[:2000])
        raise ValueError(
            f"Decryption completed but result is not valid JSON. "
            f"First 200 chars written to {debug_path}"
        ) from exc

    return data


def _print_structure(obj, indent=0, max_depth=3):
    """Print a summary of JSON structure."""
    if indent > max_depth * 2:
        return

    if isinstance(obj, dict):
        for key in list(obj.keys())[:20]:
            val = obj[key]
            if isinstance(val, dict):
                print(" " * indent + f"📁 {key}: ({len(val)} keys)")
                _print_structure(val, indent + 2, max_depth)
            elif isinstance(val, list):
                print(" " * indent + f"📋 {key}: [{len(val)} items]")
                if val and isinstance(val[0], dict):
                    print(" " * (indent + 2) + f"  [0] keys: {list(val[0].keys())[:8]}")
            else:
                display = str(val)[:80]
                print(" " * indent + f"  {key}: {display}")
    elif isinstance(obj, list):
        print(" " * indent + f"[list of {len(obj)} items]")
        if obj and isinstance(obj[0], dict):
            print(" " * (indent + 2) + f"[0] keys: {list(obj[0].keys())[:8]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pan", help="PAN number (e.g. ABCPD1234E)")
    parser.add_argument("dob", help="Date of birth in ddmmyyyy format (e.g. 15061990)")
    parser.add_argument(
        "--password-middle", default=None,
        help="Middle segment between PAN and DOB in password construction",
    )
    parser.add_argument(
        "--password", default=None,
        help="Full password to use directly (bypasses PAN+DOB construction)",
    )
    parser.add_argument(
        "--input", default=None,
        help=f"Input file path (default: {INPUT_FILE})",
    )
    args = parser.parse_args()

    filepath = Path(args.input) if args.input else INPUT_FILE
    if not filepath.exists():
        print(f"ERROR: File not found: {filepath}")
        sys.exit(1)

    print(f"📄 Input: {filepath}")
    print(f"   Size: {filepath.stat().st_size:,} bytes")
    print(f"   PAN: {args.pan}")
    print(f"   DOB: {args.dob}")
    print(f"   Attempting decryption...")
    print()

    try:
        data = decrypt_ais(
            filepath, args.pan, args.dob,
            password_middle=args.password_middle,
            password=args.password,
        )
    except ValueError as e:
        print(f"\n❌ FAILED: {e}")
        sys.exit(1)

    output = Path(args.input).with_name(f"{Path(args.input).stem}_decrypted.json") if args.input else OUTPUT_FILE
    output.write_text(json.dumps(data, indent=2, ensure_ascii=False))

    print(f"\n✅ Decrypted successfully!")
    print(f"   Output: {output}")
    print(f"   Size: {output.stat().st_size:,} bytes")
    print(f"   Top-level keys: {list(data.keys())[:10]}")
    print()
    print("─── Structure Summary ───")
    _print_structure(data, max_depth=3)


if __name__ == "__main__":
    main()

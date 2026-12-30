"""Download and verify the pinned public Qwen model used by the optional local AI profile."""

import hashlib
import os
from pathlib import Path

import httpx

URL = "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf"
CHECKSUM = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
TARGET = Path(__file__).resolve().parents[1] / "data" / "models" / "qwen.gguf"


def verify(path):
    with path.open("rb") as data:
        if hashlib.file_digest(data, "sha256").hexdigest() != CHECKSUM:
            raise ValueError(f"Unexpected model checksum for {path}")


if __name__ == "__main__":
    if TARGET.exists():
        verify(TARGET)
    else:
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        temporary = TARGET.with_suffix(".gguf.part")
        with httpx.stream("GET", URL, follow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            with temporary.open("wb") as dest:
                for chunk in response.iter_bytes():
                    dest.write(chunk)
        verify(temporary)
        os.replace(temporary, TARGET)
    print(f"Verified {TARGET}")

"""The manifest describes a file: its name, size and the SHA-256 of each chunk.

It plays the role of a .torrent file. The downloader trusts the manifest and
checks every chunk against it, so a bad peer cannot corrupt the result.
"""
import hashlib
import os

DEFAULT_CHUNK = 1024 * 1024           # 1 MiB


def build(path, chunk_size=DEFAULT_CHUNK):
    hashes = []
    whole = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while block := f.read(chunk_size):
            hashes.append(hashlib.sha256(block).hexdigest())
            whole.update(block)
            size += len(block)
    return {
        "name": os.path.basename(path),
        "size": size,
        "chunk_size": chunk_size,
        "sha256": whole.hexdigest(),
        "file_id": make_id(size, chunk_size, hashes),
        "hashes": hashes,
    }


def make_id(size, chunk_size, hashes):
    """The id covers the chunk size too: the same file cut differently is a
    different set of chunks, and the two must not be mixed."""
    return hashlib.sha256(f"{size}:{chunk_size}:{''.join(hashes)}".encode()).hexdigest()


def check(manifest):
    """Reject a manifest that is damaged or does not match its own id."""
    size, chunk, hashes = manifest["size"], manifest["chunk_size"], manifest["hashes"]
    if size < 0 or chunk <= 0 or len(hashes) != -(-size // chunk):
        raise ValueError("manifest sizes do not add up")
    if manifest["file_id"] != make_id(size, chunk, hashes):
        raise ValueError("manifest does not match its id")


def chunk_length(manifest, index):
    """All chunks are chunk_size long except possibly the last one."""
    start = index * manifest["chunk_size"]
    return min(manifest["chunk_size"], manifest["size"] - start)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(DEFAULT_CHUNK):
            h.update(block)
    return h.hexdigest()

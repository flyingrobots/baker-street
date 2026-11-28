"""Read the bounded reviewed inclusion list and construct its checksum manifest."""

import errno
import hashlib
import os
import stat
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path, PurePosixPath
from typing import BinaryIO

FILE_BYTES = 1048576
PAYLOAD_BYTES = 4194304


@contextmanager
def open_source(root: Path, name: str) -> Iterator[BinaryIO]:
    """Hold every source ancestor while opening a leaf without following links."""
    if os.name != "posix":
        message = "POSIX directory descriptor operations are required"
        raise ValueError(message)
    source = root.absolute() / name
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        with ExitStack() as cleanup:
            parent = os.open(source.anchor, directory_flags)
            cleanup.callback(os.close, parent)
            for component in source.parts[1:-1]:
                parent = os.open(component, directory_flags, dir_fd=parent)
                cleanup.callback(os.close, parent)
            descriptor = os.open(
                source.name,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=parent,
            )
            with os.fdopen(descriptor, "rb") as stream:
                yield stream
    except OSError as error:
        if error.errno not in {errno.ELOOP, errno.ENOTDIR}:
            raise
        message = f"Symlinks are not release inputs: {name}"
        raise ValueError(message) from error


def read_payload(root: Path, names: tuple[str, ...]) -> dict[str, bytes]:
    """Read regular, unsymlinked selected files before any destination is created."""
    payload: dict[str, bytes] = {}
    total = 0
    for name in sorted(names):
        parts = PurePosixPath(name).parts
        if (
            not parts
            or name.startswith("/")
            or ".." in parts
            or "\\" in name
            or str(PurePosixPath(name)) != name
            or name == "SHA256SUMS"
            or name in payload
        ):
            message = "Invalid release inclusion name"
            raise ValueError(message)
        with open_source(root, name) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                message = f"Regular release input required: {name}"
                raise ValueError(message)
            content = stream.read(FILE_BYTES + 1)
        total += len(content)
        if len(content) > FILE_BYTES or total > PAYLOAD_BYTES:
            message = "Release payload exceeds its byte allowance"
            raise ValueError(message)
        payload[name] = content
    payload["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(content).hexdigest()}  {name}\n"
        for name, content in payload.items()
    ).encode("utf-8")
    return payload

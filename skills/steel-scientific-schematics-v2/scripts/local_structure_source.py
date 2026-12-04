"""Read and verify one local source selected by the structure catalog."""
from contextlib import ExitStack, contextmanager, nullcontext
import hashlib
from lzma import LZMAError
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Timer
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError


CHUNK_SIZE = 1024 * 1024
UNRAR_TIMEOUT_SECONDS = 90
RAR_SIGNATURES = (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")


class SourceValidationError(ValueError):
    """The declared source cannot safely supply the registered bytes."""


def _reserved_windows_name(part):
    return (ntpath.isreserved(part) if hasattr(ntpath, "isreserved")
            else PureWindowsPath(part).is_reserved())


def _is_redirected(info):
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _local_windows_drive(anchor):
    from ctypes import WinDLL, wintypes

    get_drive_type = WinDLL("kernel32", use_last_error=True).GetDriveTypeW
    get_drive_type.argtypes = [wintypes.LPCWSTR]
    get_drive_type.restype = wintypes.UINT
    return get_drive_type(anchor) in (2, 3, 5, 6)  # Removable, fixed, optical or RAM.


def local_path(value):
    """Resolve a local path lexically and verify its drive and existing ancestors."""
    try:
        raw = os.fspath(value)
    except TypeError:
        raise SourceValidationError("A local filesystem path is required") from None
    if not isinstance(raw, str) or not raw or any(ord(char) < 32 for char in raw):
        raise SourceValidationError("A local filesystem path is required")
    windows_spelling = raw.replace("/", "\\")
    windows_drive = os.name == "nt" and re.match(r"^[a-zA-Z]:\\(?!\\)", windows_spelling)
    unqualified = windows_spelling[2:] if windows_drive else windows_spelling
    if windows_spelling.startswith(("\\\\", "\\??\\")) or ":" in unqualified:
        raise SourceValidationError("A local filesystem path is required")

    try:
        path = Path(os.path.abspath(raw))
        anchor = path.anchor
        if os.name == "nt" and (not re.fullmatch(r"[a-zA-Z]:\\", anchor)
                                or not _local_windows_drive(anchor)):
            raise SourceValidationError("A local filesystem drive is required")
        parent = Path(anchor)
        for part in path.parts[1:]:
            if _reserved_windows_name(part):
                raise SourceValidationError("A local filesystem path is required")
        for part in path.parts[1:]:
            parent /= part
            try:
                info = parent.lstat()
            except FileNotFoundError:
                break  # The caller may be creating a local output path.
            if _is_redirected(info):
                raise SourceValidationError("Local path contains a link or reparse point")
    except OSError:
        raise SourceValidationError("Unable to verify the local filesystem path") from None
    return path


def _relative_parts(value, *, zip_literal=False):
    if not isinstance(value, str) or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise SourceValidationError("Invalid relative source location")
    parts = value.replace("\\", "/").split("/")
    if any(not part or part.endswith((".", " ")) or ":" in part for part in parts):
        raise SourceValidationError("Invalid relative source location")
    if not zip_literal:
        for part in parts:
            if _reserved_windows_name(part) or any(char in '<>"|?*' for char in part):
                raise SourceValidationError("Invalid relative source location")
    return parts


def _declared_hash(value):
    if not isinstance(value, str) or re.fullmatch(r"[a-fA-F0-9]{64}", value) is None:
        raise SourceValidationError("Missing or invalid registered SHA-256")
    return value.lower()


def _checked_path(root, locator):
    parts = _relative_parts(locator)
    directory = local_path(root)
    if not directory.is_dir():
        raise SourceValidationError("Source root must be a directory")
    path = local_path(directory.joinpath(*parts))
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or _is_redirected(info):
        raise SourceValidationError("Source must be a regular file within its registered root")
    return path, info


def _check_opened_reference(path, stream, checked):
    current = local_path(path).lstat()
    opened = os.fstat(stream.fileno())
    if (not stat.S_ISREG(opened.st_mode) or not stat.S_ISREG(current.st_mode)
            or not os.path.samestat(checked, opened) or not os.path.samestat(current, opened)
            or (opened.st_size, opened.st_mtime_ns) != (checked.st_size, checked.st_mtime_ns)
            or _is_redirected(current)):
        raise SourceValidationError("Registered file reference changed during access")


@contextmanager
def _opened_source(root, locator):
    path, checked = _checked_path(root, locator)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        _check_opened_reference(path, stream, checked)
        yield path, stream, checked


def _verify_bytes(stream, size, sha256, snapshot=None):
    count = 0
    digest = hashlib.sha256()
    with snapshot.open("xb") if snapshot is not None else nullcontext() as output:
        while chunk := stream.read(min(CHUNK_SIZE, size - count + 1)):
            count += len(chunk)
            if count > size:
                raise SourceValidationError("Registered source byte count does not match")
            digest.update(chunk)
            if output is not None:
                output.write(chunk)
        if count != size:
            raise SourceValidationError("Registered source byte count does not match")
        if digest.hexdigest() != sha256:
            raise SourceValidationError("Registered source SHA-256 does not match")


def _zip_member(archive, member, size, sha256, snapshot):
    _relative_parts(member, zip_literal=True)
    with ZipFile(archive) as package:
        matches = [info for info in package.infolist() if info.orig_filename == member]
        if len(matches) != 1:
            raise SourceValidationError("ZIP member must match exactly one archive entry")
        info, = matches
        unix_type = stat.S_IFMT(info.external_attr >> 16) if info.create_system == 3 else 0
        if info.is_dir() or info.external_attr & 0x10 or unix_type not in (0, stat.S_IFREG):
            raise SourceValidationError("ZIP member must be a regular file")
        if info.file_size != size:
            raise SourceValidationError("Registered source byte count does not match")
        with package.open(info) as stream:
            _verify_bytes(stream, size, sha256, snapshot)


def _rar_member(archive, member, size, sha256, snapshot, unrar_path):
    if unrar_path is None:
        raise SourceValidationError("A local UnRAR executable is required for this archive")
    reader = local_path(unrar_path)
    if not reader.is_file() or (os.name == "nt" and reader.suffix.lower() != ".exe"):
        raise SourceValidationError("Configured local UnRAR executable is unavailable")
    selector = os.sep.join(_relative_parts(member))
    common = ["-cfg-", "-p-", "-@", "-c-"]
    arguments = ["--", archive.name, selector]
    options = dict(cwd=archive.parent, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                   stderr=subprocess.DEVNULL)
    encoding = ["-scfr"] if os.name == "nt" else []
    listing = subprocess.run([reader, "lb", *common, *encoding, *arguments],
                             **options, timeout=UNRAR_TIMEOUT_SECONDS)
    expected = (selector + "\n").encode("utf-8")
    expected_windows = (selector + "\r\n").encode("utf-8")
    if listing.returncode or listing.stdout not in (expected, expected_windows):
        raise SourceValidationError("RAR selector must match exactly the registered member")

    with subprocess.Popen([reader, "p", *common, "-inul", "-ol-", *arguments], **options) as process:
        expired = Event()

        def stop_unrar():
            if process.poll() is None:
                expired.set()
                process.kill()

        watchdog = Timer(UNRAR_TIMEOUT_SECONDS, stop_unrar)
        watchdog.start()
        try:
            _verify_bytes(process.stdout, size, sha256, snapshot)
            returncode = process.wait()
        finally:
            watchdog.cancel()
            watchdog.join()
            if process.poll() is None:
                process.kill()
            if expired.is_set():
                raise SourceValidationError("UnRAR print timed out") from None
        if returncode:
            raise SourceValidationError("UnRAR could not print the registered member")


@contextmanager
def verified_source(entry, root, *, unrar_path=None):
    """Yield a verified regular file reference or a private archive-member snapshot.

    The ordinary file remains at its registered path. The parser must check that
    the digest of the bytes it read still agrees with the catalog entry.
    """
    size = entry.get("file_size")
    if type(size) is not int or size < 0:
        raise SourceValidationError("Missing or invalid registered byte count")
    sha256 = _declared_hash(entry.get("sha256"))
    archive_path = entry.get("archive_path")
    member = entry.get("archive_member")
    archive_sha256 = entry.get("archive_sha256")
    ordinary = archive_path is None and member is None and archive_sha256 is None

    with ExitStack() as active:
        try:
            if ordinary:
                verified, stream, checked = active.enter_context(_opened_source(root, entry.get("relative_path")))
                _verify_bytes(stream, size, sha256)
                _check_opened_reference(verified, stream, checked)
            else:
                archive_sha256 = _declared_hash(archive_sha256)
                _relative_parts(member, zip_literal=True)
                temporary = Path(active.enter_context(TemporaryDirectory(prefix="structure-source-")))
                verified = temporary / "structure"
                with _opened_source(root, archive_path) as (path, stream, checked):
                    signature = stream.read(8)
                    stream.seek(0)
                    if signature.startswith(RAR_SIGNATURES):
                        # UnRAR opens a file by name. Give it the archive bytes checked here.
                        archive = temporary / "archive.bin"
                        _verify_bytes(stream, checked.st_size, archive_sha256, archive)
                        _rar_member(archive, member, size, sha256, verified, unrar_path)
                        archive.unlink()
                    else:
                        _verify_bytes(stream, checked.st_size, archive_sha256)
                        stream.seek(0)
                        _zip_member(stream, member, size, sha256, verified)
                    _check_opened_reference(path, stream, checked)
        except SourceValidationError:
            raise
        except (OSError, BadZipFile, EOFError, LZMAError, ZlibError, RuntimeError, ValueError,
                NotImplementedError, subprocess.TimeoutExpired):
            raise SourceValidationError("Unable to read the registered local file or archive member") from None
        yield verified
        if ordinary:
            try:
                _check_opened_reference(verified, stream, checked)
            except (OSError, RuntimeError):
                raise SourceValidationError("Registered file reference changed during access") from None

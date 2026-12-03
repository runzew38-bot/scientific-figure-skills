"""Embed only explicitly granted local raster bytes; never interpret an asset as XML."""
import base64
import hashlib
import ntpath
from pathlib import Path, PureWindowsPath
import stat

from render_errors import RenderError
from validate_bundle import relative_path


class ImageAssets:
    def __init__(self, root, grants):
        if PureWindowsPath(root).drive.startswith("\\\\"):
            raise RenderError("asset root must be a local project directory")
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise RenderError("asset root must be a directory")
        self.grants = {(g["path"], g["sha256"], g["origin"], g["role"], g.get("reference_id"))
                       for g in grants}
        self.cache = {}

    def uri(self, node):
        image = node["image"]
        name = image["path"]
        relative_path(name)
        key = (name, image["sha256"], image["origin"], image["role"], node.get("reference_id"))
        if key not in self.grants:
            raise RenderError(f"{name}: no asset grant for this hash, origin, role and reference")
        if key in self.cache:
            return self.cache[key]
        path = self.root
        for part in name.split("/"):
            reserved = ntpath.isreserved(part) if hasattr(ntpath, "isreserved") else PureWindowsPath(part).is_reserved()
            if (reserved or part.endswith((" ", "."))
                    or any(ord(ch) < 32 or ch in '<>"|?*' for ch in part)):
                raise RenderError(f"unsafe asset path {name!r}")
            path /= part
            info = path.lstat()
            if (stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise RenderError(f"{name}: asset path contains a link or reparse point")
        if not path.is_relative_to(self.root) or not path.is_file():
            raise RenderError(f"{name}: asset outside resource directory or not a file")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != image["sha256"]:
            raise RenderError(f"{name}: SHA-256 mismatch")
        if data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") and data.endswith(b"IEND\xaeB`\x82"):
            mime = "image/png"
        elif data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
            mime = "image/jpeg"
        else:
            raise RenderError(f"{name}: expected a local PNG or JPEG raster")
        uri = "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii")
        self.cache[key] = uri
        return uri

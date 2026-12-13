"""ZIP archives of mesh files.

unpack() writes the mesh files of a ZIP archive to a folder and gives
(name, path) for each file that a reader of meshfix.check can read. The
other files of the archive (pictures, texts, a ZIP in the ZIP, files of
an unknown type) stay in the archive: unpack() gives their names as
"skipped". The files can have different formats: an STL, an OBJ and a STEP
file in one archive are three files to read.

SHARED CODE: OpenFOAM Studio can use the same module.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path, PurePosixPath

from .i18n import tr

SUFFIXES = (".zip",)
# Stop at a member that unpacks to more than this (a "ZIP bomb").
MAX_MEMBER = 4 << 30            # 4 GiB
MAX_TOTAL = 16 << 30            # 16 GiB for all the members


def is_archive(path) -> bool:
    """True for a file name with an archive suffix (.zip)."""
    return Path(str(path)).suffix.lower() in SUFFIXES


def _hidden(parts) -> bool:
    # Files of the system, not of the user: __MACOSX/…, ._name, .DS_Store.
    return any((p.startswith(".") and p not in (".", ".."))
               or p == "__MACOSX" for p in parts)


def members(path, suffixes) -> tuple[list, list]:
    """(mesh members, skipped members) of a ZIP archive, in the order of
    the names. `suffixes`: the file types to read (lower case, with the
    dot). A folder and a file of the system (__MACOSX, ._name) are not in
    the lists."""
    wanted = {s.lower() for s in suffixes}
    meshes, skipped = [], []
    with zipfile.ZipFile(str(path)) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            name = PurePosixPath(info.filename.replace("\\", "/"))
            if _hidden(name.parts):
                continue
            if name.suffix.lower() in wanted:
                meshes.append(info)
            else:
                skipped.append(str(name))
    meshes.sort(key=lambda i: i.filename.lower())
    return meshes, sorted(skipped, key=str.lower)


def _names(infos) -> list:
    """The body name of each member: the file name without the suffix.
    When two members have the same name (in different folders), the name
    has the folder too: «left/wing», «right/wing»."""
    stems = [PurePosixPath(i.filename.replace("\\", "/")) for i in infos]
    count: dict = {}
    for p in stems:
        count[p.stem.lower()] = count.get(p.stem.lower(), 0) + 1
    return [str(p.with_suffix("")) if count[p.stem.lower()] > 1 else p.stem
            for p in stems]


_BAD = '<>:"|?*'


def _safe_parts(name: PurePosixPath) -> list | None:
    """The parts of a member name as safe folder and file names, or None
    for a name that goes outside the folder (.., an absolute path)."""
    parts = []
    for p in name.parts:
        if p in ("", ".", "/") or p.endswith(":"):
            continue
        if p == "..":
            return None
        p = "".join("_" if c in _BAD or ord(c) < 32 else c for c in p)
        parts.append(p.rstrip(" .") or "_")
    return parts or None


def unpack(path, folder, suffixes, progress=None) -> tuple[list, list]:
    """Write the files of the ZIP archive `path` to `folder`, with their
    folders: a glTF file then finds its .bin file next to it.

    Gives ([(body name, path of a mesh file)], [skipped member names]).
    Only the files with a suffix in `suffixes` are mesh files.
    progress(name, i, n) is called before each mesh file. A member name
    with «..» is skipped: no file goes outside `folder`.
    ValueError when the file is not a ZIP archive or is too large."""
    name_of = Path(str(path)).name
    try:
        infos, skipped = members(path, suffixes)
        with zipfile.ZipFile(str(path)) as z:
            others = [i for i in z.infolist() if not i.is_dir()
                      and not _hidden(PurePosixPath(
                          i.filename.replace("\\", "/")).parts)
                      and i not in infos]
    except zipfile.BadZipFile as e:
        raise ValueError(tr("{name} is not a ZIP archive ({why}).",
                            name=name_of, why=e)) from None
    every = infos + [i for i in others
                     if i.filename not in {m.filename for m in infos}]
    total = sum(i.file_size for i in every)
    if any(i.file_size > MAX_MEMBER for i in every) or total > MAX_TOTAL:
        raise ValueError(tr("{name} unpacks to {size} GiB. This is too "
                            "large to open.", name=name_of,
                            size=f"{total / 2**30:.1f}"))
    root = Path(folder)
    out = []
    with zipfile.ZipFile(str(path)) as z:
        mesh_names = dict(zip((i.filename for i in infos), _names(infos)))
        k = 0
        for info in every:
            parts = _safe_parts(PurePosixPath(
                info.filename.replace("\\", "/")))
            body = mesh_names.get(info.filename)
            if parts is None:
                if body is not None:
                    skipped.append(info.filename)
                continue
            if body is not None and progress is not None:
                progress(parts[-1], k, len(infos))
                k += 1
            target = root.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            if body is not None:
                out.append((body, target))
    return out, skipped

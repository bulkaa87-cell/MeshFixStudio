"""MeshFix Studio (meshfix_studio.window): the window, the repair, the
export, and the close during a repair. The windows open off-screen
(QT_QPA_PLATFORM=offscreen).

1. The window: English by default (the computer language of the test is
   Ukrainian), the buttons, the method list of meshfix.methods, the
   Windows method gray when the service is not on this computer, no CFD
   layers in the view.
2. A small model with a hole: open (also by drag and drop), repair with
   meshfix -> 0 holes / flipped / non-manifold / degenerate and closed,
   export -> load the STL again -> the same counts and triangles, the
   units of the input file; Undo and Reset; the Ukrainian interface.
2b. The formats: an export in each format (the same counts, the units,
   the step «STL-safe output» only for STL and glTF), the format of the
   dialog filter, a 3MF with two bodies (each body repaired, the names
   kept, a merge said in the log).
2c. STEP (when OCP is installed): open a STEP file with two solids, a
   percent bar, the bodies and mm, File > STEP Detail reads it again,
   export to STL.
3. Close during a repair: in this process (the result is ignored, no
   error), and in a child process (it ends with exit code 0, without
   "QThread: Destroyed").

    python tests/test_app.py [-v] [--shots DIR]
"""

import _isolate  # noqa: F401  — first: temp settings, sys.path
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":                     # fonts for the off-screen pictures
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(
        os.environ.get("WINDIR", "C:\\Windows"), "Fonts"))
os.environ.setdefault("QT_API", "pyside6")

import numpy as np                                           # noqa: E402
import pyvista as pv                                         # noqa: E402
from PySide6 import QtCore, QtGui, QtWidgets                 # noqa: E402

from _isolate import ROOT, check, problems                   # noqa: E402

_asked = []
for _n, _r in (("question", QtWidgets.QMessageBox.Yes),
               ("warning", QtWidgets.QMessageBox.Ok),
               ("information", QtWidgets.QMessageBox.Ok),
               ("critical", QtWidgets.QMessageBox.Ok)):
    def _stub(*a, _r=_r, _n=_n, **k):
        _asked.append((_n, str(a[2])[:120] if len(a) > 2 else ""))
        return _r
    setattr(QtWidgets.QMessageBox, _n, staticmethod(_stub))

from meshfix import check as geo                             # noqa: E402
from meshfix import i18n                                     # noqa: E402
from meshfix import methods                                  # noqa: E402
from meshfix import winfix                                   # noqa: E402
import meshfix_cases as mc                                   # noqa: E402

VERBOSE = "-v" in sys.argv
SHOTS = (sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv
         else None)

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
TMP = tempfile.mkdtemp(prefix="meshfix_app_")


def pump(ms=200):
    end = QtCore.QDeadlineTimer(ms)
    while not end.hasExpired():
        app.processEvents(QtCore.QEventLoop.AllEvents, 30)


def wait(win, limit_ms=300_000):
    end = QtCore.QDeadlineTimer(limit_ms)
    while win.busy_now and not end.hasExpired():
        app.processEvents(QtCore.QEventLoop.AllEvents, 50)
    pump(300)
    return not win.busy_now


def actor_mesh(actor):
    """The mesh of an actor: foamview keeps .mesh, VTK the mapper data."""
    m = getattr(actor, "mesh", None)
    if m is not None:
        return m
    # VTK: pyvista keeps the data in mapper.dataset or only as the input of
    # the mapper (it depends on the way add_mesh connected it): the one that
    # has cells.
    import pyvista as pv
    mapper = actor.GetMapper()
    mapper.Update()
    found = [getattr(actor.mapper, "dataset", None),
             pv.wrap(mapper.GetInputDataObject(0, 0))]
    found = [f for f in found if f is not None]
    return max(found, key=lambda f: f.n_cells)


def poly(p_mm, t):
    """A mesh in mm units in the file (as most STL files from CAD)."""
    t = np.asarray(t, np.int64)
    return pv.PolyData(np.asarray(p_mm, float),
                       np.hstack([np.full((len(t), 1), 3), t]).ravel())


def counts(d):
    return methods.counts(d)


def hole_cube(name="hole.stl", size=40.0):
    """A cube of `size` mm with one triangle missing (3 open edges)."""
    p, t = mc.cube(size)
    path = os.path.join(TMP, name)
    poly(p, np.delete(t, 2, 0)).save(path)
    return path


def new_window():
    from meshfix_studio import window as mfa
    mfa.start_language()
    win = mfa.MeshFixWindow()
    win.resize(1280, 800)
    win.show()
    pump(500)
    return win


def shot(win, name):
    if not SHOTS:
        return None
    os.makedirs(SHOTS, exist_ok=True)
    path = os.path.join(SHOTS, name)
    win.grab().save(path)
    return path


def part_window():
    print("1. the window")
    win = new_window()
    check("English by default (computer language uk)",
          i18n.language() == "en", i18n.language())
    check("title", win.windowTitle() == "MeshFix Studio", win.windowTitle())
    sizes = sorted(s.width() for s in win.windowIcon().availableSizes())
    check("window icon: the logo, 16 .. 256 px",
          sizes[:1] == [16] and sizes[-1:] == [256], sizes)
    texts = {b.text() for b in win.findChildren(QtWidgets.QPushButton)}
    want = {"Open…", "Repair", "Export…", "Undo", "Reset"}
    check("buttons Open, Repair, Export, Undo, Reset", want <= texts,
          sorted(texts))
    keys = [win.cmb_method.itemData(i) for i in range(win.cmb_method.count())]
    check("method list = meshfix.methods.METHODS", tuple(keys) == methods.KEYS,
          keys)
    check("meshfix is the default", win.method() == "meshfix", win.method())
    row = keys.index("winfix")
    item = win.cmb_method.model().item(row)
    check("Windows item follows winfix.available()",
          item.isEnabled() == winfix.available()
          and (item.isEnabled() or winfix.why_not() in item.toolTip()),
          (item.isEnabled(), item.toolTip()[:80]))
    check("no model: Repair and Export disabled",
          not win.btn_repair.isEnabled() and not win.btn_export.isEnabled())
    extra = [k for k in ("domain", "box", "point", "flow") if k in win.view.chk]
    check("no CFD layers in the view", not extra, extra)
    shown = [k for k in ("holes", "flip", "nm", "degen")
             if win.view.chk[k].isVisibleTo(win)]
    check("problem layer toggles shown", len(shown) == 4, shown)
    check("no «All» button", not win.view.btn_fit_all.isVisibleTo(win))
    acts = win.menu_help.actions()
    check("Help: «Check for Updates…», a separator, «About MeshFix Studio»",
          [a.text() for a in acts]
          == ["Check for Updates…", "", "About MeshFix Studio"]
          and acts[0] is win.act_update and acts[1].isSeparator()
          and win.update_badge.action is win.act_update,
          [a.text() for a in acts])
    print(f"      3D: {win.lbl_3d.text()}", flush=True)
    return win


def part_small(win):
    print("2. a small model with a hole")
    src = hole_cube()
    mime = QtCore.QMimeData()
    mime.setUrls([QtCore.QUrl.fromLocalFile(src)])
    ev = QtGui.QDropEvent(QtCore.QPointF(50, 50), QtCore.Qt.CopyAction, mime,
                          QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
    win.dropEvent(ev)
    check("drop starts the load", win.busy_now)
    check("load ends", wait(win))
    d0 = win.state.diag if win.state else None
    check("model loaded", d0 is not None, _asked)
    if d0 is None:
        return
    check("units guessed: mm", win.units_text() == "mm", win.units_text())
    check("hole before", d0.open_edges == 3 and not d0.closed, counts(d0))
    check("holes layer in the view",
          "holes" in win.view.actors and win.view.chk["holes"].isEnabled())
    check("layer toggle in English with its count",
          win.view.chk["holes"].text() == "Holes 3",
          win.view.chk["holes"].text())
    _asked.clear()
    t0 = time.perf_counter()
    check("repair starts", win.repair("meshfix"))
    check("window stays live (repair in a thread)", win.busy_now
          and not win.btn_repair.isEnabled() and win.busy.isVisibleTo(win))
    check("repair ends", wait(win))
    d1 = win.state.diag
    check("after: 0/0/0/0 and closed", methods.clean(d1) and d1.closed,
          counts(d1))
    check("no dialog", not _asked, _asked)
    check("holes layer gone", "holes" not in win.view.actors)
    info = {k: v.text() for k, v in win.info.items()}
    check("info: before -> after", info["open_edges"] == "3 → 0"
          and info["closed"] == "no → yes", info)
    check("info: method and time", info["method"] == "meshfix"
          and info["time"].endswith(" s"), info)
    check("summary text", len(win.lbl_summary.text()) > 3,
          win.lbl_summary.text())
    if VERBOSE:
        print("     ", info, round(time.perf_counter() - t0, 2), "s")
    shot(win, "small-after.png")

    _asked.clear()
    out = win.export_file(os.path.join(TMP, "hole_fixed.stl"))
    check("export written", out is not None and out.is_file())
    wait(win)
    ec = win.export_check
    check("export check in the window: the same counts",
          ec is not None and counts(ec) == counts(d1)
          and ec.n_triangles == d1.n_triangles and not _asked,
          (ec and counts(ec), _asked))
    back = geo.load_surface(str(out))
    d2 = geo.diagnose(back)
    check("export: same triangles", d2.n_triangles == d1.n_triangles,
          (d2.n_triangles, d1.n_triangles))
    check("export: same counts", counts(d2) == counts(d1), counts(d2))
    span = max(d2.size)
    check("export: units of the input file (mm)", abs(span - 40.0) < 0.05,
          span)
    raw = pv.read(str(out))
    with open(out, "rb") as fh:
        head = fh.read(5)
    check("export: binary STL", head != b"solid"
          and raw.n_cells == d1.n_triangles)

    win.undo()
    check("undo: hole is back", win.state.diag.open_edges == 3,
          counts(win.state.diag))
    check("undo: info without repair", win.info["method"].text() == "—")
    win.repair("meshfix")
    wait(win)
    win.reset()
    check("reset: the loaded mesh", win.state is win.loaded
          and win.state.diag.open_edges == 3)
    win.undo()
    check("undo after reset: the repair", win.state.diag.closed)

    win.set_language("uk")
    pump(200)
    texts = {b.text() for b in win.findChildren(QtWidgets.QPushButton)}
    check("uk: Полагодити, Відкрити…", {"Полагодити", "Відкрити…"} <= texts,
          sorted(texts))
    check("uk: info names", any(lab.text() == "Трикутників" for lab in
                                win.findChildren(QtWidgets.QLabel)))
    check("uk: a view toggle", win.view.chk["body"].text() != "Model",
          win.view.chk["body"].text())
    # The file dialogs are static calls: their texts go through tr().
    seen = []
    real_open = QtWidgets.QFileDialog.getOpenFileNames
    real_save = QtWidgets.QFileDialog.getSaveFileName
    QtWidgets.QFileDialog.getOpenFileNames = staticmethod(
        lambda *a, **k: (seen.extend([str(a[1]), str(a[3])]), ([], ""))[1])
    QtWidgets.QFileDialog.getSaveFileName = staticmethod(
        lambda *a, **k: (seen.extend([str(a[1]), str(a[3])]), ("", ""))[1])
    try:
        win.open_dialog()
        win.export_dialog()
    finally:
        QtWidgets.QFileDialog.getOpenFileNames = real_open
        QtWidgets.QFileDialog.getSaveFileName = real_save
    check("uk: the file dialog texts", len(seen) == 4
          and "Open a mesh" not in seen and "Export" not in seen
          and "STL binary (*.stl)" not in seen[3]
          and "STL двійковий (*.stl)" in seen[3], seen)
    check("the steps of the repair in the tooltip",
          win.lbl_summary.toolTip().count("\n") >= 10, win.lbl_summary.toolTip())
    win.set_language("en")
    pump(200)
    texts = {b.text() for b in win.findChildren(QtWidgets.QPushButton)}
    check("en again", {"Repair", "Open…"} <= texts, sorted(texts))


def part_formats(win):
    print("2b. the formats: each export format, the dialog, two bodies")
    d1 = win.state.diag
    check("the repaired model", methods.clean(d1), counts(d1))
    for key in geo.EXPORT_FORMATS:
        fmt = geo.FORMATS[key]
        _asked.clear()
        out = win.export_file(os.path.join(TMP, f"fmt_{key}{fmt.suffix}"),
                              key)
        wait(win)
        ec = win.export_check
        info = win.export_info
        ok = (out is not None and ec is not None and info.fmt.key == key
              and counts(ec) == counts(d1)
              and ec.n_triangles == d1.n_triangles and not _asked)
        raw = geo.load_surface(str(out)) if out else None
        factor = (geo.guess_scale(raw)[0] if raw is not None and fmt.unit
                  else win.factor)
        span = max(geo.diagnose(geo.apply_scale(raw, factor)).size) * 1000 \
            if raw is not None else 0
        check(f"export {key}: the same counts, 40 mm, stl-safe step "
              f"{'on' if fmt.stl_safe else 'off'}",
              ok and abs(span - 40.0) < 0.05
              and (info.stl_safe is not None) == fmt.stl_safe,
              (key, ec and counts(ec), span, _asked))
    with open(os.path.join(TMP, "fmt_ply_ascii.ply"), "rb") as fh:
        check("export ply_ascii: an ASCII PLY", b"format ascii" in fh.read(80))
    # The dialog: the filter selects the format; the next dialog starts
    # with that filter.
    filters = dict(geo.export_filters(1))
    seen = []
    real_save = QtWidgets.QFileDialog.getSaveFileName
    QtWidgets.QFileDialog.getSaveFileName = staticmethod(
        lambda *a, **k: (seen.append(a), (os.path.join(TMP, "pick"),
                                          filters["3mf"]))[1])
    try:
        win.export_dialog()
        wait(win)
        win.export_dialog()
        wait(win)
    finally:
        QtWidgets.QFileDialog.getSaveFileName = real_save
    check("dialog: a name without an extension gets the one of the filter",
          os.path.isfile(os.path.join(TMP, "pick.3mf"))
          and win.export_info.fmt.key == "3mf")
    check("dialog: all formats, the last format first",
          len(seen) == 2 and seen[1][4] == filters["3mf"]
          and seen[1][2].endswith(".3mf")
          and seen[1][3].count(";;") == len(geo.EXPORT_FORMATS) - 1,
          [s[2:] for s in seen])
    # A 3MF with two bodies (in mm): open, repair each body, export.
    p, t = mc.cube(40.0)
    half = np.delete(np.asarray(t), 2, 0)
    two = geo.join_bodies([
        ("Left", poly(np.asarray(p) / 1000.0, half)),
        ("Right", poly((np.asarray(p) + 60.0) / 1000.0, half))])
    src = os.path.join(TMP, "two.3mf")
    geo.save_mesh(two, src)
    check("open the 3MF", win.open_file(src) and wait(win))
    info = {k: v.text() for k, v in win.info.items()}
    check("3MF: 2 bodies, unit mm from the file, 6 holes",
          info["bodies"] == "2" and win.units_text() == "mm"
          and win.unit_given and "guessed" not in info["units"]
          and win.state.diag.open_edges == 6, (info, win.units_text()))
    win.repair("meshfix")
    wait(win)
    check("3MF: each body repaired, the names kept",
          methods.clean(win.state.diag) and win.state.diag.parts == 2
          and geo.body_names(win.state.mesh) == ["Left", "Right"],
          (counts(win.state.diag), geo.body_names(win.state.mesh)))
    out = win.export_file(os.path.join(TMP, "two_fixed.3mf"))
    wait(win)
    back = geo.load_surface(str(out))
    check("3MF export: two objects with the names",
          geo.body_names(back) == ["Left", "Right"]
          and counts(win.export_check) == counts(win.state.diag))
    log0 = win.log.toPlainText()
    out = win.export_file(os.path.join(TMP, "two_fixed.ply"))
    wait(win)
    note = win.log.toPlainText()[len(log0):]
    check("PLY export: the log says that the bodies are merged",
          "keeps no bodies" in note and "keeps no unit" in note, note)
    texts = [text for _k, text in geo.export_filters(2)]
    check("filters with 2 bodies say kept or merged",
          any("bodies as objects" in s for s in texts)
          and any("bodies merged" in s for s in texts), texts)


CHILD = '''
import os, sys, time
sys.path.insert(0, {tests!r})
import _isolate
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6 import QtCore, QtWidgets
from meshfix import methods
from meshfix_studio import window as mfa
slow = {slow!r}
real = methods.repair_meshes
def repair_meshes(*a, **k):
    time.sleep(slow)
    return real(*a, **k)
methods.repair_meshes = repair_meshes
mfa.fs_repair.repair_meshes = repair_meshes
app = QtWidgets.QApplication([])
mfa.start_language()
win = mfa.MeshFixWindow(); win.show()
win.open_file({path!r})
def go():
    if win.busy_now:
        QtCore.QTimer.singleShot(100, go); return
    win.repair("meshfix")
    print("REPAIR", win.busy_now, flush=True)
    QtCore.QTimer.singleShot(1500, lambda: (print("CLOSE", win.busy_now, flush=True), win.close()))
QtCore.QTimer.singleShot(100, go)
mfa.run(app, win, grace_ms=500)
'''


def part_close():
    print("3. close during a repair")
    from meshfix_studio import window as mfa
    real = methods.repair_meshes

    def slow(*a, **k):
        time.sleep(2.0)
        return real(*a, **k)
    mfa.fs_repair.repair_meshes = slow
    try:
        win = new_window()
        win.open_file(hole_cube("close.stl"))
        wait(win)
        before = win.state
        _asked.clear()
        win.repair("meshfix")
        pump(300)
        check("repair runs", win.busy_now)
        win.close()
        pump(200)
        check("window closed at once", not win.isVisible())
        check("thread not destroyed while it runs",
              win._thread is not None and win._thread.isRunning())
        ok = wait(win, 30000)
        check("thread ends after the close", ok and win._thread is None)
        check("result ignored after the close", win.state is before)
        check("no dialog after the close", not _asked, _asked)
        win.deleteLater()
        pump(200)
    finally:
        mfa.fs_repair.repair_meshes = real

    script = os.path.join(TMP, "child_close.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(CHILD.format(tests=os.path.join(ROOT, "tests"),
                              path=hole_cube("child.stl"), slow=30))
    env = dict(os.environ)
    env.pop("MESHFIX_SETTINGS_DIR", None)       # the child makes its own
    t0 = time.monotonic()
    try:
        res = subprocess.run([sys.executable, "-X", "utf8", script],
                             capture_output=True, text=True, timeout=180,
                             env=env, encoding="utf-8", errors="replace")
        rc, out = res.returncode, res.stdout + res.stderr
    except subprocess.TimeoutExpired as exc:
        rc, out = "timeout", str(exc.stdout) + str(exc.stderr)
    sec = time.monotonic() - t0
    check("child: repair ran when closed", "CLOSE True" in out, out[-400:])
    check("child: exit code 0", rc == 0, (rc, out[-400:]))
    check("child: no QThread fatal", "QThread: Destroyed" not in out
          and "FATAL" not in out, out[-400:])
    check("child: ends soon after the close (< 60 s)", sec < 60, sec)


def part_split(win):
    print("2c. split into parts")
    p, t = mc.cube(20.0)
    path = os.path.join(TMP, "touch.stl")
    poly(*mc.join((p, t), (p + [20.0, 0, 0], t))).save(path)
    check("open two cubes that touch", win.open_file(path) and wait(win))
    check("one body before", geo.body_count(win.state.mesh) == 1)
    check("split starts", win.split_parts())
    check("split ends", wait(win))
    check("split: 2 bodies in the info", win.info["bodies"].text() == "2",
          win.info["bodies"].text())
    check("split: one colour for each body",
          "scalars" in win.view.body_style(win.state.display))
    check("split: undo is possible", win.btn_undo.isEnabled())
    n = len(win.history)
    win.split_parts()
    wait(win)
    check("split again: nothing to split, no new undo step",
          len(win.history) == n and win.info["bodies"].text() == "2")
    out = win.export_file(os.path.join(TMP, "touch.3mf"), "3mf")
    wait(win)
    check("3MF export keeps 2 bodies", out is not None and geo.body_count(
        geo.load_surface(str(out))) == 2)
    win.undo()
    check("undo: one body", win.info["bodies"].text() == "1"
          and "scalars" not in win.view.body_style(win.state.display))
    win.split_parts()
    wait(win)
    check("bodies to export: closed by default",
          not win.btn_bodies.isChecked() and not win.bodies_panel.isVisible())
    win.btn_bodies.setChecked(True)
    pump(100)
    lst = win.lst_bodies
    check("bodies to export: open, 2 bodies, all checked",
          win.bodies_panel.isVisible() and lst.count() == 2
          and win.export_selection() == [0, 1], lst.count())
    style = win.view.body_style(win.state.display)
    from meshfix_studio import window as mfa
    swatch = [lst.item(i).icon().pixmap(14, 14).toImage().pixelColor(7, 7)
              .name() for i in range(2)]
    check("bodies to export: the colours of the 3D view",
          swatch == [QtGui.QColor(c).name() for c in style["cmap"]]
          and swatch == [QtGui.QColor(mfa.body_color(i, 2)).name()
                         for i in range(2)], (swatch, style["cmap"]))
    lst.item(1).setCheckState(QtCore.Qt.Unchecked)
    pump(100)
    shown = actor_mesh(win.view.actors["body"])
    check("unchecked body: not in the 3D view, the colour of body 1 stays",
          shown.n_cells == 12
          and set(np.asarray(shown.cell_data[geo.BODY])) == {0}
          and win.view.body_style(shown)["cmap"] == style["cmap"],
          shown.n_cells)
    out = win.export_file(os.path.join(TMP, "first_only.stl"), "stl")
    wait(win)
    check("export: only the checked body", out is not None
          and geo.load_surface(str(out)).n_cells == 12
          and win.export_check.n_triangles == 12)
    lst.item(0).setCheckState(QtCore.Qt.Unchecked)
    check("no body checked: no export", not win.btn_export.isEnabled()
          and win.export_mesh() is None)
    check("no body checked: the view is empty", "body" not in win.view.actors)
    lst.item(0).setCheckState(QtCore.Qt.Checked)
    lst.item(1).setCheckState(QtCore.Qt.Checked)
    pump(100)
    check("all checked again: all in the view",
          actor_mesh(win.view.actors["body"]).n_cells == 24)
    # «Export Each Body»: a button and File > Export Each Body, with a
    # format menu; the old check box «A file for each body» is gone.
    keys = list(win.act_each)
    check("export each body: a button with a menu of each format",
          win.btn_each.isEnabled() and win.btn_each.menu() is win.menu_each
          and keys == list(geo.EXPORT_FORMATS)
          and not hasattr(win, "chk_each"), keys)
    check("export each body: in the File menu",
          any(a.menu() is win.menu_each
              for a in win.menuBar().actions()[0].menu().actions()))
    each_dir = os.path.join(TMP, "each")
    os.makedirs(each_dir, exist_ok=True)
    real_dir = QtWidgets.QFileDialog.getExistingDirectory
    asked = []

    def pick_dir(*args, **_kw):
        asked.append(args)
        return each_dir
    QtWidgets.QFileDialog.getExistingDirectory = staticmethod(pick_dir)
    try:
        win.act_each["stl"].trigger()
        wait(win)
    finally:
        QtWidgets.QFileDialog.getExistingDirectory = real_dir
    files = sorted(Path(each_dir).glob("*.stl"))
    check("export each body: the folder dialog, then a file for each body "
          "with its name and _repaired",
          len(asked) == 1 and [f.name for f in files]
          == ["touch_1_repaired.stl", "touch_2_repaired.stl"],
          (asked, [f.name for f in files]))
    check("export each body: the check of each file",
          len(win.export_checks) == 2 and all(
              d.closed and d.n_triangles == 12 for d in win.export_checks),
          [(d.closed, d.n_triangles) for d in win.export_checks])
    check("export each body: the format and the folder are kept",
          win.store.value("export_format") == "stl"
          and Path(win.store.value("export_folder")) == Path(each_dir))
    lst.item(1).setCheckState(QtCore.Qt.Unchecked)
    pump(100)
    files = win.export_each(each_dir, "obj")
    wait(win)
    check("export each body: only the checked bodies, OBJ",
          [f.name for f in files] == ["touch_1_repaired.obj"]
          and files[0].is_file() and len(win.export_checks) == 1,
          [f.name for f in files])
    lst.item(1).setCheckState(QtCore.Qt.Checked)
    pump(100)

    # Several files: a body for each file, one colour for each body.
    a = os.path.join(TMP, "first.stl")
    b = os.path.join(TMP, "second.stl")
    poly(p, t).save(a)
    poly(p + [40.0, 0, 0], t).save(b)
    check("open 2 files", win.open_files([a, b]) and wait(win))
    check("2 files: 2 bodies with the file names",
          geo.body_names(win.state.mesh) == ["first", "second"]
          and win.info["bodies"].text() == "2"
          and "scalars" in win.view.body_style(win.state.display),
          geo.body_names(win.state.mesh))
    check("2 files: no undo step", not win.history)
    c = os.path.join(TMP, "third.stl")
    poly(p + [80.0, 0, 0], t).save(c)
    check("add a file", win.add_files([c]) and wait(win))
    check("add: 3 bodies", geo.body_names(win.state.mesh)
          == ["first", "second", "third"], geo.body_names(win.state.mesh))
    win.undo()
    check("undo of add: 2 bodies", geo.body_count(win.state.mesh) == 2)

    # Delete selected bodies.
    check("3 files again", win.open_files([a, b, c]) and wait(win))
    lst = win.lst_bodies
    check("delete: no selection, the button is off",
          not lst.selectedItems() and not win.btn_delete.isEnabled()
          and not win.act_delete.isEnabled())
    lst.item(0).setSelected(True)
    lst.item(2).setSelected(True)
    pump(100)
    check("delete: 2 rows selected, the button is on",
          win.selected_bodies() == [0, 2] and win.btn_delete.isEnabled()
          and win.act_delete.isEnabled())
    win.act_delete.trigger()              # the menu item / key Delete
    check("delete ends", wait(win))
    check("delete: only «second» stays",
          geo.body_names(win.state.mesh) == ["second"]
          and win.state.mesh.n_cells == 12
          and win.info["bodies"].text() == "1", geo.body_names(win.state.mesh))
    check("delete: undo is possible", win.btn_undo.isEnabled())
    win.undo()
    check("undo of delete: 3 bodies again",
          geo.body_names(win.state.mesh) == ["first", "second", "third"])
    for i in range(lst.count()):
        lst.item(i).setSelected(True)
    pump(100)
    n = len(win.history)
    check("delete: all selected, the button is off",
          not win.btn_delete.isEnabled())
    check("delete: all selected, nothing deleted",
          not win.delete_bodies() and len(win.history) == n
          and geo.body_count(win.state.mesh) == 3)

    # Select bodies in the 3D view: the camera looks down on «second»
    # (cubes 20 mm at x 0, 40, 80 mm), a click in the centre of the view.
    lst.clearSelection()
    win.btn_bodies.setChecked(False)
    pump(100)
    cam = win.view.plotter.camera
    body1 = geo.split_bodies(win.state.mesh)[1][1]
    c = np.asarray(body1.center)
    cam.SetFocalPoint(*c)
    cam.SetPosition(c[0], c[1], c[2] + 5 * body1.length)   # outside, above
    cam.SetViewUp(0.0, 1.0, 0.0)
    win.view.plotter.render()
    pump(200)
    iw = win.view.plotter.interactor
    mid = QtCore.QPoint(iw.width() // 2, iw.height() // 2)
    from PySide6 import QtTest
    QtTest.QTest.mouseClick(iw, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, mid)
    pump(200)
    check("3D click on a body: it is selected in the list",
          win.selected_bodies() == [1], win.selected_bodies())
    check("3D click: the list opens, the body is highlighted",
          win.btn_bodies.isChecked() and "selected" in win.view.actors)
    hb = actor_mesh(win.view.actors["selected"]).bounds
    bb = body1.bounds
    tol = 0.01 * body1.length
    check("highlight: on «second», a little outside it",
          bb[0] - tol < hb[0] <= bb[0] and bb[1] <= hb[1] < bb[1] + tol,
          (hb, bb))
    corner = QtCore.QPoint(3, 3)
    QtTest.QTest.mouseClick(iw, QtCore.Qt.LeftButton,
                            QtCore.Qt.ControlModifier, mid)
    pump(200)
    check("Ctrl+click on a selected body: it is removed from the selection",
          win.selected_bodies() == [] and "selected" not in win.view.actors,
          win.selected_bodies())
    check("pick_at with Ctrl adds",
          win.pick_at(mid.x(), mid.y()) == 1
          and win.selected_bodies() == [1])
    QtTest.QTest.mouseClick(iw, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier,
                            corner)
    pump(200)
    check("3D click beside the model: no selection",
          win.selected_bodies() == [] and "selected" not in win.view.actors)
    QtTest.QTest.mouseClick(iw, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, mid)
    pump(100)
    win.act_delete.trigger()
    check("3D selection + Delete: «second» is gone", wait(win)
          and geo.body_names(win.state.mesh) == ["first", "third"],
          geo.body_names(win.state.mesh))
    win.undo()

    # Section view: three cubes along X, the plane in the middle (x = 50).
    lst.clearSelection()
    check("section: off at the start",
          not win.section_bar.isVisible() and win.section() is None)
    gpu_cut = win._gpu_section()
    pl = win.view.plotter
    bodies = [b for _n, b in geo.split_bodies(win.state.mesh)]
    base = (pl.screenshot(None, return_img=True)
            if gpu_cut and hasattr(pl, "view_proj") else None)
    win.act_section.trigger()               # View > Section View (Ctrl+K)
    win.cmb_section.setCurrentIndex(0)
    win.sld_section.setValue(500)
    pump(300)
    sec = win.section()
    lo, hi = win._section_range(0)
    check("section: on, X, in the middle of the model",
          win.section_bar.isVisible() and sec is not None and sec[0] == 0
          and abs(sec[1] - (lo + hi) / 2) < 1e-9, sec)
    shown = actor_mesh(win.view.actors["body"])
    cx = np.asarray(shown.cell_centers().points)[:, 0]
    if gpu_cut:
        # foamview on a GPU: the whole mesh stays uploaded, the plane cuts
        # each pixel (a move of the slider uploads nothing).
        check("section (GPU): the plane cuts the model layers",
              pl._clip == win._section_plane(sec)
              and {"body", "edges", "holes"} <= pl._clip_keys
              and shown.n_cells == 36, (pl._clip, shown.n_cells))
        if base is not None:
            img = pl.screenshot(None, return_img=True)
            m = np.asarray(pl.view_proj())
            h, w = img.shape[:2]

            def px(b):
                c = np.r_[np.asarray(b.center), 1.0] @ m.T
                return (int((0.5 - c[1] / c[3] * 0.5) * h),
                        int((c[0] / c[3] * 0.5 + 0.5) * w))

            def changed(b):
                y, x = px(b)
                return np.abs(img[y, x, :3].astype(int)
                              - base[y, x, :3].astype(int)).max() > 30
            check("section (GPU): the body before the plane is drawn, the "
                  "body after it is not",
                  not changed(bodies[0]) and changed(bodies[-1]),
                  (px(bodies[0]), px(bodies[-1])))
    else:
        check("section: only the cells before the plane are shown",
              12 < shown.n_cells < 36 and cx.max() <= sec[1] + 1e-9,
              (shown.n_cells, cx.max()))
    cut = win.view.actors.get("section")
    check("section: the cut line lies on the plane",
          cut is not None and np.allclose(
              np.asarray(actor_mesh(cut).points)[:, 0], sec[1]),
          None if cut is None else actor_mesh(cut).bounds)
    check("section: the label says where the plane is",
          win.lbl_section.text().startswith("X = "), win.lbl_section.text())
    win.chk_section_flip.setChecked(True)
    pump(300)
    if gpu_cut:
        check("section (GPU), other side: the plane turns",
              pl._clip == win._section_plane(win.section())
              and pl._clip[0] == -1.0, pl._clip)
    else:
        cx = np.asarray(actor_mesh(win.view.actors["body"]).cell_centers()
                        .points)[:, 0]
        check("section, other side: only the cells after the plane",
              cx.min() >= sec[1] - 1e-9, cx.min())
    body2 = geo.split_bodies(win.state.mesh)[0][1]       # «first», hidden now
    c = np.asarray(body2.center)
    cam.SetFocalPoint(*c)
    cam.SetPosition(c[0], c[1], c[2] + 5 * body2.length)
    cam.SetViewUp(0.0, 1.0, 0.0)
    win.view.plotter.render()
    pump(200)
    check("section: a click on a hidden body selects nothing",
          win.body_at(mid.x(), mid.y()) == -1)
    win.set_section(False)
    pump(300)
    check("section off: the whole model, no cut line",
          actor_mesh(win.view.actors["body"]).n_cells == 36
          and "section" not in win.view.actors
          and not win.act_section.isChecked()
          and (not gpu_cut or pl._clip is None))
    check("section off: the hidden body can be picked again",
          win.body_at(mid.x(), mid.y()) == 0)


def part_step(win):
    print("2c. STEP")
    from meshfix import cad
    from meshfix import formats as fm
    if not cad.available():
        print("  skip: OCP (cadquery-ocp-novtk) is not installed")
        check("STEP: the detail menu is off without OCP",
              not win.act_detail["normal"].parent().isEnabled())
        return
    from make_step import make_step
    path = make_step(os.path.join(TMP, "two.step"))
    values = []
    win.busy.valueChanged.connect(values.append)
    check("open the STEP file", win.open_file(path) and wait(win))
    mesh = win.state.mesh
    check("STEP: a percent bar (up to 100 %)", values and max(values) == 1000,
          values[-3:])
    check("STEP: the busy bar again after the read",
          win.busy.maximum() == 0)
    check("STEP: two bodies with the names", fm.body_names(mesh)
          == ["block", "pin"], fm.body_names(mesh))
    check("STEP: the units are mm", win.factor == 0.001, win.factor)
    check("STEP: the detail in the log",
          "STEP: detail «Normal»" in win.log.toPlainText())
    normal = win.state.diag.n_triangles
    win.set_detail("coarse")
    check("STEP Detail > Coarse: read again", wait(win))
    check("Coarse: fewer triangles", win.state.diag.n_triangles < normal,
          (win.state.diag.n_triangles, normal))
    check("Coarse: the setting", win.store.value("step_detail") == "coarse")
    check("Coarse: the menu", win.act_detail["coarse"].isChecked())
    win.set_detail("normal")
    wait(win)
    out = os.path.join(TMP, "two_from_step.stl")
    written = win.export_file(out, "stl")
    wait(win)
    check("STEP -> STL: the file", written is not None and os.path.isfile(out),
          written)
    back = geo.load_surface(out)
    check("STEP -> STL: closed, the triangles",
          geo.diagnose(back).open_edges == 0
          and back.n_cells == win.state.diag.n_triangles,
          (back.n_cells, win.state.diag.n_triangles))
    win.busy.valueChanged.disconnect(values.append)


def model_mm(mesh):
    """The points of the view in the mm of the test scene (the view can
    show other units): the scene is 60 mm long in x and starts at 0."""
    p = np.asarray(mesh.points, float)
    lo, hi = p.min(axis=0), p.max(axis=0)
    return (p - lo) * (60.0 / (hi[0] - lo[0]))


def from_mm(mesh, pts):
    """Points in the mm of the test scene (model_mm) -> the view units."""
    p = np.asarray(mesh.points, float)
    lo, hi = p.min(axis=0), p.max(axis=0)
    return lo + np.asarray(pts, float) * ((hi[0] - lo[0]) / 60.0)


def mm_grid(x, y, z):
    """Points on a grid: x, y, z are (low, high) or one value (mm)."""
    axes = [np.linspace(*a, 5) if isinstance(a, tuple) else np.array([a])
            for a in (x, y, z)]
    return np.array(np.meshgrid(*axes, indexing="ij")).reshape(3, -1).T


def shade_ratio(v, img, base, mesh, pts_mm) -> float:
    """The mean brightness of the pixels of the points in `img` divided by
    the same in `base` (the same camera, without the shade)."""
    m = v.plotter.view_proj()
    h, w = img.shape[:2]
    c = np.c_[from_mm(mesh, pts_mm), np.ones(len(pts_mm))] @ np.asarray(m).T
    x = np.clip(((c[:, 0] / c[:, 3]) * 0.5 + 0.5) * w, 0, w - 1).astype(int)
    y = np.clip((0.5 - (c[:, 1] / c[:, 3]) * 0.5) * h, 0, h - 1).astype(int)
    a = img[y, x].astype(float).mean(axis=1)
    b = base[y, x].astype(float).mean(axis=1)
    return float(np.mean(a / np.maximum(b, 1.0)))


def part_look(win):
    print("2d. View > Visual Style, Ambient Occlusion, Cavity")
    from foamview import look
    plate = pv.Box(bounds=(0, 60, 0, 40, 0, 8)).triangulate().subdivide(1)
    block = pv.Box(bounds=(36, 56, 8, 32, 8, 30)).triangulate().subdivide(1)
    paths = [os.path.join(TMP, "plate.stl"), os.path.join(TMP, "block.stl")]
    plate.save(paths[0])
    block.save(paths[1])
    check("open two touching bodies", win.open_files(paths) and wait(win))
    v = win.view
    check("Visual Style: six styles, Ctrl+4 ... Ctrl+9",
          [a.shortcut().toString() for a in win.act_style.values()]
          == [f"Ctrl+{i}" for i in range(4, 10)])
    # The layers of each style ("body" is the surface, "edges" the lines you
    # see, "hidden" the lines behind the surfaces).
    want = {
        "shaded": ({"body"}, set()),
        "shaded_hidden": ({"body", "hidden"}, {"edges"}),
        "shaded_visible": ({"body"}, {"edges"}),
        "wireframe": ({"edges"}, set()),
        "wireframe_hidden": ({"body", "hidden"}, {"edges"}),
        "wireframe_visible": ({"body"}, {"edges"}),
    }
    for key, (must, gpu_only) in want.items():
        win.act_style[key].trigger()
        pump(100)
        have = set(k for k in v.actors if k in ("body", "edges", "hidden"))
        need = must | (gpu_only if v.backend == "foamview" else set())
        check(f"{key}: the layers {sorted(need)}", have == need, sorted(have))
        check(f"{key}: the setting", win.store.value("visual_style") == key)
    if v.backend == "foamview":
        edges = actor_mesh(v.actors["edges"])
        n_tri = sum(m.n_cells for m in (plate, block))
        # Each closed body: edges = 3/2 of its triangles.
        check("edges: each edge of the triangles one time",
              edges.n_cells == n_tri * 3 // 2, (edges.n_cells, n_tri))
        check("wireframe: the lines have the colours of the bodies",
              v.actors["edges"].style.get("scalars") is not None)
        win.act_style["wireframe_hidden"].trigger()
        pump(100)
        check("hidden edges: x-ray", v.actors["hidden"].style.get("xray"))
        check("wireframe: the surface hides the lines, no colour",
              v.actors["body"].style.get("depth_only"))
    win.act_style["shaded"].trigger()
    pump(100)
    # foamview draws the shade for each pixel (set_effects): no shade per
    # vertex. VTK (FS_3D=vtk) gets the shade per vertex.
    pixel = v.backend == "foamview" and hasattr(v.plotter, "set_effects")
    if pixel:
        # From the side of the foot of the block (-x) and from above.
        body = actor_mesh(v.actors["body"])
        b = np.asarray(body.bounds).reshape(3, 2)
        c = b.mean(axis=1)
        d = np.array([-1.0, -0.5, 1.2])
        d *= 1.6 * float(np.linalg.norm(b[:, 1] - b[:, 0])) / np.linalg.norm(d)
        v.plotter.camera_position = [tuple(c + d), tuple(c), (0.0, 0.0, 1.0)]
        pump(100)
        plain = v.plotter.screenshot(None, return_img=True)
    win.act_ao.setChecked(True)
    check("AO: the bar shows while the thread computes",
          win.shade_bar.isVisible() or v._shade_job is None)
    end = QtCore.QDeadlineTimer(60000)
    while v._shade_job is not None and not end.hasExpired():
        pump(50)
    check("AO: the thread ends, the bar goes", v._shade_job is None
          and not win.shade_bar.isVisible())
    body = actor_mesh(v.actors["body"])
    k = (np.asarray(body.point_data[look.SHADE])
         if look.SHADE in body.point_data else None)
    foot_mm = mm_grid((33.5, 35.5), (12.0, 28.0), 8.0)
    far_mm = mm_grid((2.0, 6.0), (12.0, 28.0), 8.0)
    if pixel and not (v._fx and v.plotter.effects_ok) and sys.platform != "win32":
        # The adapter of a macOS or Linux runner can be without it: then
        # the view shows the shade per vertex (the checks below). Windows
        # (a GPU, WARP or the CPU renderer) must draw it.
        print("  note: no shade per pixel on this adapter:",
              getattr(v.plotter.gpu, "effects_error", None))
        pixel = False
    if pixel:
        check("AO: foamview draws it for each pixel, no shade per vertex",
              v._fx and v.actors["body"].style.get("effects") and k is None
              and v.plotter.effects_ok, (v._fx, k is None))
        pump(100)
        img = v.plotter.screenshot(None, return_img=True)
        foot = shade_ratio(v, img, plain, body, foot_mm)
        far = shade_ratio(v, img, plain, body, far_mm)
        check("AO: darker at the foot of the block than far from it",
              foot < far - 0.1 and far > 0.97, (round(foot, 3), round(far, 3)))
    elif v.backend == "foamview":
        check("AO: the model has a shade", k is not None)
    if k is not None:
        p = model_mm(body)
        # On the plate near the foot of the block: dark. Far from it: open.
        foot = (np.isclose(p[:, 2], 8) & (p[:, 0] > 33) & (p[:, 0] < 36)
                & (p[:, 1] > 12) & (p[:, 1] < 28))
        far = np.isclose(p[:, 2], 8) & (p[:, 0] < 6)
        check("AO: darker at the foot of the block than far from it",
              foot.any() and far.any() and k[foot].mean() < k[far].mean() - 0.1,
              (k[foot].mean() if foot.any() else None,
               k[far].mean() if far.any() else None))
    win.act_cavity.setChecked(True)
    win.act_ao.setChecked(False)
    end = QtCore.QDeadlineTimer(60000)
    while v._shade_job is not None and not end.hasExpired():
        pump(50)
    body = actor_mesh(v.actors["body"])
    edge_mm = mm_grid(36.0, (12.0, 28.0), 30.0)
    flat_mm = mm_grid((42.0, 50.0), (14.0, 26.0), 30.0)
    if pixel:
        pump(100)
        img = v.plotter.screenshot(None, return_img=True)
        edge = shade_ratio(v, img, plain, body, edge_mm)
        flat = shade_ratio(v, img, plain, body, flat_mm)
        check("Cavity: a convex edge lighter than a flat face",
              edge > flat + 0.03, (round(edge, 3), round(flat, 3)))
        check("Cavity: a flat face keeps its colour", abs(flat - 1.0) < 0.02,
              round(flat, 3))
        foot = shade_ratio(v, img, plain, body, mm_grid(35.8, (12.0, 28.0), 8.0))
        check("Cavity: a concave edge darker", foot < 0.97, round(foot, 3))
    elif look.SHADE in body.point_data:
        k = np.asarray(body.point_data[look.SHADE])
        p = model_mm(body)
        top_edge = np.isclose(p[:, 2], 30) & np.isclose(p[:, 0], 56)
        flat = (np.isclose(p[:, 2], 30) & (p[:, 0] > 40) & (p[:, 0] < 52)
                & (p[:, 1] > 12) & (p[:, 1] < 28))
        check("Cavity: a convex edge lighter than a flat face",
              top_edge.any() and flat.any()
              and k[top_edge].mean() > k[flat].mean() + 0.05,
              (k[top_edge].mean() if top_edge.any() else None,
               k[flat].mean() if flat.any() else None))
        check("Cavity: a flat face keeps its colour",
              flat.any() and abs(float(k[flat].mean()) - 1.0) < 0.02)
    check("AO and Cavity: the settings",
          win.store.value("cavity") in (True, "true")
          and win.store.value("ambient_occlusion") in (False, "false"))
    win.act_cavity.setChecked(False)
    pump(100)
    check("no shade: the plain model again",
          look.SHADE not in actor_mesh(v.actors["body"]).point_data
          and not getattr(v.actors["body"], "style", {}).get("effects"))
    if pixel:
        img = v.plotter.screenshot(None, return_img=True)
        check("no shade: the same pixels as before",
              np.abs(img.astype(int) - plain.astype(int)).max() <= 2)


def part_render(win):
    """View > Render Settings…: anti-aliasing, smooth shading, edge width,
    kept in the settings."""
    print("2f. View > Render Settings")
    from foamview import viewport as fvp
    v = win.view
    lm = win.look_menu
    path = os.path.join(TMP, "cyl.stl")
    pv.Cylinder(radius=10, height=20, resolution=24).triangulate().save(path)
    win.open_file(path)
    wait(win)
    pump(200)
    check("render: the command is in the View menu",
          lm.act_render.text() != "" and lm.act_render in win.menuBar()
          .actions()[2].menu().actions())
    dlg = fvp.RenderDialog(v, win)
    check("render: the dialog shows the values of now",
          dlg.values() == {"samples": int(getattr(v.plotter, "samples", 4)),
                           "smooth": v.smooth, "edge_width": v.edge_width},
          dlg.values())
    dlg.deleteLater()
    win.set_style("shaded")
    lm.apply_render(samples=4, smooth=False, edge_width=1.0)  # flat first:
    pump(300)                                   # smooth is the default
    flat = (v.plotter.screenshot(None, return_img=True)
            if hasattr(v.plotter, "view_proj") else None)
    lm.apply_render(samples=8, smooth=True, edge_width=2.0)
    pump(300)
    body = v.actors["body"]
    smooth_on = (body.style.get("smooth") if hasattr(body, "style")
                 else body.prop.interpolation.name.lower() != "flat")
    check("render: smooth shading on the body", v.smooth and bool(smooth_on))
    if flat is not None and v.can_samples:          # foamview on a GPU
        img = v.plotter.screenshot(None, return_img=True)
        check("render: the smooth picture is not the flat one",
              np.abs(img.astype(int) - flat.astype(int)).max() > 20)
    if v.can_samples:
        check("render: a new renderer with more samples",
              v.plotter.samples == 8 and v.plotter.gpu.samples >= 4,
              (v.plotter.samples, v.plotter.gpu.samples))
    win.set_style("shaded_visible")
    pump(200)
    edges = v.actors.get("edges")
    width = (edges.style.get("line_width") if edges is not None
             else v.actors["body"].prop.line_width)     # VTK: of the body
    check("render: the edge lines have the new width", float(width) == 2.0,
          width)
    check("render: kept in the settings",
          int(win.store.value("render_samples")) == 8
          and str(win.store.value("render_smooth")).lower() == "true"
          and float(win.store.value("render_edge_width")) == 2.0)
    lm.apply_render(samples=1, smooth=False, edge_width=1.0)
    pump(300)
    if v.can_samples:
        check("render: anti-aliasing off", v.plotter.gpu.samples == 1,
              v.plotter.gpu.samples)
    lm.apply_render(samples=4, smooth=False, edge_width=1.0)
    win.set_style("shaded")
    pump(200)


def part_shortcuts(win):
    """Edit > Keyboard Shortcuts…: a new key, a key of another command
    (it moves), the settings, a new window, Reset All."""
    print("2e. Edit > Keyboard Shortcuts")
    from meshfix_studio import shortcuts as sc
    seq = QtGui.QKeySequence
    mb = win.menuBar()
    ids = {cid: act for cid, _p, act in sc.commands(mb)}
    check("shortcuts: the commands have ids in English",
          "&Edit/Repair" in ids and "&View/Section View" in ids
          and "Help/Check for Updates" in ids, sorted(ids)[:8])
    dlg = sc.ShortcutDialog(mb, win)
    rows = [cid for cid, _p, _a in dlg._cmds]
    dlg.table.selectRow(rows.index("&Edit/Repair"))
    dlg.edit.setKeySequence(seq("Ctrl+Shift+R"))
    check("shortcuts: a new key for Repair",
          dlg.keys["&Edit/Repair"] == "Ctrl+Shift+R", dlg.keys["&Edit/Repair"])
    dlg.table.selectRow(rows.index("&View/Section View"))
    dlg.edit.setKeySequence(seq("Ctrl+E"))
    check("shortcuts: a used key moves, the other command has none",
          dlg.keys["&View/Section View"] == "Ctrl+E"
          and dlg.keys["&File/Export…"] == "" and seq("Ctrl+E").toString(seq.NativeText) in dlg.note.text(),
          (dlg.keys["&File/Export…"], dlg.note.text()))
    sc.save(mb, win.store, dlg.keys)
    dlg.deleteLater()
    check("shortcuts: set on the actions",
          win.act_repair.shortcut() == seq("Ctrl+Shift+R")
          and win.act_section.shortcut() == seq("Ctrl+E")
          and win.act_export.shortcut().isEmpty())
    win2 = new_window()
    check("shortcuts: a new window uses the saved keys",
          win2.act_repair.shortcut() == seq("Ctrl+Shift+R")
          and win2.act_export.shortcut().isEmpty()
          and win2.act_open.shortcut() == seq(seq.Open),
          (win2.act_repair.shortcut().toString(), win2.act_export.shortcut().toString(), win2.act_open.shortcut().toString()))
    win2.close()
    pump(100)
    dlg = sc.ShortcutDialog(mb, win)
    dlg._reset_all()
    sc.save(mb, win.store, dlg.keys)
    dlg.deleteLater()
    win.store.beginGroup(sc.GROUP)
    left = win.store.allKeys()
    win.store.endGroup()
    check("shortcuts: Reset All gives the default keys, no settings left",
          win.act_repair.shortcut() == seq("Ctrl+R")
          and win.act_export.shortcut() == seq("Ctrl+E") and not left, left)


def part_zip(win):
    """A ZIP archive: all its mesh files open as bodies, also in different
    formats; other files are skipped; a broken mesh file in the archive
    does not stop the others."""
    import zipfile
    from meshfix_studio import window as mfa
    print("2g. ZIP archives")
    src = os.path.join(TMP, "zip_src")
    os.makedirs(src, exist_ok=True)
    pv.Cube(x_length=20, y_length=20, z_length=20).triangulate().save(
        os.path.join(src, "block.stl"))
    geo.write_mesh(pv.Sphere(radius=8).triangulate(),
                   os.path.join(src, "ball.obj"), "obj")
    zpath = os.path.join(TMP, "parts.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(src, "block.stl"), "block.stl")
        z.write(os.path.join(src, "ball.obj"), "sub/ball.obj")
        z.writestr("broken.ply", b"ply\nformat nonsense\n")
        z.writestr("notes.txt", "text")
        z.writestr("__MACOSX/._block.stl", b"junk")
    check("zip: the window takes a dropped .zip", ".zip" in mfa.SUFFIXES)
    _asked.clear()
    log0 = win.log.toPlainText()
    check("zip: open starts", win.open_file(zpath))
    wait(win)
    note = win.log.toPlainText()[len(log0):]
    names = geo.body_names(win.state.mesh) if win.state else []
    check("zip: two bodies from STL and OBJ, no dialog",
          sorted(names) == ["ball", "block"] and not _asked,
          (names, _asked))
    check("zip: the title has the archive name",
          "parts.zip" in win.windowTitle(), win.windowTitle())
    check("zip: the note tells the skipped and the broken file",
          "notes.txt" in note and "broken" in note and "2" in note, note)
    # An archive without a mesh file: an error, the model stays.
    empty = os.path.join(TMP, "empty.zip")
    with zipfile.ZipFile(empty, "w") as z:
        z.writestr("readme.txt", "no mesh")
    _asked.clear()
    win.open_file(empty)
    wait(win)
    check("zip: no mesh file gives an error, the model stays",
          _asked and _asked[0][0] == "critical"
          and "empty.zip" in _asked[0][1]
          and sorted(geo.body_names(win.state.mesh)) == ["ball", "block"],
          _asked)
    _asked.clear()


def main():
    t0 = time.time()
    try:
        win = part_window()
        part_small(win)
        part_formats(win)
        part_split(win)
        part_step(win)
        part_look(win)
        part_render(win)
        part_shortcuts(win)
        part_zip(win)
        win.close()
        pump(200)
        part_close()
    except Exception:                                     # noqa: BLE001
        traceback.print_exc()
        problems.append("exception")
    print(f"\n{len(problems)} problems, {time.time() - t0:.0f} s"
          + ("" if not problems else ": " + ", ".join(problems)))
    shutil.rmtree(TMP, ignore_errors=True)
    return 1 if problems else 0


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    os._exit(rc)

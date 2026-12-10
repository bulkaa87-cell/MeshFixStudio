"""The «3D» view widget of MeshFix Studio and OpenFOAM Studio.

SHARED CODE: Viewport was the class foam_studio.Viewport of OpenFOAM
Studio, without its CFD layers (the domain, the refinement boxes, the point
in the flow, the flow arrow, the rotor axis, the results). OpenFOAM Studio
keeps those in a subclass. FlowLayout was fs_panels.FlowLayout.

The view draws with foamview.level.select_level(): foamview on a GPU, on a
software adapter, VTK (pyvistaqt), or the foamview CPU renderer.

THE LOOK (foamview.look): View > Visual Style, Ambient Occlusion and Cavity.
Viewport.set_look() changes it, LookMenu puts the commands into a menu of
the window and keeps them in the settings, shade_bar() is the bar of the
status bar while the shade per vertex is computed. Both programs use these:
a change here reaches both.

The inline comments are in Ukrainian: they come from the source modules.
"""

from __future__ import annotations

import os
import sys
import threading

os.environ.setdefault("QT_API", "pyside6")

import numpy as np
import pyvista as pv
from PySide6 import QtCore, QtGui, QtWidgets

from meshfix import check as geo
from meshfix import i18n as _i18n
from meshfix.i18n import tr

from . import look

COL_BODY = "#b9c4cf"
COL_HOLE = "#ff2d2d"
COL_FLIP = "#e252d8"      # грані вивернутих частин
COL_NM = "#ffd23f"        # non-manifold ребра
COL_DEGEN = "#5ef08a"     # вироджені трикутники
COL_SPOT = "#00e5ff"      # куди підлетіла камера
COL_SELECTED = "#ff9500"  # the selected model (bodies, a refinement box)
COL_EDGE = "#1b1f24"      # the edges on the surfaces (View > Visual Style)
COL_WIRE = "#d8dee6"      # the edges of a wireframe of one body
COL_HIDDEN = "#aab4bf"    # the edges behind the surfaces
HIDDEN_OPACITY = 0.3


def count_text(n) -> str:
    """A whole number with groups of three digits: «1,234» in English,
    «1 234» in Ukrainian."""
    text = f"{int(n):,}"
    return text.replace(",", " ") if _i18n.language() == "uk" else text

PROBLEM_LAYERS = {
    "holes": ("Holes", COL_HOLE,
              "Open edges. A hole larger than a cell becomes a channel "
              "into the body. “Repair” closes it (meshfix method)."),
    "flip": ("Flipped", COL_FLIP,
             "Faces of parts whose normals point inward. They break the "
             "“inside/outside” checks in snappy. “Repair” flips them "
             "back."),
    "nm": ("Non-manifold", COL_NM,
           "Edges shared by more than two triangles — traces of parts "
           "that cut into each other. Castellation tolerates this; "
           "feature edges are fixed by includedAngle 170 or a Boolean "
           "union in CAD."),
    "degen": ("Degenerate", COL_DEGEN,
              "Triangles with zero area. “Repair” removes them."),
}

_LAYER_STYLE = {
    "holes": dict(color=COL_HOLE, line_width=6, render_lines_as_tubes=True),
    "nm": dict(color=COL_NM, line_width=3),
    "flip": dict(color=COL_FLIP, opacity=0.9, show_edges=False),
    "degen": dict(color=COL_DEGEN, point_size=13,
                  render_points_as_spheres=True),
}


class FlowLayout(QtWidgets.QLayout):
    """Рядок віджетів, що ПЕРЕНОСИТЬСЯ, як текст, коли ширини бракує.

    Звичайний QHBoxLayout вимагає місця під усі віджети разом, і саме так
    нижній рядок вʼюпорту (десять позначок і шість кнопок) не давав вікну
    стати вужчим за ~1750 px: на екрані з масштабом 125 % вікно вилазило за
    край, а повзунок між панелями впирався й не рухався. Тут мінімум — це
    найширший ОДИН віджет, а решта лягає на наступні рядки.
    """

    def __init__(self, parent=None, spacing: int = 6):
        super().__init__(parent)
        self._items: list = []
        self._gap = spacing

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return QtCore.Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._place(QtCore.QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._place(rect, apply=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QtCore.QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())

    def _place(self, rect, apply: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line = area.x(), area.y(), 0
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            hint = item.sizeHint()
            if x > area.x() and x + hint.width() > area.right() + 1:
                x, y, line = area.x(), y + line + self._gap, 0
            if apply:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), hint))
            x += hint.width() + self._gap
            line = max(line, hint.height())
        return y + line - rect.y() + m.bottom()


class Viewport(QtWidgets.QWidget):
    """The «3D» view: the model, its problem layers, the ruler and the view
    buttons. A program adds its own layers in a subclass: EXTRA_CHECKS
    gives more check boxes (OpenFOAM Studio: the domain, the refinement
    boxes, the point in the flow, the flow direction), its controls go into
    self.bar, and its methods add the actors (self.plotter.add_mesh,
    self.actors[key]). body_colors() gives the colour of the model.

    The look of the model (set_look): the visual style, ambient occlusion
    and cavity (foamview.look).
    """

    # (key, label, checked) of the check boxes under the view.
    BASE_CHECKS = (("body", "Model", True),
                   ("holes", "Holes", True),
                   ("flip", "Flipped", True),
                   ("nm", "Non-manifold", False),
                   ("degen", "Degenerate", True))
    EXTRA_CHECKS: tuple = ()
    END_CHECKS = (("ruler", "Ruler", False),)
    # The «All» button (fit the whole scene, not only the model).
    FIT_ALL = True

    # «До моделі» тут лише ПРОСЯТЬ. Камеру ставить вікно: вʼюпортів два
    # (3D і результати), а команда одна — на обидва.
    to_model_requested = QtCore.Signal()
    # Хто малює «3D» (текст для рядка стану, причина вибору) — і коли
    # віджет сам перейшов на запасний рівень під час роботи.
    level_changed = QtCore.Signal(str, str)
    # The shade per vertex (Ambient Occlusion, Cavity on VTK, or on a
    # renderer that cannot draw the shade for each pixel) is computed in a
    # thread: shade_busy(True) at the start, (False) at the end (shade_bar).
    shade_busy = QtCore.Signal(bool)
    _shade_done = QtCore.Signal(object)

    # The layers that show and hide with the check box of another layer.
    LINKED = {"body": ("selected", "edges", "hidden")}

    # View > Visual Style, Ambient Occlusion, Cavity (foamview.look).
    style = look.DEFAULT_STYLE
    ao = False
    cavity = False
    _top = None                         # VTK: the renderer of the x-ray lines
    _shown = None                       # the last mesh of show_body
    _fx = False                         # foamview draws the shade (per pixel)
    # View > Render Settings (RenderDialog): smooth shading of the curved
    # surfaces, the width of the edge lines in px.
    smooth = True
    edge_width = 1.0

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.plotter = self._make_plotter()
        # Stretch 1: ALL the free height goes to the view. Without it, the
        # free height went to the view AND to the controls row: the
        # foamview widget has the "Preferred" policy (the VTK widget has
        # "Expanding"), so the layout shared the space. The FlowLayout
        # puts the controls at the top of its row, and the remainder below
        # the controls was an empty grey area (T13, 2026-11-10).
        lay.addWidget(self.plotter.interactor, 1)
        self.plotter.set_background("#22262b", top="#3a4149")
        self.plotter.add_axes(line_width=2)
        self.actors: dict[str, object] = {}
        self._body_bounds: tuple | None = None
        self._label: dict[str, str] = {}
        self._shade_cache = look.ShadeCache()
        self._shade_job = None          # the request that the thread computes
        self._shade_done.connect(self._shade_ready)
        # foamview: the shade for each pixel (_screen_shade). A new renderer
        # that cannot draw it (on_effects) gets the shade per vertex.
        if hasattr(self.plotter, "set_effects"):
            self.plotter.on_effects = lambda _ok: QtCore.QTimer.singleShot(
                0, self._redraw_body)

        # Рядок, що ПЕРЕНОСИТЬСЯ: у звичайному рядку ці шістнадцять віджетів
        # не давали вікну стати вужчим за ~1750 px (див. panels.FlowLayout).
        bar_box = QtWidgets.QWidget()
        policy = QtWidgets.QSizePolicy(QtWidgets.QSizePolicy.Preferred,
                                       QtWidgets.QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        bar_box.setSizePolicy(policy)
        bar = FlowLayout(bar_box, spacing=6)
        bar.setContentsMargins(6, 2, 6, 4)
        # A subclass adds its own controls at the end of the row.
        self.bar = bar
        self.chk = {}
        for key, label, default in (self.BASE_CHECKS + self.EXTRA_CHECKS
                                    + self.END_CHECKS):
            c = QtWidgets.QCheckBox(label)
            c.setChecked(default)
            if key == "ruler":
                # Лінійку не ховаємо, а БУДУЄМО на вимогу: її побудова
                # чіпає камеру (див. show_ruler), тож тримати її готовою
                # про всяк випадок дорого.
                c.toggled.connect(lambda v: self.show_ruler()
                                  if v else self._drop("ruler"))
            else:
                c.toggled.connect(lambda v, k=key: self.set_visible(k, v))
            bar.addWidget(c)
            self.chk[key] = c
            self._label[key] = label
        for key in PROBLEM_LAYERS:
            self.set_problem(key, 0, "")
        for label, view in (("Iso", "iso"), ("X", "yz"), ("Y", "xz"), ("Z", "xy")):
            b = QtWidgets.QPushButton(label)
            b.setFixedWidth(38)
            b.clicked.connect(lambda _=False, v=view: self.set_view(v))
            bar.addWidget(b)
        self.btn_spot = QtWidgets.QPushButton("Next Problem ▸")
        self.btn_spot.setToolTip(
            "Fly to the next hole, flipped part or degenerate triangle — "
            "largest first")
        self.btn_spot.setEnabled(False)
        bar.addWidget(self.btn_spot)
        # Колись тут було «Модель» — так само, як галочка зліва, що ховає
        # тіло. Дві різні речі під одним словом в одній смузі.
        self.btn_fit = QtWidgets.QPushButton("Fit to model")
        self.btn_fit.setToolTip(
            "Camera fits the model in ALL viewports: both here and in "
            "the results. The side you look from stays the same. Ctrl+0")
        self.btn_fit.clicked.connect(lambda: self.to_model_requested.emit())
        bar.addWidget(self.btn_fit)
        self.btn_fit_all = QtWidgets.QPushButton("All")
        self.btn_fit_all.setToolTip("Fit the whole domain in the view")
        self.btn_fit_all.clicked.connect(self.fit_all)
        bar.addWidget(self.btn_fit_all)
        self.btn_fit_all.setVisible(self.FIT_ALL)
        lay.addWidget(bar_box)

    def _make_plotter(self):
        """Хто малює вкладку «3D» — ланцюжок fs_view3d.select_level():
        foamview на GPU → foamview на програмному адаптері → VTK → foamview
        на CPU. Вкладка ЗАВЖДИ показує картинку; повільніше — можна.

        Решта класу однакова для всіх: fs_view3d.Plotter розуміє ті самі
        виклики pyvista, що й QtInteractor. FS_3D=gpu|soft|vtk|cpu — примусово.
        """
        self.backend = "vtk"
        self.backend_note = ""
        self.level = None
        try:
            from . import level as fs_view3d
            lv = fs_view3d.select_level()
            if lv.level in ("gpu", "soft"):
                # Кеш каже «цей адаптер малює» — перевірка в ЦЬОМУ процесі
                # (драйвер могли оновити без зміни версії). Не так — кеш
                # геть, VTK зараз, повний перебір — на наступному старті.
                ok, note = fs_view3d.probe(lv)
                if not ok:
                    fs_view3d.forget_level()
                    lv = fs_view3d.Level("vtk", note=f"{lv.text()}: {note}")
            if lv.foamview:
                pl = fs_view3d.Plotter(self, lv, on_level=self._level_changed)
                self.backend = "foamview"
                self._set_level(lv)
                return pl
            self._set_level(lv)
        except Exception as exc:                          # noqa: BLE001
            self.backend_note = str(exc)
        # VTK draws: pyvistaqt (and pyvista.plotting, which needs
        # matplotlib) is imported only now, not at the start.
        from pyvistaqt import QtInteractor
        return QtInteractor(self)

    def _set_level(self, lv):
        self.level = lv
        self.backend_note = lv.note
        self.level_changed.emit(lv.text(), lv.note_text())

    def _level_changed(self, lv):
        """Віджет сам перейшов на CPU (GPU відмовив під час роботи)."""
        self._set_level(lv)

    # --- керування акторами ---------------------------------------------

    def _drop(self, key: str):
        if self._top is not None and key in self.actors:
            # VTK: an x-ray layer is in the top renderer (_to_top).
            item = self.actors[key]
            for a in (item if isinstance(item, list) else [item]):
                try:
                    self._top.RemoveActor(a)
                except Exception:                           # noqa: BLE001
                    pass
        if key in self.actors:
            # Шар може бути з КІЛЬКОХ акторів: лінійка це три лінійки по
            # осях плюс підпис. Тому список — не виняток, а звичайний
            # випадок, і обробляти його треба тут, а не в кожному місці.
            item = self.actors[key]
            for a in (item if isinstance(item, list) else [item]):
                try:
                    self.plotter.remove_actor(a, render=False)
                except Exception:
                    pass
            del self.actors[key]

    def set_visible(self, key: str, visible: bool):
        """Show or hide the layer `key` and its LINKED layers."""
        found = False
        for k in (key, *self.LINKED.get(key, ())):
            item = self.actors.get(k)
            if item is None:
                continue
            found = True
            for a in (item if isinstance(item, list) else [item]):
                try:
                    a.SetVisibility(visible)
                except Exception:
                    pass
        if not found:
            return
        try:
            self.plotter.render()
        except Exception:
            pass

    def set_view(self, which: str):
        p = self.plotter
        {"iso": p.view_isometric, "xy": p.view_xy,
         "xz": p.view_xz, "yz": p.view_yz}[which]()

    def show_ruler(self, bounds=None):
        # ВИМКНЕНУ ЛІНІЙКУ НЕ БУДУЄМО ВЗАГАЛІ.
        #
        # Перша версія будувала її на кожен показ тіла й одразу ховала.
        # Виглядало дешево, а коштувало камери: `add_ruler` усередині
        # кличе `add_actor`, той — `reset_camera`, і наближений вид
        # відлітав від кожної зміни ролі чи налаштування деталі.
        # Користувач це помітив, а я ні: я дивився на видимість шару, а
        # не на те, що його побудова робить із камерою.
        if not self.chk["ruler"].isChecked():
            self._drop("ruler")
            return
        self._show_ruler_now(bounds)

    def _show_ruler_now(self, bounds=None):
        """Лінійки по трьох осях і габарит числами.

        НАВІЩО ЧИСЛА, А НЕ ЛИШЕ ЛІНІЇ. Питання, заради якого лінійку й
        просили, — «чи правильно прочиталися одиниці». На нього відповідає
        не вигляд, а розмір: літак має бути близько метра, а не міліметра
        й не кілометра. Тому підпис угорі показує габарит у міліметрах і
        метрах одразу — щоб помилку в тисячу разів було видно з одного
        погляду.

        Підписи ЛАТИНКОЮ й цифрами: у VTK немає кириличного шрифта, і
        українські літери вийшли б квадратиками.
        """
        self._drop("ruler")
        b = tuple(bounds) if bounds else self._body_bounds
        keep = (tuple(self.plotter.camera.position),
                tuple(self.plotter.camera.focal_point),
                float(self.plotter.camera.parallel_scale))
        if not b or b[1] <= b[0]:
            return
        lx, ly, lz = b[1] - b[0], b[3] - b[2], b[5] - b[4]
        # Лінійки ставимо ЗА тілом, а не крізь нього: інакше вони
        # ховаються в моделі й полічити по них нічого не можна.
        pad = 0.06 * max(lx, ly, lz, 1e-9)
        actors = []
        rulers = (
            ((b[0], b[2] - pad, b[4] - pad), (b[1], b[2] - pad, b[4] - pad),
             "X"),
            ((b[1] + pad, b[2], b[4] - pad), (b[1] + pad, b[3], b[4] - pad),
             "Y"),
            ((b[1] + pad, b[2] - pad, b[4]), (b[1] + pad, b[2] - pad, b[5]),
             "Z"),
        )
        for p1, p2, title in rulers:
            try:
                actors.append(self.plotter.add_ruler(
                    p1, p2, title=tr(title), font_size_factor=0.5,
                    label_format="%.3g", number_labels=5))
            except Exception:
                pass
        txt = (f"{lx * 1000:.0f} x {ly * 1000:.0f} x {lz * 1000:.0f} mm"
               f"   =   {lx:.3f} x {ly:.3f} x {lz:.3f} m")
        try:
            actors.append(self.plotter.add_text(
                txt, position="upper_left", font_size=11,
                color="#e8e8e8", name="ruler_text"))
        except Exception:
            pass
        if not actors:
            self.plotter.camera.position = keep[0]
            self.plotter.camera.focal_point = keep[1]
            self.plotter.camera.parallel_scale = keep[2]
            return
        self.actors["ruler"] = actors
        self.set_visible("ruler", self.chk["ruler"].isChecked())
        # ПОВЕРТАЄМО КАМЕРУ ТУДИ, ДЕ ВОНА БУЛА. `add_ruler` не приймає
        # `reset_camera`, тож інакше її не вбережеш: вона скидається
        # всередині, і побачити це можна лише по кадру.
        self.plotter.camera.position = keep[0]
        self.plotter.camera.focal_point = keep[1]
        self.plotter.camera.parallel_scale = keep[2]
        self.plotter.render()

    def show_body(self, mesh, reset=False):
        """The model in the visual style, with the shade (set_look).

        foamview draws the shade for each pixel (_screen_shade). Else the
        shade is per vertex: a thread computes it (_start_shade), the model
        shows at once without it and again when the shade is ready."""
        self._drop("edges")
        self._drop("hidden")
        self._shown = mesh
        if mesh is None or not mesh.n_cells:
            self._draw_body(mesh, reset)
            return
        if "Normals" not in mesh.point_data:
            mesh = geo.display_mesh(mesh)
        lines_of = mesh                 # the edges: of the model itself
        self._fx = self._screen_shade(mesh)
        if look.has_surface(self.style) and (self.ao or self.cavity) and not self._fx:
            try:
                mesh = self._shade_cache.peek(
                    mesh, look.shaded_key(self.ao, self.cavity))
            except KeyError:
                # Show the model now without the shade; the thread computes
                # it, and _shade_ready shows the model again.
                self._start_shade(self._shown, mesh)
        if self._vtk:
            # VTK draws the visible edges of a wireframe with its
            # hidden-line pass (body_style).
            self.renderer_hlr(self.style.startswith("wireframe")
                              and look.hides_lines(self.style))
        self._draw_body(mesh, reset)
        if self.style == "wireframe":
            self._hide_actor("body")    # only the lines, no surface
        elif self._vtk and self.style in ("shaded_hidden", "shaded_visible"):
            # VTK draws the edges of the surface itself, without flicker.
            try:
                prop = self.actors["body"].GetProperty()
                prop.SetEdgeVisibility(True)
                prop.SetEdgeColor(QtGui.QColor(COL_EDGE).getRgbF()[:3])
                prop.SetLineWidth(float(self.edge_width))
            except Exception:                               # noqa: BLE001
                pass
        self._show_edges(lines_of)
        self.set_visible("body", self.chk["body"].isChecked())
        self.plotter.render()

    def _draw_body(self, mesh, reset=False):
        """Показує тіло. Нормалі мають бути ВЖЕ пораховані.

        `smooth_shading=True` тут стояти не може: pyvista на кожен показ
        перераховує нормалі з `non_manifold_traversal=True`, і на збірці з
        перетинних деталей вивертає кожну сьому грань — вони темніють, і
        модель виглядає рваною, хоч у файлі все гаразд. Готуємо нормалі
        самі (`geo.display_mesh`), а тут лише малюємо.
        """
        self._drop("body")
        if mesh is None:
            # Тіла нема — нема й куди підлітати. Без цього «До моделі» йшла
            # б туди, де тіло стояло востаннє.
            self._body_bounds = None
            self.plotter.render()
            return
        if "Normals" not in mesh.point_data:
            mesh = geo.display_mesh(mesh)
        # Smooth shading: foamview takes the normals of the mesh (above);
        # VTK gets them too, with the Gouraud light set after add_mesh
        # (smooth_shading=True of pyvista computes other normals).
        self.actors["body"] = self.plotter.add_mesh(
            mesh, smooth_shading=self.smooth and not self._vtk, specular=0.3,
            show_edges=False, name="body", reset_camera=False,
            **self.body_style(mesh))
        if self.smooth and self._vtk:
            try:
                self.actors["body"].prop.interpolation = "gouraud"
            except Exception:                               # noqa: BLE001
                pass
        self.set_visible("body", self.chk["body"].isChecked())
        self._body_bounds = tuple(mesh.bounds)
        # Лінійка живе разом із тілом: габарит міняється від кожного
        # повороту, зсуву й зміни одиниць, і стара лінійка біля нового
        # тіла брехала б упевнено.
        self.show_ruler()
        if reset:
            self.fit_body()
        self.plotter.render()

    def body_colors(self, mesh) -> dict:
        """The colour arguments of add_mesh for the body. A subclass can
        colour the body by a cell array (MeshFix Studio: one colour for
        each body: scalars, preference "cell", cmap, clim)."""
        return {"color": COL_BODY}

    def body_style(self, mesh) -> dict:
        """The arguments of add_mesh for the body: the colours
        (body_colors), the visual style and the shade."""
        args = self.body_colors(mesh)
        style = self.style
        shaded = mesh.point_data.get(look.SHADE) is not None
        if self._vtk:
            if style.startswith("wireframe") and look.hides_lines(style):
                # The hidden-line pass of VTK draws the visible edges of a
                # body in wireframe (renderer_hlr).
                args.update(style="wireframe", line_width=1.0)
            elif shaded:
                mesh.point_data["ShadeRGB"] = self._vtk_rgb(mesh)
                args = {"scalars": "ShadeRGB", "rgb": True,
                        "preference": "point"}
            return args
        if style.startswith("wireframe"):
            args = {"depth_only": True}
        elif self._fx:
            args["effects"] = True
        elif shaded:
            args["shade"] = look.SHADE
        return args

    # --- the look (View > Visual Style, Ambient Occlusion, Cavity) ----------

    def set_look(self, style: str | None = None, ao: bool | None = None,
                 cavity: bool | None = None) -> None:
        """Change the look and draw the model again. style: a key of
        look.STYLES; ao, cavity: on or off. None keeps the value."""
        if style is not None and style in look.STYLE_KEYS:
            self.style = style
        if ao is not None:
            self.ao = bool(ao)
        if cavity is not None:
            self.cavity = bool(cavity)
        if self._shown is not None:
            self.show_body(self._shown)

    @property
    def _vtk(self) -> bool:
        return self.backend != "foamview"

    def _redraw_body(self) -> None:
        if self._shown is not None:
            self.show_body(self._shown)

    def _screen_shade(self, mesh) -> bool:
        """foamview: the shade for each pixel (look.FX_*). True: it draws
        it, so the shade per vertex is not necessary. False: VTK, an old
        foamview, an adapter that cannot, or no shade now."""
        p = self.plotter
        if self._vtk or not hasattr(p, "set_effects"):
            return False
        want = look.has_surface(self.style) and (self.ao or self.cavity)
        reach = look.FX_REACH * max(float(mesh.length), 1e-12) if want else 0.0
        ok = p.set_effects(look.FX_AO if want and self.ao else 0.0,
                           look.FX_CAVITY if want and self.cavity else 0.0, reach)
        return want and bool(ok)

    def _start_shade(self, shown, mesh) -> None:
        job = (shown, self.ao, self.cavity)
        self._shade_job = job
        self.shade_busy.emit(True)
        cache = self._shade_cache

        def run():
            try:
                look.shaded_mesh(mesh, job[1], job[2], cache)
            except Exception as exc:                        # noqa: BLE001
                # No shade, and no new try for this mesh.
                print(f"shade: {exc}", file=sys.stderr)
                cache.get(mesh, look.shaded_key(job[1], job[2]), lambda: mesh)
            self._shade_done.emit(job)

        threading.Thread(target=run, name="shade", daemon=True).start()

    @QtCore.Slot(object)
    def _shade_ready(self, job) -> None:
        if job is not self._shade_job:
            return                      # an old request: a newer one runs
        self._shade_job = None
        self.shade_busy.emit(False)
        shown, ao, cav = job
        if (shown is self._shown and ao == self.ao and cav == self.cavity
                and look.has_surface(self.style)):
            self.show_body(shown)

    def renderer_hlr(self, on: bool) -> bool:
        """VTK: the hidden-line removal of the main renderer (wireframe
        without the hidden edges). Returns True when it is on."""
        try:
            self.plotter.renderer.SetUseHiddenLineRemoval(bool(on))
        except Exception:                                   # noqa: BLE001
            return False
        return bool(on)

    def _hide_actor(self, key: str) -> None:
        """Remove the actor, but keep the bounds of the model."""
        item = self.actors.pop(key, None)
        if item is not None:
            try:
                self.plotter.remove_actor(item, render=False)
            except Exception:                               # noqa: BLE001
                pass

    def _vtk_rgb(self, mesh) -> np.ndarray:
        """VTK: the colour of each point with the shade (VTK has no shade:
        the colours carry it)."""
        k = np.asarray(mesh.point_data[look.SHADE], float)
        n_pts = mesh.n_points
        base = np.empty((n_pts, 3))
        args = self.body_colors(mesh)
        key = args.get("scalars")
        if "cmap" in args and key in mesh.cell_data:
            ids = np.asarray(mesh.cell_data[key])
            f = np.asarray(mesh.faces).reshape(-1, 4)[:, 1:]
            pid = np.zeros(n_pts, int)
            pid[f.ravel()] = np.repeat(ids, 3)
            table = np.array([QtGui.QColor(c).getRgbF()[:3]
                              for c in args["cmap"]])
            base[:] = table[np.clip(pid, 0, len(table) - 1)]
        else:
            base[:] = QtGui.QColor(args.get("color", COL_BODY)).getRgbF()[:3]
        return np.clip(base * k[:, None] * 255.0, 0, 255).astype(np.uint8)

    def _show_edges(self, mesh) -> None:
        """The edge layers of the style: "edges" (the edges you see, or all
        edges in «Wireframe») and "hidden" (the edges behind the surfaces,
        faint). VTK draws the visible edges itself in the other styles
        (show_edges of the surface, or its hidden-line pass)."""
        style = self.style
        if not look.has_edges(style):
            return
        need_vis = not self._vtk or style == "wireframe"
        need_hidden = look.shows_hidden(style)
        if not (need_vis or need_hidden):
            return
        lines = look.edges(mesh, geo.BODY)
        if lines is None:
            return
        p = self.plotter
        if need_vis:
            if style.startswith("wireframe"):
                colour = self.body_colors(lines)
                if "color" in colour:
                    colour = {"color": COL_WIRE}
            else:
                colour = {"color": COL_EDGE}
            extra = {} if self._vtk else {"overlay": look.hides_lines(style)}
            self.actors["edges"] = p.add_mesh(
                lines, name="edges", reset_camera=False,
                line_width=float(self.edge_width), **colour, **extra)
        if need_hidden:
            extra = {} if self._vtk else {"xray": True}
            a = p.add_mesh(lines, name="hidden", reset_camera=False,
                           line_width=float(self.edge_width), color=COL_HIDDEN,
                           opacity=HIDDEN_OPACITY, **extra)
            if self._vtk:
                self._to_top(a)
            self.actors["hidden"] = a

    @property
    def can_samples(self) -> bool:
        """The renderer can change its anti-aliasing (foamview on a GPU)."""
        return (hasattr(self.plotter, "set_samples") and self.level is not None
                and self.level.level != "cpu")

    def set_render(self, smooth: bool | None = None,
                   edge_width: float | None = None,
                   samples: int | None = None) -> None:
        """View > Render Settings: smooth shading, the edge width, the
        anti-aliasing (1, 2, 4, 8 samples; foamview on a GPU only). None
        keeps the value. The model is drawn again."""
        again = False
        if smooth is not None and bool(smooth) != self.smooth:
            self.smooth = bool(smooth)
            again = True
        if edge_width is not None and float(edge_width) != self.edge_width:
            self.edge_width = float(edge_width)
            again = True
        if samples is not None and self.can_samples:
            self.plotter.set_samples(int(samples))
        if again and self._shown is not None:
            self.show_body(self._shown)
        else:
            self.plotter.render()

    def _to_top(self, actor) -> None:
        """VTK: move the actor to a renderer on top of the scene (layer 1,
        with its own depth): it shows through the surfaces."""
        try:
            from vtkmodules.vtkRenderingCore import vtkRenderer
            p = self.plotter
            if self._top is None:
                top = vtkRenderer()
                top.SetLayer(1)
                top.InteractiveOff()
                top.SetActiveCamera(p.renderer.GetActiveCamera())
                rw = p.render_window
                rw.SetNumberOfLayers(max(2, rw.GetNumberOfLayers()))
                rw.AddRenderer(top)
                self._top = top
            p.renderer.RemoveActor(actor)
            self._top.AddActor(actor)
        except Exception:                                   # noqa: BLE001
            pass

    def show_selected(self, mesh) -> None:
        """Highlight the selected model: an orange, half-transparent copy a
        little outside its surface (along the normals: two layers on the
        same triangles flicker). None: no highlight."""
        self._drop("selected")
        if mesh is not None and mesh.n_cells:
            m = mesh.copy()
            if "Normals" not in m.point_data:
                m = geo.display_mesh(m)
            nrm = m.point_data.get("Normals")
            if nrm is not None:
                m.points = (np.asarray(m.points)
                            + np.asarray(nrm) * (0.002 * max(m.length, 1e-12)))
            self.actors["selected"] = self.plotter.add_mesh(
                m, color=COL_SELECTED, opacity=0.6, smooth_shading=False,
                show_edges=False, name="selected", reset_camera=False)
            self.set_visible("selected", self.chk["body"].isChecked())
        self.plotter.render()

    @property
    def has_model(self) -> bool:
        """Чи є в сцені тіло, до якого можна підлетіти."""
        return self._body_bounds is not None

    def fit_body(self):
        """Вписує в кадр МОДЕЛЬ, а не всю сцену.

        Домен більший за тіло разів у пʼятнадцять, тому reset_camera() без
        обмежень робить модель цяткою на пів екрана порожнечі — і поворот на
        90° стає візуально непомітним.
        """
        if self._body_bounds is not None:
            self.plotter.reset_camera(bounds=self._body_bounds)
        else:
            self.plotter.reset_camera()
        # Інакше наступний add_mesh знову вважатиме камеру «невстановленою»
        # і сам перескочить на межі всієї сцени.
        self.plotter.renderer.camera_set = True
        self.plotter.render()

    def fit_all(self):
        self.plotter.reset_camera()
        self.plotter.render()

    def look_at(self, point, radius: float, outward=None):
        """Підлітає до точки, по змозі не міняючи напрямку погляду.

        Напрямок лишаємо той самий свідомо: людина щойно дивилася на модель
        під зрозумілим їй кутом, і раптова зміна ракурсу збиває з пантелику
        сильніше, ніж допомагає. Але якщо з цього боку місце затулене самим
        тілом, дивитися туди марно — тоді заходимо ззовні, з боку `outward`.
        """
        camera = self.plotter.camera
        eye = np.array(camera.position, dtype=float)
        focus = np.array(camera.focal_point, dtype=float)
        direction = eye - focus
        length = float(np.linalg.norm(direction))
        if length < 1e-12:
            direction = np.array([1.0, -1.0, 0.6])
            length = float(np.linalg.norm(direction))
        direction = direction / length
        if outward is not None:
            out = np.asarray(outward, dtype=float)
            out_len = float(np.linalg.norm(out))
            if out_len > 1e-12:
                out = out / out_len
                if float(np.dot(direction, out)) < 0.25:
                    # Камера дивилася б крізь тіло: заходимо з вулиці,
                    # трохи збоку — так видно і саме місце, і його оточення.
                    direction = out * 0.8 + direction * 0.2
                    direction = direction / float(np.linalg.norm(direction))
        target = np.asarray(point, dtype=float)
        away = max(radius * 6.0, 1e-4)
        camera.focal_point = tuple(target)
        camera.position = tuple(target + direction * away)
        self.plotter.renderer.reset_camera_clipping_range()
        self.plotter.renderer.camera_set = True
        self.plotter.render()

    def show_problem(self, key: str, data, count: int = 0):
        """Шар проблемної геометрії: сама підсвітка плюс стан чекбокса.

        Показати МІСЦЕ важливіше, ніж назвати кількість: «38 дірок» у таблиці
        не каже, чи вони в хвостовому обтічнику, чи рівно там, де ви збираєтесь
        рахувати відрив.
        """
        self._drop(key)
        if data is not None and data.n_points:
            actor = self.plotter.add_mesh(
                data, name=key, reset_camera=False, **_LAYER_STYLE[key])
            self.actors[key] = actor
            # Підсвітка граней лежить рівно на поверхні тіла, тому без зсуву
            # по глибині вони з тілом бʼються за пікселі й підсвітка блимає
            # плямами або зникає зовсім.
            try:
                mapper = actor.GetMapper()
                mapper.SetResolveCoincidentTopologyToPolygonOffset()
                mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(
                    -6, -6)
                mapper.SetRelativeCoincidentTopologyLineOffsetParameters(-6, -6)
            except AttributeError:
                pass
            self.set_visible(key, self.chk[key].isChecked())
        self.set_problem(key, count)
        self.plotter.render()

    def show_holes(self, edges):
        self.show_problem("holes", edges,
                          0 if edges is None else int(edges.n_cells))

    def set_problem(self, key: str, count: int, tip: str = ""):
        """Підпис чекбокса: скільки цього в моделі й що з цим робити."""
        chk = self.chk.get(key)
        if chk is None:
            return
        label, colour, advice = PROBLEM_LAYERS[key]
        if count:
            chk.setEnabled(True)
            chk.setText(tr("{label} {count}", label=label,
                           count=count_text(count)))
            chk.setStyleSheet(f"color:{colour}; font-weight:bold;")
            chk.setToolTip(advice)
        else:
            chk.setEnabled(False)
            chk.setText(label)
            chk.setStyleSheet("color:#6b7278;")
            chk.setToolTip(tr("{label}: this model does not have it", label=label))

    def mark_spot(self, centre, radius: float):
        """Ставить помітну кулю там, куди щойно підлетіли.

        Саму дірку буває затулено обшивкою — тоді людина дивиться в
        потрібне місце й не бачить нічого. Куля видно завжди, і з неї
        зрозуміло, що камера не промахнулася.
        """
        self._drop("spot")
        if centre is None:
            self.plotter.render()
            return
        sphere = pv.Sphere(radius=max(radius, 1e-5) * 0.75, center=centre)
        self.actors["spot"] = self.plotter.add_mesh(
            sphere, color=COL_SPOT, opacity=0.35, name="spot",
            reset_camera=False)
        self.plotter.render()

    def clear_problems(self):
        self._drop("spot")
        for key in PROBLEM_LAYERS:
            self._drop(key)
            self.set_problem(key, 0)


def shade_bar(view: Viewport, parent=None) -> QtWidgets.QProgressBar:
    """A busy bar for the status bar of the window: it shows while `view`
    computes the shade per vertex (View > Ambient Occlusion, Cavity) in its
    thread. The window stays free in that time."""
    bar = QtWidgets.QProgressBar(parent)
    bar.setRange(0, 0)
    bar.setMaximumWidth(120)
    bar.setTextVisible(False)
    bar.setToolTip("Computing the shade of the model "
                   "(ambient occlusion, cavity)")
    bar.hide()
    view.shade_busy.connect(bar.setVisible)
    return bar


def _flag(value) -> bool:
    """A bool of the settings: QSettings can give the text «true»."""
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return bool(value)


class _WaitCursor:
    """The wait cursor while the view draws the edges of a large model."""

    def __enter__(self):
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)

    def __exit__(self, *_exc):
        QtWidgets.QApplication.restoreOverrideCursor()
        return False


# View > Render Settings: the choices.
SAMPLES = (1, 2, 4, 8)
EDGE_WIDTHS = (1.0, 1.5, 2.0, 3.0)


class RenderDialog(QtWidgets.QDialog):
    """View > Render Settings…: the anti-aliasing (samples for each pixel),
    the smooth shading of curved surfaces, the width of the edge lines."""

    def __init__(self, view: "Viewport", parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Render Settings"))
        form = QtWidgets.QFormLayout(self)
        self.cmb_samples = QtWidgets.QComboBox()
        for n in SAMPLES:
            self.cmb_samples.addItem(tr("Off") if n == 1 else f"{n}×", n)
        now = int(getattr(view.plotter, "samples", 4))
        self.cmb_samples.setCurrentIndex(
            SAMPLES.index(now) if now in SAMPLES else 2)
        self.cmb_samples.setEnabled(view.can_samples)
        self.cmb_samples.setToolTip(
            tr("Smooth edges: more samples for each pixel make the edges of "
               "the model less jagged, but the GPU does more work. The GPU "
               "can use fewer samples than you set.")
            if view.can_samples else
            tr("Only when the 3D view draws with a GPU (foamview)"))
        form.addRow(tr("Anti-aliasing:"), self.cmb_samples)
        self.chk_smooth = QtWidgets.QCheckBox(tr("Smooth shading"))
        self.chk_smooth.setChecked(view.smooth)
        self.chk_smooth.setToolTip(
            tr("Curved surfaces (holes, fillets, cones) show smooth, not as "
               "flat facets. Sharp edges stay sharp (angle more than 45°)."))
        form.addRow("", self.chk_smooth)
        self.cmb_edge = QtWidgets.QComboBox()
        for w in EDGE_WIDTHS:
            self.cmb_edge.addItem(f"{w:g} px", w)
        self.cmb_edge.setCurrentIndex(
            EDGE_WIDTHS.index(view.edge_width)
            if view.edge_width in EDGE_WIDTHS else 0)
        self.cmb_edge.setToolTip(
            tr("The width of the edge lines of the styles with edges"))
        form.addRow(tr("Edge width:"), self.cmb_edge)
        bb = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def values(self) -> dict:
        return {"samples": int(self.cmb_samples.currentData()),
                "smooth": self.chk_smooth.isChecked(),
                "edge_width": float(self.cmb_edge.currentData())}


class LookMenu(QtCore.QObject):
    """The commands of the look of a Viewport in a menu of the window:
    Visual Style (a submenu, Ctrl+4 ... Ctrl+9, the shortcuts of Autodesk
    Fusion), Ambient Occlusion (Ctrl+Shift+A) and Cavity (Ctrl+Shift+C).

    `store` keeps the choice between the sessions: an object with
    value(key, default) and setValue(key, value), as QSettings. The keys
    are SETTINGS. Without a store, the choice lasts until the program
    closes. The look of the last session is set on the view at once
    (restore), before the model shows.
    """

    SETTINGS = ("visual_style", "ambient_occlusion", "cavity",
                "render_samples", "render_smooth", "render_edge_width")

    def __init__(self, menu: QtWidgets.QMenu, view: Viewport, store=None,
                 parent=None):
        super().__init__(parent if parent is not None else menu)
        self.view = view
        self.store = store
        self.restore()
        vis = menu.addMenu("Visual Style")
        vis.setToolTipsVisible(True)
        self.menu_style = vis
        self.group = QtGui.QActionGroup(self)
        self.act_style: dict[str, QtGui.QAction] = {}
        for key, text, keys, tip in look.STYLES:
            act = vis.addAction(text)
            act.setCheckable(True)
            act.setChecked(key == view.style)
            act.setShortcut(QtGui.QKeySequence(keys))
            act.setToolTip(tip)
            act.triggered.connect(lambda _=False, k=key: self.set_style(k))
            self.group.addAction(act)
            self.act_style[key] = act
        menu.setToolTipsVisible(True)
        self.act_ao = menu.addAction("Ambient Occlusion")
        self.act_ao.setCheckable(True)
        self.act_ao.setChecked(view.ao)
        self.act_ao.setShortcut(QtGui.QKeySequence("Ctrl+Shift+A"))
        self.act_ao.setToolTip(
            "Make the places that the light cannot easily reach darker: "
            "gaps, inner corners, holes. Only with a shaded style.")
        self.act_ao.toggled.connect(lambda on: self.set_shade(ao=on))
        self.act_cavity = menu.addAction("Cavity")
        self.act_cavity.setCheckable(True)
        self.act_cavity.setChecked(view.cavity)
        self.act_cavity.setShortcut(QtGui.QKeySequence("Ctrl+Shift+C"))
        self.act_cavity.setToolTip(
            "Make the concave edges darker and the convex edges lighter. "
            "Only with a shaded style.")
        self.act_cavity.toggled.connect(lambda on: self.set_shade(cavity=on))
        self.act_render = menu.addAction("Render Settings…")
        self.act_render.setToolTip(
            "The anti-aliasing, the smooth shading of curved surfaces and "
            "the width of the edge lines")
        self.act_render.triggered.connect(self.edit_render)

    def _get(self, key: str, default):
        if self.store is None:
            return default
        try:
            value = self.store.value(key, default)
        except Exception:                                   # noqa: BLE001
            return default
        return default if value is None else value

    def _put(self, key: str, value) -> None:
        if self.store is not None:
            self.store.setValue(key, value)

    def restore(self) -> None:
        """Set the look of the last session on the view (no new frame)."""
        style = str(self._get("visual_style", look.DEFAULT_STYLE))
        self.view.style = style if style in look.STYLE_KEYS else look.DEFAULT_STYLE
        self.view.ao = _flag(self._get("ambient_occlusion", False))
        self.view.cavity = _flag(self._get("cavity", False))
        self.view.smooth = _flag(self._get("render_smooth", True))
        try:
            width = float(self._get("render_edge_width", 1.0))
        except (TypeError, ValueError):
            width = 1.0
        self.view.edge_width = width if width in EDGE_WIDTHS else 1.0
        try:
            samples = int(self._get("render_samples", 4))
        except (TypeError, ValueError):
            samples = 4
        if hasattr(self.view.plotter, "set_samples"):
            # Before the renderer is made (at the start): no new renderer.
            self.view.plotter.set_samples(samples if samples in SAMPLES else 4)

    def edit_render(self) -> bool:
        """View > Render Settings…: the dialog; OK sets and keeps the
        values. True when the person pushed OK."""
        dlg = RenderDialog(self.view, self.parent() if isinstance(
            self.parent(), QtWidgets.QWidget) else None)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return False
        self.apply_render(**dlg.values())
        return True

    def apply_render(self, samples: int, smooth: bool,
                     edge_width: float) -> None:
        self._put("render_samples", int(samples))
        self._put("render_smooth", bool(smooth))
        self._put("render_edge_width", float(edge_width))
        with _WaitCursor():
            self.view.set_render(smooth=smooth, edge_width=edge_width,
                                 samples=samples)

    def set_style(self, style: str) -> None:
        """Visual Style: shaded or wireframe, with or without the edges."""
        if style not in look.STYLE_KEYS:
            return
        self._put("visual_style", style)
        act = self.act_style[style]
        if not act.isChecked():
            act.setChecked(True)
        with _WaitCursor():
            self.view.set_look(style=style)

    def set_shade(self, ao: bool | None = None,
                  cavity: bool | None = None) -> None:
        """Ambient Occlusion, Cavity: each one on or off."""
        for value, key, act in ((ao, "ambient_occlusion", self.act_ao),
                                (cavity, "cavity", self.act_cavity)):
            if value is None:
                continue
            self._put(key, bool(value))
            if act.isChecked() != bool(value):
                act.blockSignals(True)
                act.setChecked(bool(value))
                act.blockSignals(False)
        with _WaitCursor():
            self.view.set_look(ao=ao, cavity=cavity)

"""Edit > «Keyboard Shortcuts…»: the person sets the key of each menu
command.

Each command of the menu bar gets an id: its objectName, else the English
texts of its menus and its own text («&View/Section View»), so the id
stays the same in each interface language. The settings keep only the
keys that are different from the default (group «shortcuts»); an empty
value means «no key».
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from meshfix import i18n as fs_i18n
from meshfix.i18n import tr

GROUP = "shortcuts"
_DEFAULT = "meshfix_default_shortcut"
_PORTABLE = QtGui.QKeySequence.PortableText
_NATIVE = QtGui.QKeySequence.NativeText


def _key(text: str) -> str:
    return fs_i18n.key_of(text) or text


def _plain(text: str) -> str:
    """A menu text without the «&» of the mnemonic."""
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&")


def commands(menubar: QtWidgets.QMenuBar) -> list:
    """[(id, path for the person, QAction)] of the commands of the menus,
    in the order of the menus. The first call keeps the default key of
    each command (in a property of the action)."""
    out = []

    def walk(menu: QtWidgets.QMenu, ids: list, names: list):
        for act in menu.actions():
            if act.isSeparator():
                continue
            sub = act.menu()
            if sub is not None:
                walk(sub, ids + [_key(sub.title())], names + [_plain(sub.title())])
                continue
            if not act.text():
                continue
            if act.property(_DEFAULT) is None:
                act.setProperty(_DEFAULT, act.shortcut().toString(_PORTABLE))
            cid = act.objectName() or "/".join(ids + [_key(act.text())])
            out.append((cid, " ▸ ".join(names + [_plain(act.text())]), act))

    for act in menubar.actions():
        if act.menu() is not None:
            m = act.menu()
            walk(m, [_key(m.title())], [_plain(m.title())])
    return out


def default_of(act: QtGui.QAction) -> str:
    return str(act.property(_DEFAULT) or "")


def apply(menubar: QtWidgets.QMenuBar, store: QtCore.QSettings) -> None:
    """Set the keys of the settings on the commands (at the start)."""
    store.beginGroup(GROUP)
    try:
        saved = {k: str(store.value(k, "") or "") for k in store.allKeys()}
    finally:
        store.endGroup()
    for cid, _path, act in commands(menubar):
        if cid in saved:
            act.setShortcut(QtGui.QKeySequence(saved[cid], _PORTABLE))


def save(menubar: QtWidgets.QMenuBar, store: QtCore.QSettings,
         keys: dict) -> None:
    """Set `keys` ({id: portable key text}) on the commands, and keep the
    ones that are not the default in the settings."""
    store.beginGroup(GROUP)
    try:
        store.remove("")
        for cid, _path, act in commands(menubar):
            if cid not in keys:
                continue
            text = keys[cid]
            act.setShortcut(QtGui.QKeySequence(text, _PORTABLE))
            if text != default_of(act):
                store.setValue(cid, text)
    finally:
        store.endGroup()
    store.sync()


class ShortcutDialog(QtWidgets.QDialog):
    """The table of the commands and their keys. Select a command, push the
    new keys in the field below. A key that another command has moves to
    this command (the label says which command lost it)."""

    def __init__(self, menubar: QtWidgets.QMenuBar, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Keyboard Shortcuts"))
        self.resize(620, 560)
        self._cmds = commands(menubar)
        self.keys = {cid: act.shortcut().toString(_PORTABLE)
                     for cid, _p, act in self._cmds}
        lay = QtWidgets.QVBoxLayout(self)
        self.find = QtWidgets.QLineEdit()
        self.find.setPlaceholderText(tr("Find a command or a key"))
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(self._filter)
        lay.addWidget(self.find)
        self.table = QtWidgets.QTableWidget(len(self._cmds), 2)
        self.table.setHorizontalHeaderLabels([tr("Command"), tr("Shortcut")])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        head.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        for row, (_cid, path, _act) in enumerate(self._cmds):
            self.table.setItem(row, 0, QtWidgets.QTableWidgetItem(path))
            self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(""))
            self._show_row(row)
        self.table.itemSelectionChanged.connect(self._selected)
        lay.addWidget(self.table, 1)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(tr("Shortcut:")))
        self.edit = QtWidgets.QKeySequenceEdit()
        self.edit.setMaximumSequenceLength(1)
        self.edit.setToolTip(tr("Push the new keys"))
        self.edit.keySequenceChanged.connect(self._typed)
        row.addWidget(self.edit, 1)
        self.btn_clear = QtWidgets.QPushButton(tr("No Shortcut"))
        self.btn_clear.setToolTip(tr("Remove the shortcut of this command"))
        self.btn_clear.clicked.connect(lambda: self._set(""))
        row.addWidget(self.btn_clear)
        self.btn_default = QtWidgets.QPushButton(tr("Default"))
        self.btn_default.setToolTip(tr("Use the default shortcut of this command"))
        self.btn_default.clicked.connect(self._default)
        row.addWidget(self.btn_default)
        lay.addLayout(row)
        self.note = QtWidgets.QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#e0a030;")
        lay.addWidget(self.note)

        bb = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.btn_all = bb.addButton(tr("Reset All"),
                                    QtWidgets.QDialogButtonBox.ResetRole)
        self.btn_all.setToolTip(tr("Use the default shortcut of each command"))
        self.btn_all.clicked.connect(self._reset_all)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._enable(False)
        if self._cmds:
            self.table.selectRow(0)

    # ------------------------------------------------------------------
    def _show_row(self, row: int) -> None:
        cid, _path, act = self._cmds[row]
        text = self.keys[cid]
        item = self.table.item(row, 1)
        item.setText(QtGui.QKeySequence(text, _PORTABLE).toString(_NATIVE))
        font = item.font()
        font.setBold(text != default_of(act))
        item.setFont(font)

    def _row(self) -> int:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _enable(self, on: bool) -> None:
        for w in (self.edit, self.btn_clear, self.btn_default):
            w.setEnabled(on)

    def _selected(self) -> None:
        row = self._row()
        self._enable(row >= 0)
        self.note.setText("")
        if row < 0:
            return
        cid = self._cmds[row][0]
        self.edit.blockSignals(True)
        self.edit.setKeySequence(QtGui.QKeySequence(self.keys[cid], _PORTABLE))
        self.edit.blockSignals(False)

    def _typed(self, seq: QtGui.QKeySequence) -> None:
        if seq.isEmpty():
            return
        self._set(seq.toString(_PORTABLE))

    def _default(self) -> None:
        row = self._row()
        if row >= 0:
            self._set(default_of(self._cmds[row][2]))

    def _set(self, text: str) -> None:
        """Give the key `text` to the selected command. Another command with
        the same key loses it."""
        row = self._row()
        if row < 0:
            return
        cid = self._cmds[row][0]
        self.note.setText("")
        if text:
            for other, (ocid, opath, _a) in enumerate(self._cmds):
                if ocid != cid and self.keys[ocid] == text:
                    self.keys[ocid] = ""
                    self._show_row(other)
                    self.note.setText(tr(
                        "{key} was the shortcut of «{command}». That command "
                        "has no shortcut now.",
                        key=QtGui.QKeySequence(text, _PORTABLE).toString(_NATIVE),
                        command=opath))
        self.keys[cid] = text
        self._show_row(row)
        self.edit.blockSignals(True)
        self.edit.setKeySequence(QtGui.QKeySequence(text, _PORTABLE))
        self.edit.blockSignals(False)

    def _reset_all(self) -> None:
        for row, (cid, _p, act) in enumerate(self._cmds):
            self.keys[cid] = default_of(act)
            self._show_row(row)
        self.note.setText("")
        self._selected()

    def _filter(self, text: str) -> None:
        text = text.strip().lower()
        for row in range(self.table.rowCount()):
            hay = (self.table.item(row, 0).text() + " "
                   + self.table.item(row, 1).text()).lower()
            self.table.setRowHidden(row, bool(text) and text not in hay)

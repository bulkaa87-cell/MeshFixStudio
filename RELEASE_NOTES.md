MeshFix Studio repairs triangle meshes (STL, 3MF, OBJ, PLY, OFF, glTF,
VTK): open a mesh, see its problems in 3D, repair it, and export it.

The program does not need Python.

## What is new in 0.4.15

- MeshFix Web, MeshFix on a phone: open
  <https://bulkaa87-cell.github.io/MeshFixStudio/> on Android or iPhone.
  It opens STL, 3MF, OBJ, PLY, OFF, glTF and ZIP archives, shows the
  problems in 3D, repairs the mesh with the same Rust code as MeshFix
  Studio (as WebAssembly), and saves or shares STL, 3MF or OBJ. Install it
  on the Home screen: it then works offline. The files stay on the phone.
  The release also has the site as MeshFix-Web-0.4.15.zip.

## What is new in 0.4.14

- Open a ZIP archive: File > Open…, File > Add… or a drop on the window.
  The program opens all the mesh files in the archive, also in folders
  and in different formats (an STL, an OBJ and a STEP file in one
  archive). Each file becomes a body with the name of the file. The
  program skips the other files (pictures, texts, a ZIP in the ZIP), and
  the log shows their names. When a mesh file in the archive does not
  read, the other files open, and the log shows the file and the error.
  A glTF file in the archive finds its .bin file next to it.

## What is new in 0.4.13

- The program starts faster. A start window with a progress bar shows
  at once, and the main window loads behind it. The program loads only
  the parts of VTK that it uses. The program no longer looks for all the
  graphics adapters at each start: it keeps the last answer, and it does
  the search again in the background 10 seconds after the start. When
  the adapters changed, the next start makes the full selection again.
- View > Section View is fast: the graphics card cuts the model at the
  plane for each pixel, thus the slider moves at once also on a model of
  2 million triangles (about 0.02 s for each move, before about 1 s).
  The CPU and VTK views cut the mesh as before.
- Edit > Keyboard Shortcuts…: a table of all the commands of the menus,
  with a find field. Push the new keys to set a shortcut. When a key
  belongs to a different command, the key moves to this command, and the
  dialog tells you which command lost it. «Default» and «Reset All» set
  the default keys again. The program keeps your keys.
- View > Render Settings…: anti-aliasing (off, 2×, 4× or 8×, when the
  graphics card can do it), smooth shading, and the width of the edge
  lines. Smooth shading is now on by default: round surfaces look round,
  and edges sharper than 45° stay sharp.
- The edge lines no longer show as dashes at the outline of the model:
  the surfaces are now a small distance behind the lines.

## What is new in 0.4.12

- Help > Check for Updates…: the program looks for a newer version at
  once and tells you the answer. When there is a newer version, one click
  updates the program, as a click on the badge in the right corner of the
  menu bar does. When the program already knows a newer version, the
  command is «Update to X…».
- The look of the model (View > Visual Style, Ambient Occlusion, Cavity)
  is now in the shared package foamview: foamview.look, and
  Viewport.set_look, LookMenu and shade_bar in foamview.viewport.
  OpenFOAM Studio uses the same code, thus both programs show a model in
  the same way.
- The check boxes of the problem layers show a count in the number format
  of the language: «1,234» in English, «1 234» in Ukrainian.
- The probe of the 3D view in a child process of an installed program
  writes its answer also when the program has no console
  (foamview.level.probe_main).

## What is new in 0.4.11

- View > Ambient Occlusion and View > Cavity: the 3D view now draws the
  shade for each pixel of the screen, as Blender does. The shade no longer
  depends on the triangles of the mesh. In 0.4.10 the shade was a value
  for each vertex, and on the long, thin triangles of a CAD mesh it looked
  torn. Now gaps, holes and edges show clean, at once, without a
  computation in the background. This works on the GPU, on the software
  adapters and on the CPU renderer. With VTK, and on an adapter that
  cannot draw it, the program computes the shade for each vertex, as
  before.

## What is new in 0.4.10

- Export Each Body: a new button and File > Export Each Body. Select a
  format, then a folder. Each checked body goes to a file of its own, with
  the name of the body (after a change of the model: <name>_repaired). It
  replaces the check box «A file for each body». «Export…» still writes
  all checked bodies to one file.
- Bodies that touch, in one STL file: a reader joins the equal points of
  all bodies. Thus the edges where two bodies touch had four faces in the
  file. The export check then showed non-manifold edges (for example
  0 → 1,270 on an assembly of 57 bodies). The step «STL-safe output» now
  also moves these points apart, by about 0.001 mm, also where the bodies
  cut into each other. This is also correct for an ASCII STL with a
  `solid` block for each body.
- Export Each Body writes and checks the files in the background, with a
  percent bar.
- The page of a release shows only the changes of its version.
  RELEASE_NOTES.md keeps the changes of all versions.
- View > Visual Style: six styles, as in Autodesk Fusion (Ctrl+4 ...
  Ctrl+9): shaded or wireframe, with all edges of the triangles, with only
  the edges that you can see, or with the edges behind the surfaces shown
  faintly. In a wireframe, each body has its colour.
- View > Ambient Occlusion and View > Cavity: two separate settings on top
  of a shaded style. Ambient occlusion makes gaps, inner corners and holes
  darker. Cavity makes concave edges darker and convex edges lighter. The
  program computes them in the background, with a bar. It works on each
  level of the 3D view (GPU, software adapter, VTK, CPU).

## What is new in 0.4.9

- The meshfix repair removes thin closed shells that lie on the surface of
  a larger body. Where two bodies have the same curved face, the union
  could keep such a shell, and it showed as a patch on the skin.
- The meshfix repair removes lids that face into the body. Where the union
  keeps two sheets on top of each other, the hole fill could close the gap
  between them with such a lid, and it showed as a dark patch. The repair
  cuts out the lid and fills the hole again.
- New, optional: a local remesh of the faces that the repair made. It makes
  their triangles more regular and keeps them on the surface. It is off by
  default. To try it, set the environment variable MESHFIX_LOCAL_REMESH=1.

## What is new in 0.4.8

- The meshfix repair no longer makes a fan of long, flat triangles where
  two bodies touch on the same curved surface (for example a wing root
  that lies on the fuselage). Such a place could become a double sheet,
  the union then cut a hole into the skin, and the hole fill was flat.
  Now the repair finds faces that left the input surface and does the
  union again without the double sheet there. On such models the repair
  takes longer (about two times).

## What is new in 0.4.7

- Select bodies in the 3D view: a click on a body selects it in the
  list «Bodies to export» (the list opens), Ctrl+click adds or removes a
  body, a click beside the model clears the selection. A drag still
  turns the camera. The selected bodies are orange in the 3D view.
  «Delete Selected» (key Delete) deletes them.
- Section view: View > Section View (Ctrl+K). A plane across X, Y or Z
  cuts the model; the bar under the 3D view moves the plane, «Other
  side» shows the other part. The cut line is blue. The problem marks,
  the selection and the 3D click use the same cut.

## What is new in 0.4.6

- Linux: the 3D view uses the graphics card also on new systems. The
  AppImage had old copies of system libraries (libstdc++ and others) of
  the build system. On Fedora 44 the graphics driver then did not load,
  and the 3D view said «libOSMesa not found» and drew on the CPU. The
  program now uses the libraries of the system.
- Linux: at the start, the AppImage checks the system libraries. If one
  is missing, it asks and installs it with the package manager of the
  system (apt, dnf, zypper or pacman).
- A browser removes the execute permission from a downloaded file: make
  the AppImage executable first (right-click > Properties > «Executable
  as Program», or `chmod +x`).

## What is new in 0.4.5

- Delete bodies: in the list «Bodies to export», select one or more
  bodies (Ctrl or Shift for more) and click «Delete Selected», or use
  Edit > Delete Selected Bodies (key Delete). The other bodies keep their
  names and colours. Undo brings the bodies back. One body at least
  stays.
- Open STEP files (.step, .stp) of CAD programs: a 3D view of the model,
  the check, the repair, and the export to STL, 3MF, OBJ, PLY, OFF, glTF
  or VTK. OpenCASCADE makes the triangles. Each solid is a body with the
  name of its part in the assembly. The read shows a progress bar with
  the percent of the triangle step.
- File > STEP Detail: Coarse, Normal (default), Fine, Very fine. A change
  reads the open STEP file again.
- The installer is about 170 MB larger on the disk (OpenCASCADE).

## What is new in 0.4.4

- A version badge in the right corner of the menu bar. When a newer
  release is on GitHub, the badge shows «Update to X». On Windows, one
  click downloads the installer (a progress bar with the percent, the MB
  and the speed), compares its SHA-256 with SHA256SUMS.txt of the release,
  closes the program, installs the new version silent and starts the
  program again. On macOS and Linux the click opens the release page.
  A right click: «Look for a newer version», «Open the release page».

## What is new in 0.4.3

- The 3D view reads the lines of a mesh also when VTK keeps their offsets
  in an implicit array (vtkAffineArray). In the installed program, such
  lines (for example the edges of a box) were not drawn, because
  vtk_to_numpy of VTK 9.7 fails on these arrays there. OpenFOAM Studio
  showed no domain, point in flow and flow arrow for this reason.

## What is new in 0.4.2

- «Bodies to export»: a body without a check is also not in the 3D view.
  The other bodies keep their colours.

## What is new in 0.4.1

- The Windows installer removes the installed version (also 0.4.0 and
  older) before it installs the new one. Files of the old version do not
  stay in the program folder, and an install "for all users" and an
  install "for this user" do not stay side by side. The settings of the
  program stay.

## What is new in 0.4.0

- «Split» (Ctrl+P): each separate part of a body becomes a body of its own,
  with a colour of its own in the 3D view. Solids that touch on a face, an
  edge or a vertex become separate bodies too: at an edge with four faces,
  the faces are paired by their angle around the edge and their
  orientation (crates/meshfix/src/split.rs). A cavity stays in the body
  around it. Undo goes back. 3MF, OBJ, ASCII STL, glTF and VTK keep the
  bodies apart.
- Open more than one file at a time (the dialog or a drop), and File ›
  Add… (Ctrl+Shift+O) to add files to the model. Each file is a body with
  a colour of its own.
- «Bodies to export» under the log (closed at the start): the bodies with
  the colour of the 3D view and a check box. The export writes the
  checked bodies, in one file or with «A file for each body» in a file
  for each body (<name>_<body>.<extension>). Each file is checked after
  the export.

## What is new in 0.3.1

- Fewer folded faces (two neighbor triangles folded onto each other at
  about 180 degrees). The repair removes the extra vertices on straight
  fold lines; only the triangles of the two walls change. On a large
  aircraft model: 15 855 -> 13 225 folded faces, the shape moves by at
  most 0.001 mm. All counts of the check, the crossing faces and the
  distance to the input stay the same.

## What is new in 0.3.0

- Open and export: STL (binary and ASCII), 3MF, OBJ, PLY (binary and
  ASCII), OFF, glTF (.glb, .gltf), VTP and legacy VTK. The export dialog
  has a filter for each format; the extension selects the format.
- 3MF: millimetres, one object for each body, the names of the bodies. The
  reader takes the unit of the file, the components and transforms, and
  the object names of Bambu Studio and OrcaSlicer.
- Bodies: the objects of a file stay separate bodies. The repair repairs
  each body alone. A format without bodies gets one merged body, and the
  dialog and the log say so.
- Units: 3MF and glTF give their unit; the other formats are written in
  the units of the input file, and the log says that the format keeps no
  unit.
- The step «STL-safe output» runs at the export to STL and glTF (float32
  coordinates), on the coordinates of the file. The other formats keep the
  points of the repair as they are.
- API: `meshfix.formats`, `meshfix.check.save_mesh()`, `format_for()`,
  `export_filters()`, `split_bodies()`, `join_bodies()`;
  `repair_meshes(..., stl_safe=False)` and `_native.repair(...,
  stl_safe=False)`. `write_mesh()` stays as in 0.2.0.
- OpenFOAM Studio uses the file formats of this version too.

## What was new in 0.2.0

- The repair steps have new names. Each step has an id (ASCII) and a name
  in English and Ukrainian: stitch seams, fill tiny holes, remove
  duplicates, fix orientation, fill holes, merge bodies, fix degenerate
  faces, remove tiny shells, split T-junctions, STL-safe output. The
  report of the native module (`stages`, `fallback`, `undone`) and
  `stop_after` use the new ids. The old ids still work as input
  (`meshfix.repair.LEGACY_STEP_IDS`, `Stage::from_name` in Rust).
- The text «What the repair did» shows each step with its count and time
  as a tooltip.
- The open and export dialogs show their texts in Ukrainian too.
- `meshfix.check.READERS` and `WRITERS`: one table of the file formats for
  reading and writing. `write_mesh()` writes with the writer of the suffix.
- OpenFOAM Studio uses the packages `meshfix-core` and `foamview` of this
  version: one repair code for both programs.

## What was new in 0.1.2

- A repaired mesh keeps its counts after the export to STL (the last
  repair step, now «STL-safe output»).
- meshfix: the result is close to the Windows 3D-model repair; this is
  checked by measurements on test meshes.
- The native modules keep no folder of the build computer.

## Download

| System | File |
|---|---|
| Windows 10, 11 (x64) | `MeshFix-Studio-<version>-windows-x64-setup.exe` |
| macOS, Apple silicon | `MeshFix-Studio-<version>-macos-arm64.dmg` |
| macOS, Intel | `MeshFix-Studio-<version>-macos-x86_64.dmg` |
| Linux x86_64 (glibc 2.35 or newer) | `MeshFix-Studio-<version>-linux-x86_64.AppImage` |

The `.whl` files are the Python packages `meshfix-core` and `foamview`
(for OpenFOAM Studio and for developers). You do not need them for the
program.

## First start

The program has no paid code signature. Thus each system asks one time:

- Windows: SmartScreen shows «Windows protected your PC». Click «More info»,
  then «Run anyway». Windows keeps this warning for each version: a free
  code signing certificate without an application does not exist.
- macOS: the app has an ad-hoc signature, but it is not notarized. macOS
  says that it cannot check the app. Open System Settings > Privacy &
  Security, and click «Open Anyway». On macOS 14 and older, you can also
  right click the app, then «Open».
- Linux: make the AppImage executable, then start it:
  `chmod +x MeshFix-Studio-<version>-linux-x86_64.AppImage`.
- The first start takes about 20 seconds: the program tests the GPUs of
  the computer one time, and then it remembers the result.

## Check the download

Each release has the file `SHA256SUMS.txt`, and GitHub keeps a build
provenance attestation for each installer: a signed record that GitHub
Actions of this repository built the file from the source code of the tag.

1. Compare the SHA256 of the file with its line in `SHA256SUMS.txt`:
   - Windows (PowerShell): `Get-FileHash .\MeshFix-Studio-<version>-windows-x64-setup.exe`
   - macOS: `shasum -a 256 MeshFix-Studio-<version>-macos-arm64.dmg`
   - Linux: `sha256sum -c SHA256SUMS.txt --ignore-missing`
2. Examine the attestation with the GitHub CLI:

       gh attestation verify MeshFix-Studio-<version>-windows-x64-setup.exe --repo bulkaa87-cell/MeshFixStudio

## Known limits

- The program is large (about 107 MB to download on Windows): it contains
  VTK, the fallback renderer of the 3D view. A smaller build comes later.
- The «Windows» repair method works on Windows only. On macOS and Linux it
  is gray in the list.

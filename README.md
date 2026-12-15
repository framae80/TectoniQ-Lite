# TectoniQ-Lite

**A lightweight QGIS plugin for digitizing geological cross-sections.**

TectoniQ-Lite links the image of a geological section to its trace on the map. Horizons and faults drawn on the section are stored both in section space and as georeferenced 3D lines. Lines and dips can also be digitized directly on the map, with elevations read from a DEM.

It is the light companion of [TectoniQ-3D](https://github.com/framae80/TectoniQ-3D): both plugins work on the same workspaces and the same geological database, but TectoniQ-Lite uses only what QGIS already provides. There is nothing else to install.

TectoniQ-Lite is developed at the SismoLab-3D laboratory of INGV (Istituto Nazionale di Geofisica e Vulcanologia). It is **experimental software**.

## Main features

- **Sections**: pick the trace on the map, load the section image and calibrate it in distance and elevation.
- **Geological database**: horizons, stratigraphic units and fault systems (master and secondary faults), each with its own colour. Every line is linked to its object.
- **Digitizing in section**: draw, edit, resample and join lines, with snapping, a metric grid and a measuring tool.
- **Digitizing on the map**: horizon and fault lines, and dips, with elevation from a DEM or a fixed value.
- **Objects tab**: every line and dip listed by object, with one selection shared by the list, the section window and the QGIS map.
- **FaultStudio export**: points of the selected faults as a WGS84 shapefile.
- **Open formats**: GeoPackage and JSON, readable outside the plugin.

## Requirements

QGIS 3. Version 0.4 has been tested on Windows with QGIS 3.40 and 3.44 LTR. QGIS 4 is not supported.

## Installation

1. On this page choose **Code → Download ZIP** and unzip the file.
2. Rename the folder `TectoniQ-Lite-main` to `TectoniQ-Lite`.
3. Copy it into the plugins folder of your QGIS profile. In QGIS, **Settings → User Profiles → Open Active Profile Folder** opens the profile; the plugins are in `python/plugins` (create the folder if it is missing).
4. Restart QGIS and enable **TectoniQ-Lite** in **Plugins → Manage and Install Plugins… → Installed**. The plugin is marked as experimental: if it is not listed, tick **Show also experimental plugins** in the **Settings** page of that window.

To update, replace the folder with the new one and restart QGIS.

## Quick start

1. **Workspace**: press *Set / Open Workspace* and choose an empty folder.
2. **Database**: press *Define Database…* and add your horizons and faults.
3. **Section**: select the layer of the section traces, press *Select Trace on Canvas*, click a trace and press *Add Section to Workspace*.
4. **Calibration**: load the section image, mark its start, its end and two known elevations, and approve.
5. **Digitize**: choose a horizon or a fault, press *Start Digitizing* and draw. Left click adds a vertex, right click finishes the line.
6. **Save**: press *Save Workspace*.

The full guide is the [user manual (PDF)](docs/GeoDigitizerLite_Help.pdf), also opened by the *Help* button in the plugin. It is available as [Markdown](docs/GeoDigitizerLite_Help.md) too.

## Working with TectoniQ-3D

A workspace can be opened alternately with the two plugins. TectoniQ-Lite leaves unchanged what it does not handle, such as GemPy settings, wells, surfaces and 3D views.

- Workspaces made with TectoniQ-Lite 0.1 are converted once, when first opened. A copy of the old configuration is kept. Do not open a converted workspace with version 0.1 again.
- Do not keep the same workspace open in both plugins at the same time.

Developers: see [DATABASE_COMPATIBILITY.md](docs/DATABASE_COMPATIBILITY.md).

## Known limitations

- A section needs an image before it can be digitized. SEG-Y files cannot be loaded.
- Units are defined in the database but are not drawn as polygons.
- Dips are digitized on the map only.

## Licence

Copyright (C) 2026 Francesco E. Maesano (SismoLab-3D, INGV)

TectoniQ-Lite is free software, released under the [GNU General Public License, version 3 (GPL-3.0)](LICENSE). You may use, study, change and redistribute it under the terms of that licence. If you distribute a modified version, it must be released under the same licence with its source code. The software comes with no warranty.

## Contact

Francesco Maesano, INGV: francesco.maesano@ingv.it. Please report problems in the [Issues](https://github.com/framae80/TectoniQ-Lite/issues) page.

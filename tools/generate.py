#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Carl Schwan <carl@carlschwan.eu>
# SPDX-License-Identifier: BSD-2-Clause

"""Generate a KDE color-scheme-aware icon theme from Material Symbols SVGs."""

import argparse
import json
from pathlib import Path
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET


SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)
CONTEXTS = {"actions": "Actions", "places": "Places", "status": "Status",
            "devices": "Devices", "apps": "Applications", "mimetypes": "MimeTypes",
            "categories": "Categories", "emblems": "Emblems",
            "preferences": "Preferences"}
SIZES = {22: 20, 24: 24}
SMALL_ACTIONS = {"open-link", "open-link-symbolic-rtl"}
SMALL_ARROWS = {"arrow-left": "chevron_left", "arrow-right": "chevron_right",
                "arrow-up": "expand_less", "arrow-down": "expand_more"}
MARKER = ".material-symbols-generated"


def tag(name):
    return f"{{{SVG}}}{name}"


def convert_svg(source, size, optical_size, mirror=False, artwork_size=None):
    """Place native artwork on a canvas, with optional scaling or margin cropping."""
    root = ET.parse(source).getroot()
    if root.tag != tag("svg"):
        raise ValueError(f"{source}: expected an SVG document")
    viewbox = root.get("viewBox", f"0 0 {optical_size} {optical_size}")
    box = [float(value) for value in re.split(r"[\s,]+", viewbox.strip())]
    if len(box) != 4 or box[2] != box[3] or box[2] <= 0:
        raise ValueError(f"{source}: expected a square viewBox")
    # Some exports use font units. Normalize those to the native optical size.
    artwork_size = optical_size if artwork_size is None else artwork_size
    scale = artwork_size / box[2]
    padding = (size - artwork_size) / 2
    allowed = {tag(n) for n in ("svg", "g", "path", "rect", "circle", "ellipse",
                                "polygon", "polyline", "line", "title", "desc")}
    for element in root.iter():
        if element.tag not in allowed or "style" in element.attrib:
            raise ValueError(f"{source}: unsupported SVG styling or element {element.tag}")
        element.attrib.pop("color", None)
        for paint in ("fill", "stroke"):
            value = element.get(paint)
            if value is not None and value != "none":
                if value.startswith("url("):
                    raise ValueError(f"{source}: paint servers are unsupported")
                element.set(paint, "currentColor")
        element.set("class", "ColorScheme-Text")
    root.set("width", str(size))
    root.set("height", str(size))
    root.set("viewBox", f"0 0 {size} {size}")
    root.set("fill", root.get("fill", "currentColor"))
    # Qt resolves inherited paint before a child's color-scheme class. Put the
    # paint on each element so currentColor uses that element's CSS color.
    def inherit_paint(element, fill="currentColor", stroke="none"):
        fill = element.get("fill", fill)
        stroke = element.get("stroke", stroke)
        element.set("fill", fill)
        if stroke != "none":
            element.set("stroke", stroke)
        for child in element:
            inherit_paint(child, fill, stroke)

    inherit_paint(root)
    children = list(root)
    for child in children:
        root.remove(child)
    defs = ET.SubElement(root, tag("defs"))
    style = ET.SubElement(defs, tag("style"),
                          {"id": "current-color-scheme", "type": "text/css"})
    style.text = "\n      .ColorScheme-Text { color: #232629; }\n    "
    group = ET.SubElement(root, tag("g"), {
        "transform": (f"translate({padding:g} {padding:g}) scale({scale:.15g}) "
                      f"translate({-box[0]:g} {-box[1]:g})")})
    if mirror:
        reflected = ET.SubElement(group, tag("g"), {
            "transform": f"translate({2 * box[0] + box[2]:g} 0) scale(-1 1)"})
        reflected.extend(children)
    else:
        group.extend(children)
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode") + "\n"


def load_mapping(path):
    mapping = json.loads(path.read_text())
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("Icon mapping must be a nonempty object")
    entries = []
    names = set()
    for category, icons in mapping.items():
        if category not in CONTEXTS or not isinstance(icons, dict) or not icons:
            raise ValueError(f"Invalid or empty icon category: {category}")
        for name, value in icons.items():
            symbol = value.get("symbol") if isinstance(value, dict) else value
            mirror = value.get("mirror", False) if isinstance(value, dict) else False
            filled = value.get("filled", False) if isinstance(value, dict) else False
            if (not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", name)
                    or not isinstance(symbol, str)
                    or not re.fullmatch(r"[a-z0-9_]+", symbol)
                    or not isinstance(mirror, bool)
                    or not isinstance(filled, bool)
                    or (isinstance(value, dict) and set(value) - {"symbol", "mirror", "filled"})):
                raise ValueError(f"Invalid mapping: {name!r}: {value!r}")
            if name in names:
                raise ValueError(f"Duplicate desktop icon name: {name}")
            names.add(name)
            entries.append((category, name, symbol, mirror, filled))
    return sorted(entries)


def icon_sizes(category, name):
    if category == "actions" and name in SMALL_ACTIONS | SMALL_ARROWS.keys():
        return {12: 20, **SIZES}
    return SIZES


def theme_index(directories):
    directories = sorted(directories)
    lines = ["[Icon Theme]", "Name=KDE Material Icons",
             "Comment=Material Symbols with KDE color scheme support",
             "Inherits=breeze,hicolor", "FollowsColorScheme=true",
             "KDE-Extensions=.svg", "Directories=" + ",".join(directories)]
    for directory in directories:
        category, size = directory.split("/")
        lines.extend(["", f"[{directory}]", f"Size={size}",
                      f"Context={CONTEXTS[category]}", "Type=Fixed"])
    return "\n".join(lines) + "\n"


def generate(source, output, mapping_path, family="outlined"):
    source, output = source.resolve(), output.absolute()
    resolved_output = output.resolve()
    if (resolved_output == source or resolved_output in source.parents
            or source in resolved_output.parents):
        raise ValueError("Source and output directories must be separate")
    if output.is_symlink() or (output.exists() and (
            not output.is_dir()
            or (not (output / MARKER).is_file() and any(output.iterdir())))):
        raise ValueError(f"Refusing to replace unrecognized output directory: {output}")
    entries = load_mapping(mapping_path)
    # Validate every required input before touching the previous generated theme.
    converted = {}
    missing = []
    for category, name, symbol, mirror, filled in entries:
        for size, optical in icon_sizes(category, name).items():
            small_arrow = size == 12 and category == "actions" and name in SMALL_ARROWS
            source_symbol = SMALL_ARROWS[name] if small_arrow else symbol
            path = (source / "symbols/web" / source_symbol / f"materialsymbols{family}"
                    / f"{source_symbol}{'_fill1' if filled else ''}_{optical}px.svg")
            if not path.is_file():
                missing.append(str(path))
            else:
                # Keep small chevrons at their native 20px scale and crop four
                # pixels of outer whitespace on each side. Their ink fits the
                # 12px canvas, retaining a visible stroke in form-card delegates.
                # External-link indicators instead scale the full design.
                artwork_size = optical if small_arrow or size != 12 else size
                converted[f"{category}/{size}/{name}.svg"] = convert_svg(
                    path, size, optical, mirror, artwork_size=artwork_size)
    if missing:
        raise ValueError("Missing Material Symbols SVGs (is the clone complete?):\n" + "\n".join(missing))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".material-symbols-", dir=output.parent) as temporary:
        theme = Path(temporary) / "material-symbols"
        theme.mkdir()
        for relative, svg in converted.items():
            target = theme / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(svg)
        # Explicit mappings win over generated aliases, even across categories.
        names = {entry[1] for entry in entries}
        aliases = 0
        for category, name, symbol, mirror, filled in entries:
            if "-symbolic" in name or f"{name}-symbolic" in names:
                continue
            for size in icon_sizes(category, name):
                (theme / category / str(size) / f"{name}-symbolic.svg").symlink_to(f"{name}.svg")
                aliases += 1
        directories = {str(Path(relative).parent) for relative in converted}
        (theme / "index.theme").write_text(theme_index(directories))
        (theme / MARKER).write_text("Generated theme; contents are replaced on regeneration.\n")
        if output.exists():
            shutil.rmtree(output)
        theme.rename(output)
    return len(converted) + aliases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Material Design Icons checkout")
    parser.add_argument("--output", type=Path, default=Path("build/material-symbols"))
    parser.add_argument("--mapping", type=Path,
                        default=Path(__file__).resolve().parents[1] / "icons.json")
    parser.add_argument("--family", choices=("outlined", "rounded", "sharp"), default="outlined")
    args = parser.parse_args()
    try:
        count = generate(args.source, args.output, args.mapping, args.family)
    except (OSError, ValueError, ET.ParseError) as error:
        parser.exit(1, f"Error: {error}\n")
    print(f"Generated {count} SVGs in {args.output}")


if __name__ == "__main__":
    main()

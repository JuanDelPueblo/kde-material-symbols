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
            "preferences": "Applications"}
# Contexts where Breeze Dark uses full-color artwork for plain icon names
# (Dolphin folders/files, Kickoff apps, System Settings modules, large devices).
# Without --breeze-dir, emit only `-symbolic` variants at 16/22/24 so color
# icons stay full-color. With --breeze-dir, `places`, `devices`, and `mimetypes`
# icons that are monochrome at 16/22/24 in Breeze Dark get plain Material
# Symbols at 16/22/24 paired with Breeze Dark's color 32+ SVGs.
SYMBOLIC_ONLY_CONTEXTS = {
    "apps", "categories", "devices", "mimetypes", "places", "preferences",
}
SPLIT_COLOR_CONTEXTS = {
    "places": ("32", "48", "64", "96"),
    "devices": ("64",),
    "mimetypes": ("32", "48", "64"),
}
BREEZE_DIR_SPECS = {
    "places/32": ("Fixed", None, None),
    "places/48": ("Fixed", None, None),
    "places/64": ("Fixed", None, None),
    "places/96": ("Scalable", "96", "256"),
    "devices/64": ("Scalable", "33", "256"),
    "mimetypes/32": ("Fixed", None, None),
    "mimetypes/48": ("Fixed", None, None),
    "mimetypes/64": ("Scalable", "64", "256"),
}
# Status icons that Breeze Dark renders in full color at 32px+ (dialogs, weather,
# security shields, update badges). Keep them symbolic-only as well.
SYMBOLIC_ONLY_STATUS = {
    "dialog-error", "dialog-information", "dialog-password", "dialog-positive",
    "dialog-question", "dialog-warning", "image-missing", "security-high",
    "security-low", "security-medium", "system-software-update", "unknown",
}
SYMBOLIC_ONLY_STATUS_PREFIXES = ("software-updates-", "weather-")
# Short action names that would otherwise hijack hyphenated Breeze Dark color
# icons via KIconLoader's prefix fallback (e.g. `user` hijacks `user-home`,
# `user-desktop`, and `user-trash`).
SYMBOLIC_ONLY_ACTIONS = {"user"}
SIZES = {16: 20, 22: 20, 24: 24, 48: 48}
SYMBOLIC_SIZES = {16: 20, 22: 20, 24: 24}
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
    style.text = "\n      .ColorScheme-Text { color: #fcfcfc; }\n    "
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
            if (not re.fullmatch(r"[a-z0-9][a-z0-9_.+-]*", name)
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


def is_symbolic_only(category, name):
    if category in SYMBOLIC_ONLY_CONTEXTS:
        return True
    if category == "actions" and name in SYMBOLIC_ONLY_ACTIONS:
        return True
    if category == "status" and (
        name in SYMBOLIC_ONLY_STATUS
        or name.startswith(SYMBOLIC_ONLY_STATUS_PREFIXES)
    ):
        return True
    return False


def icon_sizes(category, name):
    if is_symbolic_only(category, name):
        return SYMBOLIC_SIZES
    if category == "actions" and name in SMALL_ACTIONS | SMALL_ARROWS.keys():
        return {12: 20, **SIZES}
    return SIZES


def symbol_filename(symbol, optical, weight=300, grad=0, filled=False):
    """Build the upstream Material Symbols SVG filename for the requested axes."""
    modifiers = []
    if weight != 400:
        modifiers.append(f"wght{weight}")
    if grad < 0:
        modifiers.append(f"gradN{abs(grad)}")
    elif grad > 0:
        modifiers.append(f"grad{grad}")
    if filled:
        modifiers.append("fill1")
    suffix = f"_{''.join(modifiers)}" if modifiers else ""
    return f"{symbol}{suffix}_{optical}px.svg"


def is_monochrome_svg(path: Path) -> bool:
    """Return True when a Breeze Dark SVG uses monochrome currentColor/grayscale."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    body = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.S)
    if "<linearGradient" in body or "<radialGradient" in body:
        return False
    for hex_color in re.findall(r"#[0-9a-fA-F]{6}", body):
        r = int(hex_color[1:3], 16)
        g = int(hex_color[3:5], 16)
        b = int(hex_color[5:7], 16)
        if max(r, g, b) - min(r, g, b) > 15:
            return False
    return "ColorScheme-Text" in text or "currentColor" in text


def breeze_split_color_sources(breeze_dir: Path, category: str, name: str):
    """Return {size: svg_path} for Breeze Dark color 32+ SVGs when 16/22/24 is monochrome."""
    if category not in SPLIT_COLOR_CONTEXTS:
        return None
    small_paths = [breeze_dir / category / s / f"{name}.svg" for s in ("16", "22", "24")]
    small_paths = [p for p in small_paths if p.is_file()]
    if not small_paths or not all(is_monochrome_svg(p) for p in small_paths):
        return None
    large_sources = {}
    for size in SPLIT_COLOR_CONTEXTS[category]:
        candidate = breeze_dir / category / size / f"{name}.svg"
        if candidate.is_file():
            large_sources[size] = candidate
    return large_sources or None


def theme_index(directories, scaled_directories=()):
    directories = sorted(directories)
    scaled_directories = sorted(scaled_directories)
    lines = ["[Icon Theme]", "Name=KDE Material Icons",
             "Comment=Material Symbols with KDE color scheme support",
             "Inherits=breeze-dark,hicolor", "FollowsColorScheme=true",
             "KDE-Extensions=.svg", "Directories=" + ",".join(directories)]
    if scaled_directories:
        lines.append("ScaledDirectories=" + ",".join(scaled_directories))
    for directory in directories:
        category, size = directory.split("/")
        lines.extend(["", f"[{directory}]", f"Size={size}",
                      f"Context={CONTEXTS[category]}"])
        if directory in BREEZE_DIR_SPECS:
            dir_type, min_size, max_size = BREEZE_DIR_SPECS[directory]
            lines.append(f"Type={dir_type}")
            if min_size is not None:
                lines.append(f"MinSize={min_size}")
            if max_size is not None:
                lines.append(f"MaxSize={max_size}")
        elif size == "48":
            lines.extend(["Type=Scalable", "MinSize=25", "MaxSize=512"])
        else:
            lines.append("Type=Fixed")
    for directory in scaled_directories:
        category, size_scale = directory.split("/")
        base_size, scale_str = size_scale.split("@")
        scale = scale_str.rstrip("x")
        lines.extend(["", f"[{directory}]", f"Size={base_size}",
                      f"Scale={scale}", f"Context={CONTEXTS[category]}",
                      "Type=Fixed"])
    return "\n".join(lines) + "\n"


def generate(source, output, mapping_path, family="rounded", weight=300, grad=0, fill=0,
             breeze_dir=None):
    source, output = source.resolve(), output.absolute()
    resolved_output = output.resolve()
    if (resolved_output == source or resolved_output in source.parents
            or source in resolved_output.parents):
        raise ValueError("Source and output directories must be separate")
    if output.is_symlink() or (output.exists() and (
            not output.is_dir()
            or (not (output / MARKER).is_file() and any(output.iterdir())))):
        raise ValueError(f"Refusing to replace unrecognized output directory: {output}")
    if breeze_dir is not None:
        breeze_dir = breeze_dir.resolve()
        if not breeze_dir.is_dir():
            raise ValueError(f"Breeze Dark directory not found: {breeze_dir}")
    entries = load_mapping(mapping_path)
    # Validate every required input before touching the previous generated theme.
    converted = {}
    breeze_copies = {}
    split_plain_entries = set()
    missing = []
    names = {entry[1] for entry in entries}
    for category, name, symbol, mirror, filled in entries:
        large_sources = (
            breeze_split_color_sources(breeze_dir, category, name)
            if breeze_dir is not None and "-symbolic" not in name
            else None
        )
        if large_sources:
            split_plain_entries.add((category, name))
            for lsize, lpath in large_sources.items():
                breeze_copies[f"{category}/{lsize}/{name}.svg"] = lpath
            symbolic_only = False
        else:
            symbolic_only = is_symbolic_only(category, name)
        if symbolic_only and "-symbolic" not in name and f"{name}-symbolic" in names:
            continue
        out_name = (
            f"{name}-symbolic"
            if symbolic_only and "-symbolic" not in name
            else name
        )
        for size, optical in icon_sizes(category, name).items():
            small_arrow = size == 12 and category == "actions" and name in SMALL_ARROWS
            source_symbol = SMALL_ARROWS[name] if small_arrow else symbol
            path = (source / "symbols/web" / source_symbol / f"materialsymbols{family}"
                    / symbol_filename(source_symbol, optical, weight=weight,
                                      grad=grad, filled=bool(fill) or filled))
            if not path.is_file():
                missing.append(str(path))
            else:
                # Keep small chevrons at their native 20px scale and crop four
                # pixels of outer whitespace on each side. Their ink fits the
                # 12px canvas, retaining a visible stroke in form-card delegates.
                # External-link indicators and 16px icons instead scale the full
                # 20px design cleanly to the target canvas.
                if size == 16 or (size == 12 and not small_arrow):
                    artwork_size = size
                else:
                    artwork_size = optical
                converted[f"{category}/{size}/{out_name}.svg"] = convert_svg(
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
        for relative, src_path in breeze_copies.items():
            target = theme / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_path.resolve(), target)
            target.chmod(0o644)
        # Explicit mappings win over generated aliases, even across categories.
        aliases = 0
        for category, name, symbol, mirror, filled in entries:
            is_split = (category, name) in split_plain_entries
            if (not is_split and is_symbolic_only(category, name)) or "-symbolic" in name or f"{name}-symbolic" in names:
                continue
            for size in icon_sizes(category, name):
                (theme / category / str(size) / f"{name}-symbolic.svg").symlink_to(f"{name}.svg")
                aliases += 1
        directories = {str(Path(relative).parent) for relative in converted} | {
            str(Path(relative).parent) for relative in breeze_copies
        }
        # Mirror Breeze Dark's @2x/@3x symlinks so HiDPI/fractional-scaled displays
        # pick crisp 16/22/24 monochrome icons instead of jumping up to color 32+.
        scaled_directories = set()
        for directory in sorted(directories):
            category, size = directory.split("/")
            if size in ("16", "22", "24"):
                for scale in (2, 3):
                    link_dir = theme / category / f"{size}@{scale}x"
                    link_dir.symlink_to(size)
                    scaled_directories.add(f"{category}/{size}@{scale}x")
        (theme / "index.theme").write_text(theme_index(directories, scaled_directories))
        (theme / MARKER).write_text("Generated theme; contents are replaced on regeneration.\n")
        if output.exists():
            shutil.rmtree(output)
        theme.rename(output)
    return len(converted) + len(breeze_copies) + aliases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Material Design Icons checkout")
    parser.add_argument("--output", type=Path, default=Path("build/material-symbols"))
    parser.add_argument("--mapping", type=Path,
                        default=Path(__file__).resolve().parents[1] / "icons.json")
    parser.add_argument("--family", choices=("outlined", "rounded", "sharp"), default="rounded")
    parser.add_argument("--weight", type=int,
                        choices=(100, 200, 300, 400, 500, 600, 700), default=300)
    parser.add_argument("--grad", type=int, choices=(-25, 0, 200), default=0)
    parser.add_argument("--fill", type=int, choices=(0, 1), default=0)
    parser.add_argument("--breeze-dir", type=Path, default=None,
                        help="Breeze Dark icon theme directory for copying color 32+ icons")
    args = parser.parse_args()
    try:
        count = generate(args.source, args.output, args.mapping, args.family,
                         args.weight, args.grad, args.fill, args.breeze_dir)
    except (OSError, ValueError, ET.ParseError) as error:
        parser.exit(1, f"Error: {error}\n")
    print(f"Generated {count} SVGs in {args.output}")


if __name__ == "__main__":
    main()

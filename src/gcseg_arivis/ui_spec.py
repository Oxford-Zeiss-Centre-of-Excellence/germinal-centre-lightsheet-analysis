"""Maps a gcseg Method's declarative spec to arivis Python Segmenter UI parameters.

Pure Python (no arivis import) so the generator, the bridge and the tests share one definition.
Convention (arivis has no native grouping): channels first, then basic params, then advanced
params prefixed `adv_` with "[Advanced]" in the hover text.
"""
from collections import namedtuple

from gcseg import FRAMEWORK_PARAMS, get_method

UiParam = namedtuple("UiParam", "ui_name kind target default min max description")
# kind: 'role' | 'method' | 'frame' | 'config' (str) | 'studio' (bool); target: role / parameter name


def _ident(label):
    """Human label -> valid Python identifier in readable style: 'Seed threshold' -> 'Seed_threshold'.
    (arivis calls main(Name = value, ...) by keyword, so UI names MUST be identifiers.)"""
    out = "".join(c if c.isalnum() else "_" for c in label.strip()).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    assert out and out.isidentifier() and out.isascii(), label
    return out


def _describe(hint, text, advanced):
    # ASCII only and no quotes/backslashes: arivis prints descriptions into hand-built JSON on stdout
    if advanced:
        hint = "[ADVANCED | " + hint[1:]
    s = "%s %s" % (hint, text)
    assert s.isascii() and '"' not in s and "\\" not in s, s
    return s


def _with_unit(label, unit):
    """Physical units go into the visible name (ZEISS style: Diameter_in_um) -> 'Min volume' + 'um3' = Min_volume_um3."""
    return label + " " + unit if unit in ("um", "um3") else label


STUDIO_UI = True     # arivis panel = channels + config file + studio switch + GPU; method params live in the YAML


def ui_params(method_name, full=False):
    """UI parameters of the generated script. Default (studio mode): channels, Config_file (str), Open_GC_Studio
    (bool), Advanced_Use_GPU. `full=True`: every method/framework parameter as its own control (legacy)."""
    m = get_method(method_name)
    if STUDIO_UI and not full:
        out = []
        for r in m.roles:
            hint = "[channel number, 1-based | default %d]" % r.default_channel
            out.append(UiParam(_ident(r.label or r.name + " channel"), "role", r.name, r.default_channel, 1, 8,
                               _describe(hint, r.description, False)))
        out.append(UiParam("Config_file", "config", "config", "", None, None,
                           "[YAML path | empty = auto] Per-data parameters (data/<sample>/<sample>.gcseg.yaml). Empty: "
                           "found automatically from the data fingerprint. All method parameters live in this file."))
        out.append(UiParam("Open_GC_Studio", "studio", "studio", False, None, None,
                           "[check box] Open GC Studio before the run: edit parameters with a quick preview on this "
                           "data; values auto-save to the YAML. Run continues when you press Run."))
        gpu = next(p for p in FRAMEWORK_PARAMS if p.name == "use_gpu")
        out.append(UiParam("Advanced_Use_GPU", "frame", "use_gpu", gpu.default, gpu.min, gpu.max,
                           _describe(gpu.hint(), gpu.description, True)))
        return out
    out = []
    for r in m.roles:
        hint = "[channel number, 1-based | default %d]" % r.default_channel
        out.append(UiParam(_ident(r.label or r.name + " channel"), "role", r.name, r.default_channel, 1, 8,
                           _describe(hint, r.description, False)))
    basic = [p for p in m.params if not p.advanced]
    adv = [p for p in m.params if p.advanced]
    for p in basic:
        out.append(UiParam(_ident(_with_unit(p.label or p.name, p.unit)), "method", p.name, p.default, p.min, p.max,
                           _describe(p.hint(), p.description, False)))
    for p in adv:
        out.append(UiParam("Advanced_" + _ident(_with_unit(p.label or p.name, p.unit)), "method", p.name, p.default, p.min, p.max,
                           _describe(p.hint(), p.description, True)))
    for p in FRAMEWORK_PARAMS:
        out.append(UiParam("Advanced_" + _ident(_with_unit(p.label or p.name, p.unit)), "frame", p.name, p.default, p.min, p.max,
                           _describe(p.hint(), p.description, True)))
    names = [u.ui_name for u in out]
    assert len(names) == len(set(names)), "duplicate UI names: %s" % names
    return out


def split_ui_values(method_name, ui_values, full=False):
    """{ui_name: value} -> (channels {role: 0-based idx}, method params, framework params, extras{config, studio})."""
    channels, mp, fw, extra = {}, {}, {}, {"config": "", "studio": False}
    for u in ui_params(method_name, full):
        v = ui_values.get(u.ui_name, u.default)
        if u.kind == "role":
            channels[u.target] = int(v) - 1
        elif u.kind == "method":
            mp[u.target] = v
        elif u.kind == "frame":
            fw[u.target] = v
        elif u.kind == "config":
            extra["config"] = str(v or "").strip()
        elif u.kind == "studio":
            extra["studio"] = bool(v) and str(v).lower() not in ("0", "false")
    return channels, mp, fw, extra

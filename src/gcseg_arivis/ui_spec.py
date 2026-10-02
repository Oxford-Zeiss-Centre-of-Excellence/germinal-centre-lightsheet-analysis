"""Maps a gcseg Method's declarative spec to arivis Python Segmenter UI parameters.

Pure Python (no arivis import) so the generator, the bridge and the tests share one definition.
Convention (arivis has no native grouping): channels first, then basic params, then advanced
params prefixed `adv_` with "[Advanced]" in the hover text.
"""
from collections import namedtuple

from gcseg import FRAMEWORK_PARAMS, get_method

UiParam = namedtuple("UiParam", "ui_name kind target default min max description")
# kind: 'role' | 'method' | 'frame'; target: role / parameter name (without adv_ prefix)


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


def ui_params(method_name):
    m = get_method(method_name)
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


def split_ui_values(method_name, ui_values):
    """{ui_name: value} -> (channels {role: 0-based idx}, method params, framework params)."""
    channels, mp, fw = {}, {}, {}
    for u in ui_params(method_name):
        v = ui_values.get(u.ui_name, u.default)
        if u.kind == "role":
            channels[u.target] = int(v) - 1
        elif u.kind == "method":
            mp[u.target] = v
        else:
            fw[u.target] = v
    return channels, mp, fw

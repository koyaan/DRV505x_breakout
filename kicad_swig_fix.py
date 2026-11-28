"""
Work around a pcbnew/SWIG incompatibility seen with KiCad 10 on Python 3.14:

    AttributeError: 'SwigPyIterator' object has no attribute 'next'

Newer SWIG versions no longer give SwigPyIterator a Python-2 style .next(),
but KiCad's hand-written iterator helpers (board.GetDrawings(),
GetTracks(), GetFootprints(), Zones(), ...) still call it. This module
restores .next() as an alias for __next__.

It is loaded at interpreter start-up via kicad_swig_fix.pth in the venv's
site-packages (the Makefile installs both), and patches pcbnew lazily the
moment something imports it, so KiKit and split_gap.py are both covered and
Python start-up stays fast when pcbnew is never imported.
"""
import sys


def patch(module):
    it = getattr(module, "SwigPyIterator", None)
    if it is None or hasattr(it, "next") or not hasattr(it, "__next__"):
        return
    try:
        it.next = it.__next__
    except (AttributeError, TypeError):
        print("kicad_swig_fix: could not patch SwigPyIterator.next",
              file=sys.stderr)


class _PcbnewHook:
    """Meta path finder that patches pcbnew right after it is executed."""

    def find_spec(self, name, path=None, target=None):
        if name != "pcbnew":
            return None
        for finder in sys.meta_path:
            if finder is self or not hasattr(finder, "find_spec"):
                continue
            spec = finder.find_spec(name, path, target)
            if spec is not None:
                break
        else:
            return None

        loader = spec.loader
        original = loader.exec_module

        def exec_module(module):
            original(module)
            patch(module)

        loader.exec_module = exec_module
        return spec


def install():
    if "pcbnew" in sys.modules:
        patch(sys.modules["pcbnew"])
    elif not any(isinstance(f, _PcbnewHook) for f in sys.meta_path):
        sys.meta_path.insert(0, _PcbnewHook())


install()

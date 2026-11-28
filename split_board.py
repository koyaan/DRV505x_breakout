#!/usr/bin/env python3
"""
Cut a KiCad board into a left and a right board along a vertical line.

Assumes nothing crosses the split line: every footprint, track, via, zone and
graphic belongs entirely to one half. Each item goes to the half that holds
the centre of its bounding box. The outer Edge.Cuts outline is replaced by
each half's rectangle, drawn as four lines. Internal cutouts stay with their
half. Items keep their original coordinates; the input is never modified.

Makes one half per run: some KiCad builds return an unusable object when
LoadBoard() is called a second time in the same process.

Usage (with a Python where `import pcbnew` works):
  python3 split_board.py [--split-x MM] IN.kicad_pcb left|right OUT.kicad_pcb
"""
import argparse
import os
import shutil
import sys

import pcbnew

# Newer SWIG builds drop SwigPyIterator.next(), which KiCad's GetDrawings(),
# GetTracks() etc. still call. Restore it (no-op where it already exists).
if not hasattr(pcbnew.SwigPyIterator, "next"):
    pcbnew.SwigPyIterator.next = pcbnew.SwigPyIterator.__next__

TOL = pcbnew.FromMM(0.01)


def outline(board):
    """Board extents (without line width), outer outline items, line width."""
    edges = [d for d in board.GetDrawings() if d.GetLayer() == pcbnew.Edge_Cuts]
    if not edges:
        raise SystemExit("error: no Edge.Cuts outline found")
    boxes = []
    for e in edges:
        bb, hw = e.GetBoundingBox(), e.GetWidth() // 2
        boxes.append((bb.GetLeft() + hw, bb.GetTop() + hw,
                      bb.GetRight() - hw, bb.GetBottom() - hw))
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[2] for b in boxes)
    y1 = max(b[3] for b in boxes)
    outer = [e for e, b in zip(edges, boxes)
             if abs(b[0] - x0) <= TOL or abs(b[1] - y0) <= TOL
             or abs(b[2] - x1) <= TOL or abs(b[3] - y1) <= TOL]
    width = outer[0].GetWidth() or pcbnew.FromMM(0.1)
    return (x0, y0, x1, y1), outer, width


def make_half(path_in, path_out, side, split_mm):
    board = pcbnew.LoadBoard(path_in)
    (x0, y0, x1, y1), outer, width = outline(board)
    split = pcbnew.FromMM(split_mm) if split_mm is not None else (x0 + x1) // 2
    if not x0 < split < x1:
        raise SystemExit(f"error: split x {pcbnew.ToMM(split):.3f} mm is outside the board")

    # remove the outer outline, then everything belonging to the other half
    for e in outer:
        board.Remove(e)
    def other_half(item):
        is_left = item.GetBoundingBox().GetCenter().x <= split
        return is_left != (side == "left")

    for item in (list(board.GetFootprints()) + list(board.GetTracks())
                 + list(board.GetDrawings()) + list(board.Zones())):
        if other_half(item):
            board.Remove(item)

    # new outline: this half's rectangle as four lines
    hx0, hx1 = (x0, split) if side == "left" else (split, x1)
    corners = [(hx0, y0), (hx1, y0), (hx1, y1), (hx0, y1)]
    for (sx, sy), (ex, ey) in zip(corners, corners[1:] + corners[:1]):
        line = pcbnew.PCB_SHAPE(board)
        line.SetShape(pcbnew.SHAPE_T_SEGMENT)
        line.SetLayer(pcbnew.Edge_Cuts)
        line.SetStart(pcbnew.VECTOR2I(sx, sy))
        line.SetEnd(pcbnew.VECTOR2I(ex, ey))
        line.SetWidth(width)
        board.Add(line)

    os.makedirs(os.path.dirname(os.path.abspath(path_out)), exist_ok=True)
    pcbnew.SaveBoard(path_out, board)

    # keep net classes / design rules
    pro_in = os.path.splitext(path_in)[0] + ".kicad_pro"
    if os.path.exists(pro_in):
        shutil.copyfile(pro_in, os.path.splitext(path_out)[0] + ".kicad_pro")

    mm = pcbnew.ToMM
    print(f"{side:5}  {mm(hx1 - hx0):.2f} x {mm(y1 - y0):.2f} mm, "
          f"{len(board.GetFootprints())} footprints -> {path_out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("side", choices=["left", "right"])
    ap.add_argument("output")
    ap.add_argument("--split-x", type=float, default=None,
                    help="x of the split line in mm (default: middle of the board)")
    args = ap.parse_args()

    if os.path.abspath(args.input) == os.path.abspath(args.output):
        raise SystemExit("error: output must differ from the input")
    make_half(args.input, args.output, args.side, args.split_x)

    # Exit without Python's normal teardown: on some KiCad builds the SWIG
    # bindings segfault while freeing board objects at shutdown, after the
    # file has already been saved.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    main()

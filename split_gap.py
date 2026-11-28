#!/usr/bin/env python3
"""
Insert a gap into a KiCad board along a vertical split line and redraw
Edge.Cuts as two separate rectangular outlines, ready for `kikit separate`.

Everything right of the split line moves right by GAP:
  - footprints (by anchor), vias, text, graphics, dimensions
  - tracks and graphic lines that cross the split are cut in two, so each
    half keeps a stub up to its edge
  - zones that cross the split are cut into a left and a right zone
  - the outer Edge.Cuts outline is deleted and replaced by two rectangles;
    internal cutouts are kept and moved with their half

The input board is never modified. Also writes a small make include file
with the final outline coordinates, so the Makefile needs no manual X0/Y0.

Usage (run with the Python that ships with KiCad, i.e. where `import pcbnew`
works):
  python3 split_gap.py [--gap MM] [--split-x MM] IN.kicad_pcb OUT.kicad_pcb GEOM.mk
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

TOL_MM = 0.01
warnings = []


def mm(v):
    return pcbnew.ToMM(v)


def iu(v):
    return pcbnew.FromMM(v)


def V(x, y):
    return pcbnew.VECTOR2I(int(round(x)), int(round(y)))


def warn(msg):
    warnings.append(msg)


def where(item):
    p = item.GetPosition()
    try:
        name = item.GetReference()
    except AttributeError:
        name = item.GetClass()
    return f"{name} at ({mm(p.x):.2f}, {mm(p.y):.2f}) mm"


def uuid(item):
    return item.m_Uuid.AsString()


def geom_bbox(shape):
    """Bounding box of a shape's geometry, without its line width."""
    bb = shape.GetBoundingBox()
    hw = shape.GetWidth() // 2
    return (bb.GetLeft() + hw, bb.GetTop() + hw,
            bb.GetRight() - hw, bb.GetBottom() - hw)


def duplicate(item):
    try:
        new = item.Duplicate()
    except TypeError:          # newer KiCad: Duplicate(addToParentGroup)
        new = item.Duplicate(False)
    if hasattr(new, "Cast"):
        new = new.Cast()
    return new


def cut_point(s, e, split):
    """Point where segment s-e crosses x = split."""
    t = (split - s.x) / (e.x - s.x)
    return split, s.y + (e.y - s.y) * t


def split_segment(item, split, dx, make_new):
    """Cut a straight segment crossing the split; move the right part by dx."""
    s, e = item.GetStart(), item.GetEnd()
    left, right = (s, e) if s.x <= split else (e, s)
    cx, cy = cut_point(left, right, split)
    item.SetStart(left)
    item.SetEnd(V(cx, cy))
    new = make_new(item)
    new.SetStart(V(cx + dx, cy))
    new.SetEnd(V(right.x + dx, right.y))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("geom", help="make include file to write")
    ap.add_argument("--gap", type=float, default=2.0, help="gap in mm (default 2)")
    ap.add_argument("--split-x", type=float, default=None,
                    help="x of the split line in mm (default: middle of the board)")
    ap.add_argument("--no-fill", action="store_true", help="skip zone refill")
    args = ap.parse_args()

    if os.path.abspath(args.input) == os.path.abspath(args.output):
        sys.exit("error: output must differ from input")
    if args.gap <= 0:
        sys.exit("error: --gap must be > 0")

    board = pcbnew.LoadBoard(args.input)
    dx = iu(args.gap)

    # ---- find the outer outline on Edge.Cuts ---------------------------------
    edges = [d for d in board.GetDrawings()
             if d.GetLayer() == pcbnew.Edge_Cuts and d.GetClass() == "PCB_SHAPE"]
    if not edges:
        sys.exit("error: no Edge.Cuts outline found")

    boxes = {uuid(e): geom_bbox(e) for e in edges}
    x0 = min(b[0] for b in boxes.values())
    y0 = min(b[1] for b in boxes.values())
    x1 = max(b[2] for b in boxes.values())
    y1 = max(b[3] for b in boxes.values())
    tol = iu(TOL_MM)

    def on_outer(b):
        return (abs(b[0] - x0) <= tol or abs(b[1] - y0) <= tol or
                abs(b[2] - x1) <= tol or abs(b[3] - y1) <= tol)

    outer = {u for u, b in boxes.items() if on_outer(b)}
    edge_width = next(e.GetWidth() for e in edges if uuid(e) in outer) or iu(0.1)

    split = iu(args.split_x) if args.split_x is not None else (x0 + x1) // 2
    if not (x0 + tol < split < x1 - tol):
        sys.exit(f"error: split x {mm(split):.3f} mm is outside the board "
                 f"({mm(x0):.3f} .. {mm(x1):.3f} mm)")

    # ---- footprints ----------------------------------------------------------
    for fp in board.GetFootprints():
        pads_x = [p.GetPosition().x for p in fp.Pads()]
        if pads_x and min(pads_x) <= split < max(pads_x):
            warn(f"footprint straddles the split: {where(fp)}")
        if fp.GetPosition().x > split:
            fp.Move(V(dx, 0))

    # ---- tracks, arcs, vias --------------------------------------------------
    def new_track(old):
        t = pcbnew.PCB_TRACK(board)
        t.SetLayer(old.GetLayer())
        t.SetWidth(old.GetWidth())
        t.SetNetCode(old.GetNetCode())
        board.Add(t)
        return t

    for t in list(board.GetTracks()):
        cls = t.GetClass()
        if cls == "PCB_VIA":
            if t.GetPosition().x > split:
                t.Move(V(dx, 0))
            continue
        sr, er = t.GetStart().x > split, t.GetEnd().x > split
        if sr and er:
            t.Move(V(dx, 0))
        elif sr != er:
            if cls == "PCB_ARC":
                warn(f"arc track crosses the split, moved whole: {where(t)}")
                if t.GetMid().x > split:
                    t.Move(V(dx, 0))
            else:
                split_segment(t, split, dx, new_track)

    # ---- drawings (graphics, text, dimensions, internal cutouts) -------------
    def new_line(old):
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(old.GetLayer())
        s.SetWidth(old.GetWidth())
        board.Add(s)
        return s

    for d in list(board.GetDrawings()):
        if uuid(d) in outer:
            board.Remove(d)
            continue
        if d.GetClass() == "PCB_SHAPE" and d.GetShape() == pcbnew.SHAPE_T_SEGMENT:
            sr, er = d.GetStart().x > split, d.GetEnd().x > split
            if sr and er:
                d.Move(V(dx, 0))
            elif sr != er:
                if d.GetLayer() == pcbnew.Edge_Cuts:
                    warn(f"internal Edge.Cuts line crosses the split: {where(d)}")
                split_segment(d, split, dx, new_line)
            continue
        bb = d.GetBoundingBox()
        if bb.GetLeft() > split:
            d.Move(V(dx, 0))
        elif bb.GetRight() > split:
            layer = board.GetLayerName(d.GetLayer())
            warn(f"{d.GetClass()} on {layer} crosses the split: {where(d)}")
            if bb.GetCenter().x > split:
                d.Move(V(dx, 0))

    # ---- zones ---------------------------------------------------------------
    for z in list(board.Zones()):
        bb = z.GetBoundingBox()
        if bb.GetLeft() > split:
            z.Move(V(dx, 0))
        elif bb.GetRight() > split:
            right = duplicate(z)
            for i in range(z.GetNumCorners()):
                p = z.GetCornerPosition(i)
                z.SetCornerPosition(i, V(min(p.x, split), p.y))
                right.SetCornerPosition(i, V(max(p.x, split) + dx, p.y))
            board.Add(right)

    # ---- new outline: two rectangles, each drawn as four lines ---------------
    # (plain segments rather than a rectangle shape: KiKit's `separate` does
    # not pick up rectangle shapes from KiCad 10 boards)
    rx0, rx1 = split + dx, x1 + dx
    for (ax, ay, bx, by) in ((x0, y0, split, y1), (rx0, y0, rx1, y1)):
        corners = [(ax, ay), (bx, ay), (bx, by), (ax, by)]
        for (sx, sy), (ex, ey) in zip(corners, corners[1:] + corners[:1]):
            s = pcbnew.PCB_SHAPE(board)
            s.SetShape(pcbnew.SHAPE_T_SEGMENT)
            s.SetLayer(pcbnew.Edge_Cuts)
            s.SetStart(V(sx, sy))
            s.SetEnd(V(ex, ey))
            s.SetWidth(edge_width)
            board.Add(s)

    # ---- refill and save -----------------------------------------------------
    if not args.no_fill and board.Zones():
        board.BuildConnectivity()
        pcbnew.ZONE_FILLER(board).Fill(board.Zones())

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    pcbnew.SaveBoard(args.output, board)

    # keep net classes / design rules: copy the project file alongside
    pro_in = os.path.splitext(args.input)[0] + ".kicad_pro"
    if os.path.exists(pro_in):
        shutil.copyfile(pro_in, os.path.splitext(args.output)[0] + ".kicad_pro")

    with open(args.geom, "w") as f:
        f.write(f"# generated by split_gap.py from {args.input} - do not edit\n")
        f.write(f"LX0 := {mm(x0):.4f}\nLX1 := {mm(split):.4f}\n")
        f.write(f"RX0 := {mm(rx0):.4f}\nRX1 := {mm(rx1):.4f}\n")
        f.write(f"Y0 := {mm(y0):.4f}\nY1 := {mm(y1):.4f}\n")
        f.write(f"GEOM_GAP := {args.gap:g}\n")

    print(f"board  {mm(x0):.2f},{mm(y0):.2f} .. {mm(x1):.2f},{mm(y1):.2f} mm, "
          f"split at x = {mm(split):.2f} mm, gap {args.gap:g} mm")
    print(f"left   {mm(x0):.2f} .. {mm(split):.2f} mm "
          f"({mm(split - x0):.2f} x {mm(y1 - y0):.2f})")
    print(f"right  {mm(rx0):.2f} .. {mm(rx1):.2f} mm "
          f"({mm(x1 - split):.2f} x {mm(y1 - y0):.2f})")
    print(f"wrote  {args.output}, {args.geom}")
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()

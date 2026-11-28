# -----------------------------------------------------------------------------
# Split a KiCad board in half and build JLCPCB fab output for each half.
#
# Draw the master board as ONE outline (e.g. 50 x 25 mm). The build then:
#   1. split_board.py: cuts it at the split line   -> out/{left,right}/board.kicad_pcb
#   2. kikit fab jlcpcb: gerbers, BOM, CPL          -> out/{left,right}/fab/
#
#   +-----------------------+        +-----------+  +-----------+
#   |          :            |  --->  |   LEFT    |  |   RIGHT   |
#   |          : split      |        |  25 x 25  |  |  25 x 25  |
#   +-----------------------+        +-----------+  +-----------+
#
# Your master board is never modified. Coordinates are read from the board,
# so there is nothing to measure by hand.
#
# Usage:
#   make               build both halves
#   make left | right  build one half
#   make split         only cut the boards, to inspect them in KiCad
#   make drc           DRC on both split boards (needs kicad-cli)
#   make check         verify the venv can import pcbnew and run kikit
#   make clean
#
# Override on the command line, e.g.  make BOARD=foo.kicad_pcb SPLIT_X=120
#
# Requirements: KiCad 10, uv, and a venv in .venv that
#   - can see KiCad's pcbnew module (created with --system-site-packages from
#     the Python KiCad uses), and
#   - has KiKit >= 1.8.0 installed.
# One-time setup, if the venv doesn't qualify yet:
#   Linux:   uv venv --system-site-packages --python /usr/bin/python3 .venv
#   Windows: uv venv --system-site-packages --python "C:/Program Files/KiCad/10.0/bin/python.exe" .venv
#   then:    uv pip install --python .venv "kikit>=1.8.0"
# -----------------------------------------------------------------------------

# Master board file (single outline). Default: the .kicad_pcb in this folder.
BOARD        ?= $(firstword $(wildcard *.kicad_pcb))

# x of the split line in mm. Empty = middle of the board.
SPLIT_X      ?=

# Footprint field holding the JLCPCB/LCSC part number
LCSC_FIELD   ?= LCSC

# Schematic for the BOM (KiKit requires it for assembly output). Default: the
# schematic named like the board. The full schematic is fine: KiKit keeps only
# BOM entries whose footprints are on the board it is exporting.
SCH          ?= $(BOARD:.kicad_pcb=.kicad_sch)

# Extra flags for `kikit fab`. KiKit runs a DRC first and refuses to export on
# errors; nets cut at the split show up as unconnected items. If that blocks
# you and you have checked the boards yourself, use FAB_FLAGS=--no-drc
FAB_FLAGS    ?=

OUT          ?= out
KICAD_CLI    ?= kicad-cli
SPLIT_SCRIPT ?= split_board.py

# Everything Python runs through uv in this venv. --no-project keeps uv from
# syncing or creating environments if a pyproject.toml is around.
UV           ?= uv
VENV         ?= .venv
UV_RUN       := $(UV) run --no-project --python $(VENV)
KIKIT        := $(UV_RUN) kikit
KICAD_PYTHON := $(UV_RUN) python

HALVES := left right
BOARDS := $(foreach h,$(HALVES),$(OUT)/$(h)/board.kicad_pcb)

# ---- SWIG iterator shim -----------------------------------------------------
# Some KiCad 10 builds (newer SWIG, Python 3.14) break board.GetDrawings() and
# friends with "'SwigPyIterator' object has no attribute 'next'". This installs
# kicad_swig_fix.py plus a .pth file into the venv so every pcbnew import there
# (KiKit included) gets patched. Harmless on builds without the bug.
SHIM       := kicad_swig_fix.py
SHIM_STAMP := $(VENV)/.kicad_swig_fix.stamp

$(SHIM_STAMP): $(SHIM)
	@site=$$($(KICAD_PYTHON) -c "import sysconfig; print(sysconfig.get_paths()['purelib'])") \
	  && cp $(SHIM) "$$site/kicad_swig_fix.py" \
	  && echo "import kicad_swig_fix" > "$$site/kicad_swig_fix.pth" \
	  && echo "installed SWIG iterator shim into $$site"
	@touch $@

# ---- targets ----------------------------------------------------------------
.PHONY: all $(HALVES) split drc clean check

all: $(HALVES)

split: $(BOARDS)

left:  $(OUT)/left/fab/.done
right: $(OUT)/right/fab/.done

# step 1: cut the master board, one half per run
$(OUT)/%/board.kicad_pcb: $(BOARD) $(SPLIT_SCRIPT) | $(SHIM_STAMP)
	@test -n "$(BOARD)" || { echo "no .kicad_pcb found; set BOARD=..."; exit 1; }
	$(KICAD_PYTHON) $(SPLIT_SCRIPT) $(if $(SPLIT_X),--split-x $(SPLIT_X)) $(BOARD) $* $@

# step 2: JLCPCB fab output: gerbers.zip, bom.csv, pos.csv
$(OUT)/%/fab/.done: $(OUT)/%/board.kicad_pcb | $(SHIM_STAMP)
	@mkdir -p $(@D)
	@test -f "$(SCH)" || { echo "schematic $(SCH) not found; set SCH=..."; exit 1; }
	$(KIKIT) fab jlcpcb --assembly --field $(LCSC_FIELD) --schematic $(SCH) \
	    $(FAB_FLAGS) $< $(@D)
	@touch $@
	@echo "==> $* half: $(@D)"

# DRC on the split boards (unconnected nets across the cut are expected)
drc: $(BOARDS)
	@for b in $^; do \
	  echo "DRC $$b"; \
	  $(KICAD_CLI) pcb drc --output $${b%.kicad_pcb}-drc.rpt $$b || true; \
	done

check: $(SHIM_STAMP)
	@echo "board: $(BOARD)"
	@$(KICAD_PYTHON) -c "import pcbnew; print('pcbnew', pcbnew.Version())" \
	  || { echo "pcbnew not importable from $(VENV): recreate it with --system-site-packages (see header)"; exit 1; }
	@$(KICAD_PYTHON) -c "import pcbnew; b = pcbnew.BOARD(); b.GetDrawings(); b.GetTracks(); print('iterators ok')" \
	  || { echo "pcbnew iterators broken even with the shim"; exit 1; }
	@$(KICAD_PYTHON) -c "import importlib.metadata as m; print('kikit ', m.version('kikit'))" 2>/dev/null \
	  || { echo "KiKit missing: uv pip install --python $(VENV) 'kikit>=1.8.0'"; exit 1; }

clean:
	rm -rf $(OUT)

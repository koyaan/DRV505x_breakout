# TI DRV_50x breakout board

This project is a simple breakout for linear [TI Hall effect sensors](https://www.ti.com/de-de/product-category/sensors/magnetic/linear-hall-effect) in particular the DRV5055 and DRV5056 in a SOT-23 package.

It is designed in one project then split with kikit into the bottom and top halves.

`make all` to generate left and right, boards and production files.

![Screenshot of the combined PCB](pcb_screen.png)

The 2 halves can then be combined with M2 spacers, the top one fits a [GATERON KS-20 Magnetic White HE Switch](https://www.gateron.com/products/gateron-ks-20-magnetic-white-switch-set)

![Photo of the combined PCBs with a fitted switch](breakout.MACRO_FOCUS.jpg)

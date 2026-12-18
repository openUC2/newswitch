"""optismall: newswitch's optics and its digital twin, apart from it.

newswitch runs a microscope from its description and traces nothing. optismall does the tracing
(optiland): what every combination of swaps does for each detector, what each variable changes, what
each channel is called, written once per design into ``predictions.yml`` beside the description
(`predictions`, ``just predict``). And it pretends to be a microscope (`twin`): it renders what a
detector sees of a simulated sample, drives a virtual UC2 board and moves what nothing wires,
handed to newswitch's composition root as its parts (``just simulate``).

It reads newswitch's description format (`newswitch.instrument.spec`) and speaks its protocols;
newswitch never imports it.
"""

__version__ = "0.1.0"

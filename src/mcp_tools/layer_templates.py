"""
Sets of layers to start a drawing.

Chosen by Jose Manuel Caamaño (pull request #19).
"""

from typing import Dict, List, NamedTuple


class LayerSpec(NamedTuple):
    name: str
    color: str
    lineweight: int  # Hundredths of a millimetre
    description: str


LAYER_TEMPLATES: Dict[str, List[LayerSpec]] = {
    "aeco": [
        LayerSpec("A-MURO-ESTR", "red", 50, "Muros portantes y estructura"),
        LayerSpec("A-TABI-PART", "yellow", 30, "Tabiquería y particiones interiores"),
        LayerSpec("A-CARP-EXTE", "cyan", 18, "Carpintería exterior y vidrios"),
        LayerSpec("A-CARP-INTE", "green", 18, "Carpintería interior y puertas"),
        LayerSpec("A-MOBI-SANI", "gray", 13, "Mobiliario fijo y aparatos sanitarios"),
        LayerSpec("A-COTA-ALIN", "white", 18, "Cotas, niveles y ejes"),
        LayerSpec("A-TEXT-ESTA", "white", 25, "Textos y nombres de estancias"),
        LayerSpec("A-PAVI-TRAM", "light_gray", 9, "Tramas de pavimento y sombreados"),
        LayerSpec("E-INST-ELEC", "magenta", 25, "Electricidad e iluminación"),
        LayerSpec("E-INST-FONT", "blue", 25, "Fontanería, saneamiento y clima"),
    ],
    "aia": [
        LayerSpec("A-WALL-FULL", "red", 50, "Full height structural walls"),
        LayerSpec("A-WALL-PRTN", "yellow", 30, "Interior partitions"),
        LayerSpec("A-DOOR", "green", 18, "Doors and door swings"),
        LayerSpec("A-GLAZ", "cyan", 18, "Windows and curtain walls"),
        LayerSpec("A-FLOR-FIXT", "gray", 13, "Plumbing fixtures and millwork"),
        LayerSpec("A-ANNO-DIMS", "white", 18, "Dimensions"),
        LayerSpec("A-ANNO-TEXT", "white", 25, "Room names, notes and callouts"),
    ],
    "mep": [
        LayerSpec("M-HVAC-DUCT", "cyan", 35, "HVAC ducts and dampers"),
        LayerSpec("P-PLUM-PIPE", "blue", 35, "Plumbing and drainage pipes"),
        LayerSpec("E-POWR-CBLT", "magenta", 35, "Power circuits and cable trays"),
        LayerSpec("F-PROT-EQPM", "red", 35, "Fire sprinklers and alarms"),
    ],
}

LAYER_TEMPLATE_ALIASES = {
    "arquitectura": "aeco",
    "edificacion": "aeco",
    "us": "aia",
    "instalaciones": "mep",
}

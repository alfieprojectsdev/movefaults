"""
Literature fault values, offered as editable starting points for the profile model.

INTERIM (docs/SETTLED.md section 3, 2026-12-23): in use until the team reviews them.
The values, ranges and sources are those of
docs/project_documentation/fault_model_priors.md. Change that page first, then this
table. None of them was fitted to PHIVOLCS velocities, so whatever shows one shows
LABEL beside it.

`read` says how far the source was checked: F full text, A abstract, S a snippet or
another paper's citation, X no source (a global prior, an analogue or an inference).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

LABEL = "literature, not fitted"
READ = {
    "F": "full text read",
    "A": "abstract read",
    "S": "cited elsewhere, original not checked",
    "X": "no direct source: a global prior, an analogue or an inference",
}

# Searches, not literature values. Every segment's depth search covers 10 to 35 km.
DEPTH_SEARCH = "1:40:1"


@dataclass(frozen=True)
class Value:
    """One literature value: a default, its plausible range, and where it came from."""

    default: float
    low: float
    high: float
    source: str
    read: Literal["F", "A", "S", "X"]
    confidence: str


@dataclass(frozen=True)
class Segment:
    key: str
    name: str
    azimuth: Value | None  # profile direction, degrees from north: the strike plus 90
    depth: Value  # locking depth, km
    rate: Value  # far-field rate, mm/yr, left-lateral
    x0_search: str  # km either side of the mapped trace
    expect: str  # what the literature says the profile should look like
    avoid: str  # velocity windows an earthquake biases


_GLOBAL = "Wright et al. 2013, global mean 14 ± 7 km"

SEGMENTS: tuple[Segment, ...] = (
    Segment(
        "leyte-north", "Northern Leyte",
        Value(55, 50, 60, "Fukushima et al. 2019", "F", "High"),
        Value(1, 0, 3, "Dianala et al. 2020, 7 km (5 to 10) on the Tongonan patch; Sharma et al. 2026, 15 to 17 km on some profiles", "F", "High where it creeps, medium at Tongonan"),
        Value(34, 20, 45, "Duquesnoy et al. 1994, as given in Rangin et al. 1999", "F", "Medium"),
        "-3:3:0.5",
        "Mostly creeping to the surface, at 31 to 39 mm/yr (Sharma et al. 2026), so expect the creep model to fit as well as the locked one.",
        "2017-07-06 to at least 2018-06. Don't combine velocities from before 2013 with ones from after 2016.",
    ),
    Segment(
        "leyte-south", "Southern Leyte",
        Value(73, 60, 75, "PHIVOLCS' own profile azimuth; no strike is published", "X", "Low"),
        Value(10, 0, 20, _GLOBAL, "F", "Low"),
        Value(30, 15, 45, "Rangin et al. 1999 to the north, Aurelio 2000 to the south", "F", "Low"),
        "-5:5:0.5",
        "Creeps at about 38 mm/yr (Sharma et al. 2026). Central Leyte, to the north, creeps at only 8 to 23 and holds a deficit down to about 7 km, on two strands about 5 km apart that this model can't separate.",
        "Steps on 2013-10-15, 2017-02-10 and 2017-07-06 at nearby stations.",
    ),
    Segment(
        "masbate", "Masbate",
        Value(50, 40, 60, "Sta. Rita et al. 2024; Besana & Ando 2005", "F", "Medium to high"),
        Value(15, 10, 25, "Sta. Rita et al. 2024 (2003 and 2020 hypocentres at 21 to 22 km)", "F", "Low"),
        Value(33, 20, 40, "Llamas et al. 2025 preprint; Bacolcol et al. give 23", "A", "Medium to low"),
        "-5:5:0.5",
        "Shallow creep of 5 to 17 mm/yr above a locked part, which this model doesn't separate.",
        "2003-02 to 2004-02, and 2020-07 to about 2022.",
    ),
    Segment(
        "luzon-north", "Northern Luzon",
        None,
        Value(15, 6, 17, "Yu et al. 2013; test to 30 km, the depth of the seismogenic layer in Tang et al. 2023", "F", "Medium"),
        Value(24, 20, 25, "Yu et al. 2013, transect at 16 to 17°N", "F", "Medium"),
        "-5:5:0.5",
        "Locked. Several splays share the motion (Hsu et al. 2016 give 8 to 19 mm/yr on one), so one fault stands for all of them.",
        "2022-07 onwards at sites near Abra: a step and its decay (Tang et al. 2023).",
    ),
    Segment(
        "luzon-central", "Central Luzon (Digdig)",
        Value(64, 55, 75, "1990 earthquake mechanism", "A", "Medium"),
        Value(20, 10, 30, "Yu et al. 2013; Hsu et al. 2016; Galgana et al. 2007", "F", "Medium to high"),
        Value(25, 10, 45, "Beavan et al. 2001 (15 to 22) against Hsu et al. 2016 and Yu et al. 2013 (24 to 37)", "F", "Low to medium"),
        "-10:10:1",
        "Locked, with no shallow creep. Published rates disagree by a factor of two to four.",
        "Data before 2000; prefer data after 2010.",
    ),
    Segment(
        "guinayangan", "Guinayangan",
        None,
        Value(28, 20, 56, "Yu et al. 2013, southern transect: poorly bounded, dip 70°", "F", "Low"),
        Value(35, 25, 45, "Rangin et al. 1999; Yu et al. 2013 give 40 (33 to 52)", "F", "Low"),
        "-5:5:0.5",
        "Locked. No review of this segment has been done.",
        "Not compiled.",
    ),
    Segment(
        "mindanao-north", "Surigao to Esperanza",
        Value(72.5, 70, 75, "Perez et al. 2015", "F", "Low"),
        Value(10, 0, 20, "None published on Mindanao; middle of the range", "X", "Low"),
        Value(20, 10, 30, "Aurelio 2000; Ohkura et al. 2015", "F", "Low"),
        "-5:5:0.5",
        "Creeps at least in part.",
        "Step on 2017-02-10; step on 2023-12-02 with its decay, or stop at 2023-11.",
    ),
    Segment(
        "mindanao-agusan", "Agusan Marsh",
        Value(77.5, 75, 80, "Perez et al. 2015", "F", "Low"),
        Value(15, 10, 20, "Rangin et al. 1999, borrowed from Luzon", "X", "Low"),
        Value(15, 5, 25, "Between the rates to the north and south", "X", "Low"),
        "-5:5:0.5",
        "Several strands; a 2-D profile suits only the northern end.",
        "2023-12-02 step with its decay, or stop at 2023-11.",
    ),
    Segment(
        "mindanao-south", "Compostela to Mati",
        Value(90, 50, 95, "Perez et al. 2015", "F", "Low"),
        Value(15, 10, 20, "Rangin et al. 1999, borrowed from Luzon", "X", "Low"),
        Value(10, 3, 22, "Aurelio 2000", "F", "Low"),
        "-10:10:1",
        "Parallel strands and a trench: a 3-D block model is the right tool here.",
        "2019-10 to 2019-12 steps at western sites.",
    ),
)  # fmt: skip


def as_dict() -> dict[str, Any]:
    """The table as plain data, for the console."""
    return {
        "label": LABEL, "read": READ, "depth_search": DEPTH_SEARCH,
        "segments": [asdict(s) for s in SEGMENTS],
    }  # fmt: skip

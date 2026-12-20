"""What a detector will see, from what optismall predicted (`newswitch.instrument.predictions`).

A detector has a `Configuration` for every light that makes a channel there, under every
combination of slots: which micrometre of the stage each pixel sees, where each axis takes that, how
sharp it is and how much light there is, all at the wavelength that light arrives at. `Compiled`
picks the one that holds, applies what has moved since, and `assemble` makes an `Answer` of it.
Nothing here traces.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    SerializerFunctionWrapHandler,
    StrictInt,
    model_serializer,
    model_validator,
)

from newswitch.instrument.records import Amount, Positive, Real, Record
from newswitch.instrument.spec import Instrument

#: A pixel on the stage, in micrometres per pixel: a row for x and one for y, a column for each of
#: the detector's own x and y. Its signs say how the image is mirrored and turned.
Linear = tuple[tuple[float, float], tuple[float, float]]


def _rows(matrix: Any) -> Any:  # noqa: ANN401 - raw input of any shape
    """A matrix' rows, from a file's ``{x: [...], y: [...]}``."""
    if not isinstance(matrix, Mapping):
        return matrix
    if set(matrix) != {"x", "y"}:
        raise ValueError(f"has a row for x and one for y, not {sorted(map(str, matrix))}")
    return matrix["x"], matrix["y"]


_AS_ROWS = (BeforeValidator(_rows), PlainSerializer(lambda rows: {"x": rows[0], "y": rows[1]}))
#: A matrix onto the stage, which a file writes as a row for x and one for y: with an offset, ...
OntoStage = Annotated[tuple[tuple[Real, Real, Real], tuple[Real, Real, Real]], *_AS_ROWS]
#: ... and without.
Rates = Annotated[tuple[tuple[Real, Real], tuple[Real, Real]], *_AS_ROWS]


class Focus(Record):
    """How sharp a detector sees what one light makes it see; blur as it is on the sensor."""

    na_on_sensor: Positive
    """The objective's NA, divided by the magnification."""
    depth_of_field_um: Positive
    """On the sample: wavelength x index / NA^2."""
    spot_um: Amount
    """rms blur of what is in focus, without diffraction."""
    blur_um_per_um: tuple[Amount, Amount]
    """What each um out of focus adds: away from the lens, nearer."""
    at_um: Real = 0.0
    """Where along the optical axis what moves the sample has it in focus, everything else where it
    starts."""

    @model_serializer(mode="wrap")
    def _where_unless_at_zero(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return {k: value for k, value in handler(self).items() if k != "at_um" or value}


class Corner(Record):
    """What the corner of the sensor gets."""

    light: Amount = 1.0
    """Rays getting through, against its middle."""
    distortion_percent: Real = 0.0


class Sheet(Record):
    """A light sheet as the Gaussian beam its lens focuses: how thin it is, and for how far."""

    waist_um: Positive
    rayleigh_um: Positive
    along: Literal["x", "y"]


class Landing(Record):
    """What of the sample a source's light lands on: a field, a spot that scans it, a sheet."""

    field_um: Positive | None = None
    """The diameter of the field it lights."""
    spot: bool = False
    sheet: Sheet | None = None


class Electrons(Record):
    """What a detector makes of a source's light, per milliwatt and millisecond: in all, and by the
    name of each of its colors."""

    model_config = ConfigDict(extra="allow")
    __pydantic_extra__: dict[str, Amount]

    total: Amount

    @property
    def colors(self) -> dict[str, float]:
        """Of each color; none, for a detector without."""
        return dict(self.__pydantic_extra__)


class Signal(Landing):
    """How much a light path makes of the reference sample, and where its light lands."""

    electrons_per_mw_ms: Electrons

    @model_serializer(mode="wrap")
    def _what_there_is(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return {key: value for key, value in handler(self).items() if value not in (None, False)}


class Coupling(Landing):
    """What a source makes arrive at a detector, on some sample."""

    electrons_per_mw_ms: Amount | None = 0.0
    """None: some, and nobody said how much."""
    band_mean_nm: Positive | None = None
    """The mean wavelength arriving, if any arrives."""
    direct_share: Amount = 0.0
    """How much of it came straight through or back, and was not emitted."""
    colors: dict[str, Amount] = Field(default_factory=dict)
    """A color camera's: per color, its ``electrons_per_mw_ms``."""


#: What a source that makes no channel makes arrive.
NO_COUPLING = Coupling()


class Configuration(Record):
    """One light path to a detector: one light, under one setting of every swap, and everything the
    optics do for it, traced at the wavelength it arrives at. Its fields are a file's, in order."""

    detector: str = Field(exclude=True)
    """What it ends on: the key it is under, in a file."""
    channel: Annotated[
        str, BeforeValidator(lambda name: name or ""), PlainSerializer(lambda name: name or None)
    ] = ""
    """What it is called."""
    light: str | None
    """The source; None where none makes a channel here."""
    description: str = ""
    slots: dict[str, StrictInt]
    """What every swap is set to."""
    sample: str
    kind: Literal["", "direct", "emitted"] = ""
    """Sent straight back or through, or emitted."""
    dyes: tuple[str, ...] = ()
    band_nm: Positive | None = None
    """The mean wavelength arriving."""
    pixel_to_stage: OntoStage
    """Where a pixel is on the stage, in micrometres: a row for x and one for y, over the detector's
    (x, y, 1). Pixels are unbinned and count from 0, and everything is where it starts."""
    axes: dict[str, tuple[Real, Real, Real]]
    """By each move that changes it: how far what is seen goes along the stage's x, y and the optical
    axis, per micrometre it moves."""
    pixel_to_stage_per_um: dict[str, Rates] = Field(default_factory=dict)
    """By each move that changes how large a pixel is: what it adds to `pixel_to_stage`'s first two
    columns, per micrometre."""
    focus: Focus
    corner: Corner = Corner()
    signal: Signal | None = None
    """What it makes of the reference sample; None, of no light, or where nobody said."""

    @model_validator(mode="after")
    def _of_a_light_or_of_none(self) -> Self:
        said = {"kind": self.kind, "band_nm": self.band_nm}
        if self.light is None:
            said["signal"] = self.signal
            if extra := [name for name, value in said.items() if value]:
                raise ValueError(f"no light makes a channel here, so it has no {', '.join(extra)}")
        elif missing := [name for name, value in said.items() if not value]:
            raise ValueError(f"the light {self.light!r} needs {', '.join(missing)}")
        return self

    @model_serializer(mode="wrap")
    def _what_there_is_to_say(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        unsaid = {"kind", "dyes", "band_nm", "signal"} if self.light is None else set()
        unsaid |= {k for k in ("description", "pixel_to_stage_per_um") if not getattr(self, k)}
        return {key: value for key, value in handler(self).items() if key not in unsaid}

    @property
    def linear(self) -> Linear:
        """`pixel_to_stage` without its offset."""
        (xx, xy, _), (yx, yy, _) = self.pixel_to_stage
        return ((xx, xy), (yx, yy))

    @cached_property
    def coupling(self) -> Coupling:
        """What its light makes arrive, as `assemble` takes it."""
        if self.light is None:
            return NO_COUPLING
        if self.signal is None:
            return Coupling(
                electrons_per_mw_ms=None,
                band_mean_nm=self.band_nm,
                direct_share=1.0 if self.kind == "direct" else 0.0,
            )
        return Coupling(
            field_um=self.signal.field_um,
            spot=self.signal.spot,
            sheet=self.signal.sheet,
            electrons_per_mw_ms=self.signal.electrons_per_mw_ms.total,
            band_mean_nm=self.band_nm,
            direct_share=1.0 if self.kind == "direct" else 0.0,
            colors=self.signal.electrons_per_mw_ms.colors,
        )


@dataclass(frozen=True)
class Image:
    """What the optics make of the sample at a detector, with everything where it is now."""

    linear: Linear  # unbinned
    centre: tuple[float, float]  # where the middle of the sensor looks, in stage micrometres
    na_on_sensor: float
    spot_um: float  # rms blur now, on the sensor
    in_focus_um: float  # the same, of what is in focus
    blur_um_per_um: tuple[float, float] = (0.0, 0.0)
    corner_light: float = 1.0
    distortion_percent: float = 0.0


@dataclass(frozen=True)
class Answer:
    """What a detector sees under some state."""

    detector: str
    pixel_to_stage: tuple[tuple[float, float], tuple[float, float]]  # um per pixel, signs included
    centre: tuple[float, float]  # where the middle of the sensor looks, in stage micrometres
    size: tuple[int, int]  # width, height in pixels
    field_of_view_um: tuple[float, float]
    spot_px: float  # rms blur, on the sensor
    relative_illumination: float  # at the corner, against the middle
    distortion_percent: float
    band_nm: float | None  # the mean wavelength arriving, if any arrives
    light: float | None  # expected counts above the offset, where a bead is; None: not known
    read_noise_counts: float | None = 0.0  # what is lost in below this; None: not known
    light_by_source: Mapping[str, float] = field(default_factory=dict)  # the same, per source
    electrons_by_source: Mapping[str, float] = field(default_factory=dict)  # before the readout
    electrons_by_color: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    """A color camera's: per color, the electrons per source."""
    direct_share_by_source: Mapping[str, float] = field(default_factory=dict)
    """How much of what each source makes arrive came straight through or back, and was not emitted."""
    sheet_by_source: Mapping[str, Sheet] = field(default_factory=dict)
    """A light sheet's thickness and reach, for each source that makes one."""
    in_focus_px: float = 0.0  # rms blur of what is in focus, on the sensor
    blur_px_per_um: float = 0.0  # what adds to it with the distance from focus, away from the lens
    blur_px_per_um_nearer: float = 0.0  # and towards it

    @property
    def black(self) -> bool:
        """Whether what the detector would see is known to be lost in its noise."""
        return self.light is not None and self.light < max(self.read_noise_counts or 0.0, 1.0)


@dataclass(frozen=True)
class Channel:
    """A source whose light gets through a sample to a detector, with the swaps that decide it: found,
    and never declared."""

    source: str
    detector: str
    # At the source's full power and the detector's exposure, on the reference; None: not known.
    electrons: float | None
    band_nm: float | None  # the mean wavelength arriving
    sample: str  # what it is of
    swaps: Mapping[str, Any]  # the slots that make it: set elsewhere, it is another, or none
    field_um: tuple[float, float]  # what the detector sees of the sample, width and height
    kind: str = ""  # direct (sent straight back or through) or emitted (`Configuration.kind`)


@dataclass(frozen=True)
class ChannelRow:
    """A channel as the compiler finds it, for any current values: the swaps that decide it, each
    way of setting them that makes it, and what it is."""

    source: str
    detector: str
    sample: str
    band_nm: float
    deciding: tuple[str, ...]
    ways: tuple[Mapping[str, Any], ...]  # each sets every deciding swap
    kind: str = ""
    dyes: tuple[str, ...] = ()


def state_key(instrument: Instrument, state: Mapping[str, Any]) -> str:
    """Names one combination of what the swaps put in place."""
    swaps = sorted(v.name for v in instrument.variables.values() if v.verb == "swaps")
    return ",".join(f"{name}={state[name]}" for name in swaps)


def _in_the_sheet(
    instrument: Instrument,
    state: Mapping[str, Any],
    arriving: Coupling,
    sample: str,
    depth_um: float | None = None,
) -> float:
    """How much of a source's light reaches `sample`: its nearest part, if the sheet missed it."""
    if arriving.sheet is None:
        return 1.0
    plane = sum(float(state[move.name]) for move in instrument.sheet_moves(sample))
    lit = instrument.lit_um(state, sample=sample, depth_um=depth_um)
    return math.exp(-2.0 * ((lit - plane) / arriving.sheet.waist_um) ** 2)


def _share(arriving: Coupling, area: float, across_x: float, across_y: float, pixels: int) -> float:
    """How much of a source's light a pixel gets to work with, over an exposure.

    A field shares it by area. A sheet concentrates it into a line, shared along its height. A scan
    gives each pixel all of it, for the pixel's share of the time.
    """
    if arriving.field_um is None:
        return 1.0 / pixels
    if arriving.sheet is not None:
        across = across_y if arriving.sheet.along == "x" else across_x
        return across / arriving.field_um
    return area / (math.pi * (arriving.field_um / 2.0) ** 2)


def _all_known(coupling: Mapping[str, Coupling]) -> bool:
    """Whether it is known how much each light makes."""
    return all(one.electrons_per_mw_ms is not None for one in coupling.values())


def _power(instrument: Instrument, source: str, state: Mapping[str, Any]) -> float:
    """What `source` gives under `state`, in mW; all it can, where nothing sets it."""
    return float(state.get(f"{source}.power", instrument.cubes[source].element.max_power))


def _share_of_full(instrument: Instrument, source: str, state: Mapping[str, Any]) -> float:
    """What `source` gives under `state`, of all it can."""
    full = instrument.cubes[source].element.max_power
    return _power(instrument, source, state) / full if full else 0.0


def live_light(
    instrument: Instrument,
    detector: str,
    state: Mapping[str, Any],
    coupling: Mapping[str, Coupling],
    linear: Linear,
) -> str | None:
    """Which of the lights in `coupling` `detector`'s image is of under `state`: the one that is on;
    of several, the one that makes the most of it (where nobody said how much one makes: the one
    nearest its full power); with none on, the first."""
    if not _all_known(coupling):
        shares = {light: _share_of_full(instrument, light, state) for light in coupling}
        return max(shares, key=lambda light: shares[light], default=None)
    *_, axis_y, axis_x = instrument.detector_axes(detector)
    (xx, xy), (yx, yy) = linear
    across = math.hypot(xx, yx), math.hypot(xy, yy)
    made = {
        light: _power(instrument, light, state)
        * (arriving.electrons_per_mw_ms or 0.0)
        * _share(arriving, across[0] * across[1], *across, axis_x.size * axis_y.size)
        for light, arriving in coupling.items()
    }
    return max(made, key=lambda light: made[light], default=None)


def assemble(
    instrument: Instrument,
    detector: str,
    state: Mapping[str, Any],
    image: Image,
    coupling: Mapping[str, Coupling],
    depth_um: float | None = None,
) -> Answer:
    """An `Answer` from what the optics do and the current values: the light from `coupling`, for a
    sample `depth_um` deep (default: as its holder states). Where nobody said how much light one
    makes, or how the detector counts it, the answer has no brightness, and the band of what is on."""
    *_, axis_y, axis_x = instrument.detector_axes(detector)
    binning = state.get(f"{detector}.binning", 1)
    (xx, xy), (yx, yy) = image.linear
    # How large a pixel is on the sample, before any binning: what binning does is the readout's.
    across_x, across_y = math.hypot(xx, yx), math.hypot(xy, yy)
    width, height = axis_x.size // binning, axis_y.size // binning
    sample = instrument.seen_sample(detector, state)

    readout = instrument.cubes[detector].element.readout
    known = readout is not None and _all_known(coupling)
    pixel_area = across_x * across_y
    pixels = axis_x.size * axis_y.size
    binned = binning**2 if known and readout.binning == "sum" else 1.0
    gain = 10.0 ** (float(state.get(f"{detector}.gain", 0.0)) / 20.0)
    counts_per_electron = gain / readout.electrons_per_count if known else 0.0
    exposure = float(state[f"{detector}.exposure"])

    def electrons(source: str, arriving: Coupling, per_mw_ms: float) -> float:
        """What a source makes in a pixel, where a bead is."""
        return (
            _power(instrument, source, state)
            * per_mw_ms
            * exposure
            * _share(arriving, pixel_area, across_x, across_y, pixels)
            * _in_the_sheet(instrument, state, arriving, sample, depth_um)
            * binned
        )

    electrons_by_source: dict[str, float] = {}
    electrons_by_color: dict[str, dict[str, float]] = {}
    if known:
        for source, arriving in coupling.items():
            electrons_by_source[source] = electrons(
                source, arriving, arriving.electrons_per_mw_ms or 0.0
            )
            for color, per_mw_ms in arriving.colors.items():
                electrons_by_color.setdefault(color, {})[source] = electrons(
                    source, arriving, per_mw_ms
                )
    total = sum(electrons_by_source.values())
    weights = electrons_by_source or {
        source: _share_of_full(instrument, source, state)
        for source, arriving in coupling.items()
        if arriving.band_mean_nm is not None
    }
    weighted = sum(
        amount * (coupling[source].band_mean_nm or 0.0) for source, amount in weights.items()
    )
    arriving_at_all = sum(weights.values())
    band = weighted / arriving_at_all if arriving_at_all > 1e-9 else None

    airy_um = 0.61 * (band or 550.0) / 1000.0 / image.na_on_sensor
    # An Airy disc's rms is about a third of its radius; the geometric spot adds to it.
    spot_um = math.hypot(image.spot_um, airy_um / 3.0)
    in_focus_um = math.hypot(image.in_focus_um, airy_um / 3.0)
    pixel_on_sensor = axis_x.step * binning
    return Answer(
        detector=detector,
        pixel_to_stage=((xx * binning, xy * binning), (yx * binning, yy * binning)),
        centre=image.centre,
        size=(width, height),
        field_of_view_um=(across_x * binning * width, across_y * binning * height),
        spot_px=spot_um / pixel_on_sensor,
        in_focus_px=in_focus_um / pixel_on_sensor,
        blur_px_per_um=image.blur_um_per_um[0] / pixel_on_sensor,
        blur_px_per_um_nearer=image.blur_um_per_um[1] / pixel_on_sensor,
        relative_illumination=image.corner_light,
        distortion_percent=image.distortion_percent,
        band_nm=band,
        light=total * counts_per_electron if known else None,
        read_noise_counts=readout.read_noise * counts_per_electron if known else None,
        light_by_source={s: e * counts_per_electron for s, e in electrons_by_source.items()},
        electrons_by_source=electrons_by_source,
        electrons_by_color=electrons_by_color,
        direct_share_by_source={
            source: arriving.direct_share for source, arriving in coupling.items()
        },
        sheet_by_source={
            source: arriving.sheet
            for source, arriving in coupling.items()
            if arriving.sheet is not None
        },
    )


@dataclass(frozen=True)
class Compiled:
    """Every `Configuration` that was predicted: whatever is on the samples, the light on the
    reference sample's (a simulator passes what its sample does, with `answer`'s ``coupling``)."""

    instrument: Instrument
    configurations: tuple[Configuration, ...]
    _rows: list[ChannelRow] = field(default_factory=list, compare=False, repr=False)

    @cached_property
    def _by_slots(self) -> Mapping[tuple[str, str], Mapping[str | None, Configuration]]:
        """By detector and combination of slots (`state_key`), then by light."""
        found: dict[tuple[str, str], dict[str | None, Configuration]] = {}
        for one in self.configurations:
            key = (one.detector, state_key(self.instrument, one.slots))
            found.setdefault(key, {})[one.light] = one
        return found

    def lights(self, detector: str, state: Mapping[str, Any]) -> Mapping[str | None, Configuration]:
        """`detector`'s configurations under the slots of `state`, by light.

        Raises:
            Dark: The switches send no light to it under `state`.
        """
        found = self._by_slots.get((detector, state_key(self.instrument, state)))
        if found is None:
            raise self.instrument.dark(detector, state)
        return found

    def configuration(
        self, detector: str, state: Mapping[str, Any], light: str | None = None
    ) -> Configuration:
        """What holds for `detector` under `state`: of `light`, or else of what is on (`live_light`).

        Raises:
            Dark: The switches send no light to it under `state`.
        """
        found = self.lights(detector, state)
        if light not in found or light is None:
            coupling = {name: one.coupling for name, one in found.items() if name is not None}
            first = next(iter(found.values()))
            light = live_light(self.instrument, detector, state, coupling, first.linear)
        return found[light]

    def _reaching(self, state: Mapping[str, Any]) -> dict[tuple[str, str], tuple[Any, ...]]:
        """Which source makes a channel at which detector under `state`: of which sample, of
        which kind and dyes, in which band."""
        key = state_key(self.instrument, state)
        return {
            (light, detector): (one.sample, one.kind, one.dyes, one.band_nm)
            for detector in self.instrument.detectors()
            for light, one in self._by_slots.get((detector, key), {}).items()
            if light is not None
        }

    def channel_rows(self, state: Mapping[str, Any]) -> list[ChannelRow]:
        """Every channel, whatever the swaps say (and whatever `state` sets: the rest).

        A swap decides a channel where setting it otherwise makes the light of its source no longer
        reach its detector, or of another sample, or of another kind or dye: a flip mirror, a
        filter. One that changes only how much arrives, such as an objective, does not: it stays as
        it is.
        """
        if self._rows:
            return self._rows
        swaps = [v for v in self.instrument.variables.values() if v.verb == "swaps"]
        by_key = {state_key(self.instrument, s): s for s in self.instrument.swap_states()}
        reaching = {key: self._reaching(s) for key, s in by_key.items()}

        def apart(one: tuple[Any, ...] | None, other: tuple[Any, ...] | None) -> bool:
            if one is None or other is None:
                return one is not other
            return one[:3] != other[:3]

        rows: list[ChannelRow] = []
        pairs = dict.fromkeys(pair for found in reaching.values() for pair in found)
        for pair in pairs:
            deciding = [
                swap.name
                for swap in swaps
                if any(
                    apart(
                        reaching[key].get(pair),
                        reaching[state_key(self.instrument, {**s, swap.name: slot})].get(pair),
                    )
                    for key, s in by_key.items()
                    for slot in swap.slots
                    if slot != s[swap.name]
                )
            ]
            for key, s in by_key.items():
                found = reaching[key].get(pair)
                if found is None:
                    continue
                sample, kind, dyes, band = found
                way = {name: s[name] for name in deciding}
                row = next(
                    (
                        row
                        for row in rows
                        if (row.source, row.detector, row.sample, row.kind, row.dyes)
                        == (*pair, sample, kind, dyes)
                    ),
                    None,
                )
                if row is None:
                    rows.append(
                        ChannelRow(*pair, sample, band, tuple(deciding), (way,), kind, dyes)
                    )
                elif way not in row.ways:
                    rows[rows.index(row)] = ChannelRow(
                        row.source,
                        row.detector,
                        row.sample,
                        row.band_nm,
                        row.deciding,
                        (*row.ways, way),
                        row.kind,
                        row.dyes,
                    )
        self._rows.extend(rows)
        return self._rows

    def channels(self, state: Mapping[str, Any]) -> list[Channel]:
        """Every channel, set as `state` sets everything but what decides it: each source whose
        light the design says makes one at a detector (optismall's ``reach``), and the swaps that
        make it. Its electrons are the reference sample's, at full power: what the optics give, not
        what a real sample will.

        Of the ways of setting those swaps that make one channel (two filters alike), the one
        nearest `state`.
        """
        found = []
        for row in self.channel_rows(state):
            way = min(row.ways, key=lambda way: sum(state[k] != v for k, v in way.items()))
            under = {**state, **way}
            if self.instrument.sample_of(row.detector, under) != row.sample:
                continue
            element = self.instrument.cubes[row.source].element_at(under)
            answer = self.answer(
                row.detector,
                {**under, f"{row.source}.power": element.max_power},
                light=row.source,
            )
            found.append(
                Channel(
                    row.source,
                    row.detector,
                    None
                    if answer.light is None
                    else answer.electrons_by_source.get(row.source, 0.0),
                    self.configuration(row.detector, under, row.source).band_nm,
                    row.sample,
                    way,
                    answer.field_of_view_um,
                    row.kind,
                )
            )
        return found

    def depth_of_field_um(
        self, detector: str, state: Mapping[str, Any], light: str | None = None
    ) -> float:
        """How deep what `detector` sees sharply under `state` is, in `light` or what is on:
        wavelength x index / NA^2."""
        return self.configuration(detector, state, light).focus.depth_of_field_um

    def _moved(self, name: str, state: Mapping[str, Any]) -> float:
        """How far the move `name` is from where it starts."""
        return float(state[name]) - float(self.instrument.variables[name].initial)

    def _image(self, found: Configuration, state: Mapping[str, Any]) -> Image:
        """`found`, in focus, with what has moved since applied: each move by what it was found to
        do per micrometre, added up."""
        *_, axis_y, axis_x = self.instrument.detector_axes(found.detector)
        middle = ((axis_x.size - 1) / 2.0, (axis_y.size - 1) / 2.0)
        centre = [
            row[0] * middle[0]
            + row[1] * middle[1]
            + row[2]
            + sum(rates[way] * self._moved(name, state) for name, rates in found.axes.items())
            for way, row in enumerate(found.pixel_to_stage)
        ]
        linear = [list(row) for row in found.linear]
        for name, per_um in found.pixel_to_stage_per_um.items():
            for row, added in zip(linear, per_um):
                for column in (0, 1):
                    row[column] += added[column] * self._moved(name, state)
        (xx, xy), (yx, yy) = linear
        return Image(
            linear=((xx, xy), (yx, yy)),
            # To a picometre: past what the file's numbers are written to, 0 is 0.
            centre=(round(centre[0], 6), round(centre[1], 6)),
            na_on_sensor=found.focus.na_on_sensor,
            spot_um=found.focus.spot_um,
            in_focus_um=found.focus.spot_um,
            blur_um_per_um=found.focus.blur_um_per_um,
            corner_light=found.corner.light,
            distortion_percent=found.corner.distortion_percent,
        )

    def _focus_um(self, found: Configuration, state: Mapping[str, Any]) -> float:
        others = {
            move.name
            for move in (
                *self.instrument.sample_moves(found.sample),
                *self.instrument.sheet_moves(found.sample),
            )
        }
        return sum(
            rates[2] * self._moved(name, state)
            for name, rates in found.axes.items()
            if name not in others
        )

    def focus_um(self, detector: str, state: Mapping[str, Any]) -> float:
        """How far the optics have taken `detector`'s focus from where the sample starts, towards
        the lens: whatever moved it, a lens or the camera."""
        return self._focus_um(self.configuration(detector, state), state)

    def looks_at(self, detector: str, state: Mapping[str, Any]) -> tuple[float, float, float]:
        """Where `detector` looks under `state`, in its stage's micrometres: the middle of its
        sensor along x and y, and the plane it sees along the optical axis, whatever took it there.

        A light sheet's move counts the other way: moving the light is moving the sample the other
        way, so a plane has one z whichever went there.
        """
        found = self.configuration(detector, state)
        x, y = self._image(found, state).centre
        return x, y, sum(rates[2] * float(state[name]) for name, rates in found.axes.items())

    def answer(
        self,
        detector: str,
        state: Mapping[str, Any],
        *,
        light: str | None = None,
        coupling: Mapping[str, Coupling] | None = None,
        depth_um: float | None = None,
    ) -> Answer:
        """What `detector` sees under `state`, in `light` or what is on, from the table: tracing
        nothing.

        Where focus is adds up with its sign, so one move can undo what another did.

        The light is the reference sample's, of a sample as deep as its holder says; a simulator
        passes what each source makes arrive on its sample (`coupling`) and how deep it is.
        """
        found = self.configuration(detector, state, light)
        image = self._image(found, state)
        focus_um = self._focus_um(found, state)
        defocus_um = (
            self.instrument.lit_um(state, focus_um, sample=found.sample, depth_um=depth_um)
            + focus_um
            - found.focus.at_um
        )
        away, nearer = found.focus.blur_um_per_um
        blur_um = (away if defocus_um >= 0.0 else nearer) * defocus_um
        image = replace(image, spot_um=math.hypot(found.focus.spot_um, blur_um))
        if coupling is None:
            coupling = self._coupling(self.lights(detector, state).values())
        return assemble(self.instrument, detector, state, image, coupling, depth_um)

    def _coupling(self, found: Iterable[Configuration]) -> dict[str, Coupling]:
        """What every source makes arrive: nothing, for one that makes no channel."""
        made = {one.light: one.coupling for one in found if one.light is not None}
        return {source: made.get(source, NO_COUPLING) for source in self.instrument.sources()}

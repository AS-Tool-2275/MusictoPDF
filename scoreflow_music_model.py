"""Lossless-first MusicXML domain model for the native ScoreFlow engine.

The parser exposes commonly used notation fields for layout/rendering while
retaining the serialized source XML for every ordered measure child. It does
not infer notation, rewrite events, or normalize musical semantics.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from io import BytesIO
from zipfile import BadZipFile, ZipFile, is_zipfile
from lxml import etree


@dataclass(frozen=True)
class Pitch:
    step: str
    octave: int
    alter: str | None = None


@dataclass(frozen=True)
class LyricElement:
    """Ordered lyric child such as syllabic, text, elision, or extend."""

    kind: str
    attributes: tuple[tuple[str, str], ...]
    text: str | None
    children: tuple["LyricElement", ...]
    source_xml: str


@dataclass(frozen=True)
class GraceData:
    slash: str | None
    make_time: str | None
    steal_time_previous: str | None
    steal_time_following: str | None
    attributes: tuple[tuple[str, str], ...]
    source_xml: str


@dataclass(frozen=True)
class CursorMovementData:
    kind: str
    duration: str | None
    voice: str | None
    staff: str | None
    source_xml: str


@dataclass(frozen=True)
class TransposeData:
    diatonic: str | None
    chromatic: str | None
    octave_change: str | None
    double: bool
    number: str | None
    source_xml: str


@dataclass(frozen=True)
class AccidentalData:
    """Printed accidental glyph; intentionally distinct from pitch.alter."""

    value: str | None
    attributes: tuple[tuple[str, str], ...]
    source_xml: str


@dataclass(frozen=True)
class RestData:
    """Rest notation, including measure-rest identity and display position."""

    measure: bool
    display_step: str | None
    display_octave: str | None
    attributes: tuple[tuple[str, str], ...]
    source_xml: str


@dataclass(frozen=True)
class NoteheadData:
    """Printed notehead style and non-semantic display attributes."""

    value: str | None
    attributes: tuple[tuple[str, str], ...]
    source_xml: str


@dataclass(frozen=True)
class UnpitchedData:
    display_step: str | None
    display_octave: str | None
    source_xml: str


@dataclass(frozen=True)
class TimeModificationData:
    actual_notes: str | None
    normal_notes: str | None
    normal_type: str | None
    normal_dots: int
    source_xml: str


@dataclass(frozen=True)
class NotationElement:
    """Lossless typed tree for the ordered children under <notations>."""

    kind: str
    attributes: tuple[tuple[str, str], ...]
    text: str | None
    children: tuple["NotationElement", ...]
    source_xml: str


@dataclass(frozen=True)
class NotationGroup:
    """One ordered <notations> container; containers are not collapsed."""

    attributes: tuple[tuple[str, str], ...]
    elements: tuple[NotationElement, ...]
    source_xml: str


@dataclass(frozen=True)
class TieData:
    """Playback tie, distinct from the notated <tied> element."""

    tie_type: str
    time_only: str | None
    source_xml: str


@dataclass(frozen=True)
class LyricSyllable:
    text: str
    syllabic: str | None = None
    verse_number: str | None = None
    name: str | None = None
    source_xml: str = ""
    extend_type: str | None = None
    extend_attributes: tuple[tuple[str, str], ...] = ()
    time_only: str | None = None
    syllabics: tuple[str, ...] = ()
    elements: tuple[LyricElement, ...] = ()


@dataclass(frozen=True)
class NoteData:
    pitch: Pitch | None
    is_rest: bool
    duration: str | None
    voice: str | None
    staff: str | None
    note_type: str | None
    dots: int
    chord_member: bool
    grace: bool
    cue: bool
    stem: str | None
    beams: tuple[tuple[str, str], ...]
    ties: tuple[str, ...]
    lyrics: tuple[LyricSyllable, ...]
    source_xml: str
    unpitched: UnpitchedData | None = None
    accidental: AccidentalData | None = None
    time_modification: TimeModificationData | None = None
    notations: tuple[NotationElement, ...] = ()
    notation_groups: tuple[NotationGroup, ...] = ()
    rest_data: RestData | None = None
    notehead: NoteheadData | None = None
    instrument_ids: tuple[str, ...] = ()
    attack: str | None = None
    release: str | None = None
    time_only: str | None = None
    tie_details: tuple[TieData, ...] = ()
    grace_data: GraceData | None = None
    dynamics: str | None = None
    end_dynamics: str | None = None
    pizzicato: str | None = None


@dataclass(frozen=True)
class XmlElementData:
    """Generic ordered MusicXML node with QName, attributes, text and full subtree.

    This is a structured semantic fallback for schema elements not yet modeled
    with dedicated dataclasses. It also preserves comments and processing
    instructions without treating them as musical events.
    """

    kind: str
    attributes: tuple[tuple[str, str], ...]
    text: str | None
    children: tuple["XmlElementData", ...]
    source_xml: str
    namespace: str | None = None
    tail: str | None = None
    target: str | None = None


@dataclass(frozen=True)
class HarmonyData:
    root_step: str | None
    root_alter: str | None
    kind: str | None
    bass_step: str | None
    source_xml: str
    kind_text: str | None = None
    kind_attributes: tuple[tuple[str, str], ...] = ()
    bass_alter: str | None = None
    inversion: str | None = None
    offset: str | None = None
    staff: str | None = None
    placement: str | None = None
    print_object: str | None = None
    components: tuple[XmlElementData, ...] = ()


@dataclass(frozen=True)
class KeySignature:
    fifths: str | None
    mode: str | None
    source_xml: str
    attributes: tuple[tuple[str, str], ...] = ()
    number: str | None = None
    cancel: str | None = None
    cancel_location: str | None = None
    key_steps: tuple[str, ...] = ()
    key_alters: tuple[str, ...] = ()
    key_accidentals: tuple[str, ...] = ()
    key_octaves: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class TimeSignature:
    beats: tuple[str, ...]
    beat_types: tuple[str, ...]
    symbol: str | None
    source_xml: str
    number: str | None = None
    attributes: tuple[tuple[str, str], ...] = ()
    senza_misura: bool = False
    components: tuple[XmlElementData, ...] = ()


@dataclass(frozen=True)
class Clef:
    sign: str | None
    line: str | None
    octave_change: str | None
    number: str | None
    source_xml: str


@dataclass(frozen=True)
class AttributesData:
    divisions: str | None
    keys: tuple[KeySignature, ...]
    times: tuple[TimeSignature, ...]
    clefs: tuple[Clef, ...]
    staves: str | None
    source_xml: str
    transpositions: tuple[TransposeData, ...] = ()
    components: tuple[XmlElementData, ...] = ()


@dataclass(frozen=True)
class DirectionData:
    words: tuple[str, ...]
    dynamics: tuple[str, ...]
    tempo: str | None
    offset: str | None
    placement: str | None
    source_xml: str
    voice: str | None = None
    staff: str | None = None
    sound_attributes: tuple[tuple[str, str], ...] = ()
    direction_types: tuple[XmlElementData, ...] = ()


@dataclass(frozen=True)
class MusicEvent:
    kind: str
    source_xml: str
    note: NoteData | None = None
    harmony: HarmonyData | None = None
    attributes: AttributesData | None = None
    direction: DirectionData | None = None
    cursor_movement: CursorMovementData | None = None


@dataclass(frozen=True)
class Measure:
    number: str
    implicit: bool
    width: str | None
    events: tuple[MusicEvent, ...]
    source_xml: str


@dataclass(frozen=True)
class Part:
    part_id: str
    name: str | None
    measures: tuple[Measure, ...]
    source_xml: str


@dataclass(frozen=True)
class Score:
    title: str | None
    composer: str | None
    parts: tuple[Part, ...]
    source_xml: str
    source_format: str = "MusicXML partwise"
    semantic_data: XmlElementData | None = None


def _tag(element: etree._Element) -> str:
    """Return a stable name for XML elements and non-element nodes."""
    if isinstance(element.tag, str):
        return etree.QName(element).localname
    if isinstance(element, etree._Comment):
        return "#comment"
    if isinstance(element, etree._ProcessingInstruction):
        return "#processing-instruction"
    return "#non-element"


def _first(element: etree._Element, name: str) -> etree._Element | None:
    return next((child for child in element if _tag(child) == name), None)


def _value(element: etree._Element | None) -> str | None:
    if element is None:
        return None
    value = "".join(element.itertext()).strip()
    return value or None


def _xml(element: etree._Element) -> str:
    return etree.tostring(element, encoding="unicode", with_tail=False)


def _attribute_items(element: etree._Element) -> tuple[tuple[str, str], ...]:
    """Return attributes without interpreting or normalizing their values."""
    return tuple(sorted((str(key), str(value)) for key, value in element.attrib.items()))


def _notation_element(element: etree._Element) -> NotationElement:
    """Parse notation markup recursively while retaining each original subtree."""
    return NotationElement(
        kind=_tag(element),
        attributes=_attribute_items(element),
        text=(element.text or "").strip() or None,
        children=tuple(_notation_element(child) for child in element),
        source_xml=_xml(element),
    )


def _lyric_element(element: etree._Element) -> LyricElement:
    """Retain ordered lyric components, including elision boundaries."""
    return LyricElement(
        kind=_tag(element),
        attributes=_attribute_items(element),
        text=(element.text or "").strip() or None,
        children=tuple(_lyric_element(child) for child in element),
        source_xml=_xml(element),
    )


def _xml_element_data(element: etree._Element) -> XmlElementData:
    """Preserve an ordered XML subtree as structured data, not only raw XML."""
    is_element = isinstance(element.tag, str)
    namespace = etree.QName(element).namespace if is_element else None
    target = element.target if isinstance(element, etree._ProcessingInstruction) else None
    return XmlElementData(
        kind=_tag(element),
        attributes=_attribute_items(element),
        text=(element.text or "").strip() or None,
        children=tuple(_xml_element_data(child) for child in element),
        source_xml=_xml(element),
        namespace=namespace,
        tail=(element.tail or "").strip() or None,
        target=target,
    )


def _cursor_movement_data(element: etree._Element) -> CursorMovementData:
    return CursorMovementData(
        kind=_tag(element),
        duration=_value(_first(element, "duration")),
        voice=_value(_first(element, "voice")),
        staff=_value(_first(element, "staff")),
        source_xml=_xml(element),
    )


def _note_data(element: etree._Element) -> NoteData:
    pitch_node = _first(element, "pitch")
    pitch = None
    if pitch_node is not None:
        step = _value(_first(pitch_node, "step"))
        octave = _value(_first(pitch_node, "octave"))
        if step is None or octave is None:
            raise ValueError("MusicXML pitch requires both step and octave")
        pitch = Pitch(step, int(octave), _value(_first(pitch_node, "alter")))

    lyrics = []
    for lyric in (child for child in element if _tag(child) == "lyric"):
        texts = [child for child in lyric if _tag(child) == "text"]
        syllabics = [child for child in lyric if _tag(child) == "syllabic"]
        extender = _first(lyric, "extend")
        lyrics.append(LyricSyllable(
            text="".join("".join(node.itertext()) for node in texts),
            syllabic=_value(syllabics[0]) if syllabics else None,
            verse_number=lyric.get("number"),
            name=lyric.get("name"),
            source_xml=_xml(lyric),
            extend_type=extender.get("type") if extender is not None else None,
            extend_attributes=_attribute_items(extender) if extender is not None else (),
            time_only=lyric.get("time-only"),
            syllabics=tuple(_value(item) or "" for item in syllabics),
            elements=tuple(_lyric_element(child) for child in lyric),
        ))

    beams = tuple(
        (child.get("number", "1"), _value(child) or "")
        for child in element if _tag(child) == "beam"
    )
    tie_nodes = [child for child in element if _tag(child) == "tie"]
    ties = tuple(child.get("type", "") for child in tie_nodes)
    tie_details = tuple(
        TieData(
            tie_type=child.get("type", ""),
            time_only=child.get("time-only"),
            source_xml=_xml(child),
        )
        for child in tie_nodes
    )
    grace_node = _first(element, "grace")
    grace_data = None
    if grace_node is not None:
        grace_data = GraceData(
            slash=grace_node.get("slash"),
            make_time=grace_node.get("make-time"),
            steal_time_previous=grace_node.get("steal-time-previous"),
            steal_time_following=grace_node.get("steal-time-following"),
            attributes=_attribute_items(grace_node),
            source_xml=_xml(grace_node),
        )

    rest_node = _first(element, "rest")
    rest_data = None
    if rest_node is not None:
        rest_data = RestData(
            measure=rest_node.get("measure", "no") == "yes",
            display_step=_value(_first(rest_node, "display-step")),
            display_octave=_value(_first(rest_node, "display-octave")),
            attributes=_attribute_items(rest_node),
            source_xml=_xml(rest_node),
        )

    notehead_node = _first(element, "notehead")
    notehead = None
    if notehead_node is not None:
        notehead = NoteheadData(
            value=_value(notehead_node),
            attributes=_attribute_items(notehead_node),
            source_xml=_xml(notehead_node),
        )

    unpitched_node = _first(element, "unpitched")
    unpitched = None
    if unpitched_node is not None:
        unpitched = UnpitchedData(
            display_step=_value(_first(unpitched_node, "display-step")),
            display_octave=_value(_first(unpitched_node, "display-octave")),
            source_xml=_xml(unpitched_node),
        )

    accidental_node = _first(element, "accidental")
    accidental = None
    if accidental_node is not None:
        accidental = AccidentalData(
            value=_value(accidental_node),
            attributes=_attribute_items(accidental_node),
            source_xml=_xml(accidental_node),
        )

    modification_node = _first(element, "time-modification")
    time_modification = None
    if modification_node is not None:
        time_modification = TimeModificationData(
            actual_notes=_value(_first(modification_node, "actual-notes")),
            normal_notes=_value(_first(modification_node, "normal-notes")),
            normal_type=_value(_first(modification_node, "normal-type")),
            normal_dots=sum(
                1 for child in modification_node if _tag(child) == "normal-dot"
            ),
            source_xml=_xml(modification_node),
        )

    notation_nodes = [child for child in element if _tag(child) == "notations"]
    notation_groups = tuple(
        NotationGroup(
            attributes=_attribute_items(node),
            elements=tuple(_notation_element(child) for child in node),
            source_xml=_xml(node),
        )
        for node in notation_nodes
    )
    # Keep the original convenience view as a flattened, ordered sequence;
    # notation_groups retains the container boundaries and per-container attrs.
    notations = tuple(
        item for group in notation_groups for item in group.elements
    )
    instrument_ids = tuple(
        child.get("id", "") for child in element if _tag(child) == "instrument"
    )

    return NoteData(
        pitch=pitch,
        is_rest=_first(element, "rest") is not None,
        duration=_value(_first(element, "duration")),
        voice=_value(_first(element, "voice")),
        staff=_value(_first(element, "staff")),
        note_type=_value(_first(element, "type")),
        dots=sum(1 for child in element if _tag(child) == "dot"),
        chord_member=_first(element, "chord") is not None,
        grace=_first(element, "grace") is not None,
        cue=_first(element, "cue") is not None,
        stem=_value(_first(element, "stem")),
        beams=beams,
        ties=ties,
        lyrics=tuple(lyrics),
        source_xml=_xml(element),
        unpitched=unpitched,
        accidental=accidental,
        time_modification=time_modification,
        notations=notations,
        notation_groups=notation_groups,
        rest_data=rest_data,
        notehead=notehead,
        instrument_ids=instrument_ids,
        attack=element.get("attack"),
        release=element.get("release"),
        time_only=element.get("time-only"),
        tie_details=tie_details,
        grace_data=grace_data,
        dynamics=element.get("dynamics"),
        end_dynamics=element.get("end-dynamics"),
        pizzicato=element.get("pizzicato"),
    )


def _harmony_data(element: etree._Element) -> HarmonyData:
    root = _first(element, "root")
    bass = _first(element, "bass")
    kind_node = _first(element, "kind")
    return HarmonyData(
        root_step=_value(_first(root, "root-step")) if root is not None else None,
        root_alter=_value(_first(root, "root-alter")) if root is not None else None,
        kind=_value(kind_node),
        bass_step=_value(_first(bass, "bass-step")) if bass is not None else None,
        source_xml=_xml(element),
        kind_text=kind_node.get("text") if kind_node is not None else None,
        kind_attributes=_attribute_items(kind_node) if kind_node is not None else (),
        bass_alter=_value(_first(bass, "bass-alter")) if bass is not None else None,
        inversion=_value(_first(element, "inversion")),
        offset=_value(_first(element, "offset")),
        staff=_value(_first(element, "staff")),
        placement=element.get("placement"),
        print_object=element.get("print-object"),
        components=tuple(_xml_element_data(child) for child in element),
    )



def _attributes_data(element: etree._Element) -> AttributesData:
    keys = []
    for node in (child for child in element if _tag(child) == "key"):
        cancel = _first(node, "cancel")
        keys.append(KeySignature(
            fifths=_value(_first(node, "fifths")),
            mode=_value(_first(node, "mode")),
            source_xml=_xml(node),
            attributes=_attribute_items(node),
            number=node.get("number"),
            cancel=_value(cancel),
            cancel_location=cancel.get("location") if cancel is not None else None,
            key_steps=tuple(_value(x) or "" for x in node if _tag(x) == "key-step"),
            key_alters=tuple(_value(x) or "" for x in node if _tag(x) == "key-alter"),
            key_accidentals=tuple(_value(x) or "" for x in node if _tag(x) == "key-accidental"),
            key_octaves=tuple(
                (x.get("number", ""), _value(x) or "")
                for x in node if _tag(x) == "key-octave"
            ),
        ))
    times = []
    for node in (child for child in element if _tag(child) == "time"):
        times.append(TimeSignature(
            beats=tuple(_value(child) or "" for child in node if _tag(child) == "beats"),
            beat_types=tuple(_value(child) or "" for child in node if _tag(child) == "beat-type"),
            symbol=node.get("symbol"),
            source_xml=_xml(node),
            number=node.get("number"),
            attributes=_attribute_items(node),
            senza_misura=_first(node, "senza-misura") is not None,
            components=tuple(_xml_element_data(child) for child in node),
        ))
    clefs = []
    for node in (child for child in element if _tag(child) == "clef"):
        clefs.append(Clef(
            sign=_value(_first(node, "sign")),
            line=_value(_first(node, "line")),
            octave_change=_value(_first(node, "clef-octave-change")),
            number=node.get("number"),
            source_xml=_xml(node),
        ))
    transpositions = []
    for node in (child for child in element if _tag(child) == "transpose"):
        transpositions.append(TransposeData(
            diatonic=_value(_first(node, "diatonic")),
            chromatic=_value(_first(node, "chromatic")),
            octave_change=_value(_first(node, "octave-change")),
            double=_first(node, "double") is not None,
            number=node.get("number"),
            source_xml=_xml(node),
        ))
    return AttributesData(
        divisions=_value(_first(element, "divisions")),
        keys=tuple(keys),
        times=tuple(times),
        clefs=tuple(clefs),
        staves=_value(_first(element, "staves")),
        source_xml=_xml(element),
        transpositions=tuple(transpositions),
        components=tuple(_xml_element_data(child) for child in element),
    )


def _direction_data(element: etree._Element) -> DirectionData:
    words = []
    dynamics = []
    for direction_type in (child for child in element if _tag(child) == "direction-type"):
        for child in direction_type:
            kind = _tag(child)
            if kind == "words":
                value = _value(child)
                if value:
                    words.append(value)
            elif kind == "dynamics":
                dynamics.extend(_tag(mark) for mark in child)
    sound = _first(element, "sound")
    tempo = sound.get("tempo") if sound is not None else None
    return DirectionData(
        words=tuple(words),
        dynamics=tuple(dynamics),
        tempo=tempo,
        offset=_value(_first(element, "offset")),
        placement=element.get("placement"),
        source_xml=_xml(element),
        voice=_value(_first(element, "voice")),
        staff=_value(_first(element, "staff")),
        sound_attributes=_attribute_items(sound) if sound is not None else (),
        direction_types=tuple(
            _xml_element_data(child)
            for child in element if _tag(child) == "direction-type"
        ),
    )


def parse_musicxml(source: str | Path | bytes) -> Score:
    """Parse a MusicXML score-partwise document without altering its events.

    File paths, XML bytes, XML text, and compressed .mxl archives are accepted.
    The archive manifest is followed without extracting files to disk. Unsafe
    paths and oversized score payloads are rejected.
    """
    if isinstance(source, Path):
        data = source.read_bytes()
    elif isinstance(source, bytes):
        data = source
    elif isinstance(source, str):
        candidate = Path(source)
        data = candidate.read_bytes() if "<" not in source and candidate.is_file() else source.encode()
    else:
        raise TypeError("source must be a path, XML string, or bytes")

    if is_zipfile(BytesIO(data)):
        try:
            with ZipFile(BytesIO(data)) as archive:
                try:
                    manifest = archive.read("META-INF/container.xml")
                except KeyError as exc:
                    raise ValueError("Compressed MXL is missing META-INF/container.xml") from exc
                parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
                container = etree.fromstring(manifest, parser=parser)
                rootfiles = container.xpath("//*[local-name()='rootfile' and @full-path]/@full-path")
                if not rootfiles:
                    raise ValueError("Compressed MXL manifest contains no rootfile")
                root_path = PurePosixPath(rootfiles[0])
                if root_path.is_absolute() or ".." in root_path.parts:
                    raise ValueError("Compressed MXL rootfile path is unsafe")
                try:
                    info = archive.getinfo(root_path.as_posix())
                except KeyError as exc:
                    raise ValueError("Compressed MXL rootfile is missing from archive") from exc
                if info.file_size > 50 * 1024 * 1024:
                    raise ValueError("Compressed MXL score payload exceeds 50 MiB")
                data = archive.read(info)
        except BadZipFile as exc:
            raise ValueError("Invalid compressed MXL archive") from exc

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.fromstring(data, parser=parser)
    root_kind = _tag(root)
    if root_kind != "score-partwise":
        raise ValueError(
            f"Expected MusicXML score-partwise, received {root_kind!r}; "
            "score-timewise is not supported yet"
        )

    part_names: dict[str, str] = {}
    part_list = _first(root, "part-list")
    if part_list is not None:
        for score_part in (node for node in part_list if _tag(node) == "score-part"):
            part_id = score_part.get("id")
            name = _value(_first(score_part, "part-name"))
            if part_id and name:
                part_names[part_id] = name

    work = _first(root, "work")
    movement_title = _value(_first(root, "movement-title"))
    title = _value(_first(work, "work-title")) if work is not None else None
    identification = _first(root, "identification")
    composer = None
    if identification is not None:
        creators = [
            node for node in identification
            if _tag(node) == "creator" and node.get("type") == "composer"
        ]
        composer = _value(creators[0]) if creators else None

    parts = []
    for part_node in (node for node in root if _tag(node) == "part"):
        part_id = part_node.get("id")
        if not part_id:
            raise ValueError("MusicXML part is missing its id")
        measures = []
        for measure_node in (node for node in part_node if _tag(node) == "measure"):
            events = []
            for child in measure_node:
                kind = _tag(child)
                note = _note_data(child) if kind == "note" else None
                harmony = _harmony_data(child) if kind == "harmony" else None
                attributes = _attributes_data(child) if kind == "attributes" else None
                direction = _direction_data(child) if kind == "direction" else None
                cursor_movement = (
                    _cursor_movement_data(child) if kind in {"backup", "forward"} else None
                )
                events.append(MusicEvent(
                    kind, _xml(child), note, harmony, attributes, direction, cursor_movement
                ))
            measures.append(Measure(
                number=measure_node.get("number", ""),
                implicit=measure_node.get("implicit", "no") == "yes",
                width=measure_node.get("width"),
                events=tuple(events),
                source_xml=_xml(measure_node),
            ))
        parts.append(Part(
            part_id=part_id,
            name=part_names.get(part_id),
            measures=tuple(measures),
            source_xml=_xml(part_node),
        ))

    if not parts:
        raise ValueError("MusicXML score contains no parts")
    return Score(
        title=title or movement_title,
        composer=composer,
        parts=tuple(parts),
        source_xml=_xml(root),
        semantic_data=_xml_element_data(root),
    )

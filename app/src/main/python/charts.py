"""Reads .sus, .usc and Sonolus level files, always writes .sus (what Private Sekai plays)."""
import gzip
import json
import re

from gs6_encode import _normalize_sus

DIFFS = ("easy", "normal", "hard", "expert", "master", "append")
MAX_CHART = 30 * 1024 * 1024
SKILLS = 6


class SongError(ValueError):
    """The message is shown to the player."""


def read(raw, name):
    """bytes of a chart file -> score"""
    from rg_converters import UnsupportedFeatureError, detect
    from rg_converters.format import sus, usc

    if len(raw) > MAX_CHART:
        raise SongError(f"{name} is too big.")
    try:
        if raw[:2] == b"\x1f\x8b":
            import io
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
                raw = f.read(MAX_CHART + 1)
            if len(raw) > MAX_CHART:
                raise SongError(f"{name} is too big.")
        text = raw.decode("utf-8-sig")
    except (OSError, EOFError, UnicodeDecodeError):
        raise SongError(f"{name} can't be read.")
    if text.lstrip()[:1] == "{":
        try:
            data = json.loads(text)
        except ValueError:
            raise SongError(f"{name} is not a working .json file.")
        if "NoteList" in data:
            raise SongError(f"{name} is an in-game Chart Maker file. It has no song in it, so it can't be used here. "
                            "Use /import_chart on Discord for those.")
        try:
            if "usc" in data:
                return usc.loads(text)
            if not isinstance(data.get("entities"), list):
                raise SongError(f"{name} is not a chart I know. Use .sus, .usc or a Sonolus level file.")
            from rg_converters.format.sonolus_leveldata import chart_cyanvas, next_sekai
            kind = chart_cyanvas if "chart_cyanvas" in detect(raw) else next_sekai
            try:
                return kind.loads(raw)
            except UnsupportedFeatureError:  # game_texts tells the player what is left out
                return kind.loads(raw, kind.ImportOptions(error_on_unsupported_feature=False))
        except SongError:
            raise
        except Exception as e:
            raise SongError(f"{name} can't be converted: {str(e)[:200]}")
    signs = re.findall(r"^#(\d{3})02:\s*(\S+)", text, re.M)
    if any(float(v) != 4 for _, v in signs if re.fullmatch(r"[\d.]+", v)):
        raise SongError(f"{name} changes its time signature. The game only supports 4/4.")
    if not re.search(r"^#BPM", text, re.M | re.I):
        raise SongError(f"{name} is not a .sus chart (no BPM found).")
    try:
        return sus.loads(text)
    except Exception as e:
        raise SongError(f"{name} can't be read: {str(e)[:200]}")


def notes(score):
    return int(score.combo_count)


def offset_ms(score):
    """The chart's own offset. Negative: the song starts before the chart."""
    return -round(float(score.metadata.waveoffset or 0) * 1000)


def last_beat(score):
    out = [0.0]
    for n in score.notes:
        if type(n).__name__ == "Single":
            out.append(float(n.beat))
        elif hasattr(n, "connections"):
            out += [float(c.beat) for c in n.connections]
    return max(out)


def game_texts(scores):
    """{difficulty: score} -> the seven texts of the game's chart file, the real note counts, and hints for the player."""
    from rg_converters.core.bpm import Bpm
    from rg_converters.core.metadata import MetaData
    from rg_converters.core.score import Score
    from rg_converters.core.single import FeverChance, FeverStart, Skill
    from rg_converters.format import sus
    from rg_converters.transforms import strip_layers, strip_speed_ratios

    events, plain = (Skill, FeverStart, FeverChance), sus.ExportOptions(skip_shift=True)
    hints, texts, counts = [], {}, {}
    order = [d for d in DIFFS if d in scores]
    main = scores[order[-1]]
    found = next(([n for n in scores[d].notes if isinstance(n, events)] for d in reversed(order)
                  if any(isinstance(n, Skill) for n in scores[d].notes)), [])
    if not found:
        end = last_beat(main)
        found = [Skill(beat=float(round(end * (i + 0.5) / SKILLS))) for i in range(SKILLS)]
        hints.append(f"The chart has no skill moments, so {SKILLS} were spread over the song.")
    bpms = [n for n in main.notes if isinstance(n, Bpm)]

    def text(rows):
        meta = MetaData(title="", artist="", designer="", waveoffset=0.0, requests=["ticks_per_beat 480"])
        return _normalize_sus(sus.dumps(Score(metadata=meta, notes=rows), plain)[0])

    for d in DIFFS:
        if d not in scores:
            texts[d] = text(list(bpms))
            continue
        rows = list(scores[d].notes)
        damage = sum(getattr(n, "type", None) == "damage" for n in rows)
        if sum(type(n).__name__ == "TimeScaleGroup" for n in rows) > 1:
            hints.append(f"{d.title()}: extra speed layers were removed, so some speed effects will look different.")
        try:
            texts[d] = text(list(strip_speed_ratios(strip_layers(scores[d])).notes))
            counts[d] = notes(sus.loads(texts[d]))
        except Exception as e:
            raise SongError(f"The {d} chart uses something the game can't play: {str(e)[:200]}")
        lost = notes(scores[d]) - counts[d]
        if damage or lost > 0:
            parts = [f"{damage} damage notes"] * (damage > 0) + [f"{lost} notes stacked on others"] * (lost > 0)
            hints.append(f"{d.title()}: {' and '.join(parts)} were left out, because the game's chart format can't hold them.")
    texts["info"] = text(bpms + found)
    return texts, counts, hints

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""register_released.py — регистрация неофициальных релизов в реестре времени.

Для файлов, у которых в USLT уже заполнена строка Released, но нет комментария
с датой-временем (релиз не найден в API и тегер перенёс его в «Не найдено»).

Формат реестра и арифметика — те же, что в auto_tagger.py:
  - time_slots.json: {дата: {номер_блока: {ключ_релиза: {start, n, type}}}};
  - ключ релиза: нормализованный "albumartist||album";
  - новые записи пишутся в блок "0" как секунды от полуночи: первый релиз
    дня — 01:00:00, следующий — на минуту позже, при занятости — шаг в
    минуту от конца занятого слота (схема auto_tagger v6.2);
  - легаси-записи блоков 0-3 читаются как есть: их время = блок*BLOCK_LEN + start;
  - время трека N = база слота + (max(n, N) - N) * 2 сек (трек 1 — самый поздний);
  - бронь резервируется сразу под ВСЕ n треков, докачанные встают на свои места.
Перед записью реестр копируется в time_slots.json.bak.

Группировка по датам (конвенция «бронь по дате первого выхода»):
  - релиз группируется по ключу альбома, затем — по датам из USLT;
  - каждая дата образует собственную подгруппу со своей бронью;
  - файлы без комментария встают на бронь СВОЕЙ даты;
  - файл с комментарием — истина: он не переписывается никогда
    (РАСХОЖДЕНИЕ остаётся как есть);
  - существующая бронь НИКОГДА не переносится и не расширяется.

Флаги запуска:
  --apply       выполнить реальные изменения (по умолчанию DRY_RUN=True)
  --dry-run     принудительный режим проверки

Сопоставление с реестром:
  - USLT не содержит строки AlbumArtist, поэтому ключ из USLT может оказаться
    ключом ТРЕК-артиста (например, "501||never say die" для сборника). Если по
    такому ключу в нужном дне брони нет — ищем в том же дне бронь по альбому
    независимо от артиста ("various artists||never say die") и переиспользуем
    её. Если кандидатов больше одного — подгруппа пропускается с предупреждением:
    дубли брони на один релиз создавать нельзя.
"""

import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime

try:
    from mutagen.flac import FLAC
    from mutagen.id3 import COMM, ID3
    HAS_MUTAGEN = True
except Exception:
    HAS_MUTAGEN = False

# ---------------------------------------------------------------- настройки
DRY_RUN = True                    # True — только показать план; снимается флагом --apply
COMMENT_PREFIX = ""               # auto_tagger.py пишет комментарий без префикса

if "--apply" in sys.argv:
    DRY_RUN = False
if "--dry-run" in sys.argv:
    DRY_RUN = True

IS_ANDROID = "android" in sys.platform.lower() or os.path.exists("/data/data/com.termux")
if IS_ANDROID:
    DONE_DIR = "/storage/emulated/0/Music/Done"
else:
    DONE_DIR = r"E:\Music\time (rereleased)"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TAGGER_DIR = r"E:\Music\script"  # папка, где лежит auto_tagger.py
TIME_SLOTS_PATH = os.path.join(TAGGER_DIR, "cache", "time_slots.json")

SLOT_STEP = 2
RELEASE_GAP = 60         # шаг между релизами одного дня, сек (1 минута)
DAY_START = 3600         # первый релиз дня начинается в 01:00:00
DAY_LEN = 24 * 3600      # длительность суток для распределения слотов, сек
BLOCK_LEN = 6 * 3600     # длина блока старой схемы (только для чтения старых записей)
TRACK_TIME_DESC = True
TYPE_BLOCK = {"Single": 0, "EP": 1, "Album": 2, "LP": 2, "Compilation": 3}  # легаси старой схемы

AUDIO_EXT = {".mp3", ".flac"}
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]

# ---------------------------------------------------------------- нормализация (как в тегере)

def norm_rel(s):
    s = (s or "").lower().replace("_", " ").replace("\u2019", "'")
    s = re.sub(r"[^\w\s]+", " ", s)
    s = re.sub(r"\bvol\.?\b", "volume", s)
    s = re.sub(r"\bpt\.?\b", "part", s)
    return re.sub(r"\s+", " ", s).strip()

SUFFIX_RE = re.compile(
    r"(?:\s*[\(\[]\s*(?:single|ep|lp|album|compilation)\s*[\)\]]"
    r"|\s+(?:ep|lp|single|album|compilation))\s*$",
    re.I,
)

def clean_album(album):
    a = (album or "").strip()
    a = SUFFIX_RE.sub("", a)
    if re.fullmatch(r"\[\s*(?:single|ep|lp|album|compilation)\s*\]", a, re.I):
        return ""
    return a.strip()

def _parse_date(s):
    s = (s or "").strip()
    m = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$", s)
    if m:
        try:
            return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})\s+(\w+)\s+(\d{4})$", s)
    if m:
        months = [x.lower() for x in MONTHS]
        name = m.group(2).lower().rstrip(".")
        if name in months:
            try:
                return datetime(int(m.group(3)), months.index(name) + 1, int(m.group(1)))
            except ValueError:
                return None
    return None

def released_date_from_line(line):
    """Первая распознаваемая дата из строки Released (сегменты через '/')."""
    for seg in re.split(r"/", line):
        seg = re.sub(r"\([^)]*\)", " ", seg).strip(" -,")
        d = _parse_date(seg)
        if d:
            return d
        m = re.search(r"(\d{1,2}\s+\w+\s+\d{4})", seg)
        if m:
            d = _parse_date(m.group(1))
            if d:
                return d
    return None

# ---------------------------------------------------------------- чтение тегов

def read_uslt_fields(path):
    out = {}
    try:
        if path.lower().endswith(".flac"):
            tags = FLAC(path)
            texts = [str(v) for v in (tags.get("lyrics") or tags.get("unsyncedlyrics") or [])]
        else:
            tags = ID3(path)
            texts = [str(u.text) for u in tags.getall("USLT") if u.text]
        for t in texts:
            for line in t.splitlines():
                line = line.strip()
                m = re.match(r"^([\w ]+):\s*(.*)$", line)
                if m:
                    out[m.group(1).lower()] = m.group(2).strip()
    except Exception:
        pass
    return out

def read_track_info(path):
    """(номер трека, всего треков) из TRCK/tracknumber."""
    try:
        if path.lower().endswith(".flac"):
            tags = FLAC(path)
            tn = (tags.get("tracknumber") or [""])[0]
            tt = (tags.get("totaltracks") or [""])[0]
        else:
            tags = ID3(path)
            fr = tags.getall("TRCK")
            text = str(fr[0].text[0]) if fr and fr[0].text else ""
            if "/" in text:
                tn, tt = text.split("/", 1)
            else:
                tn, tt = text, ""
    except Exception:
        return None, None

    def _int(v):
        m = re.search(r"\d+", str(v or ""))
        return int(m.group(0)) if m else None
    return _int(tn), _int(tt)

def read_existing_comment(path):
    try:
        if path.lower().endswith(".flac"):
            tags = FLAC(path)
            for k in ("comment", "description"):
                for v in (tags.get(k) or []):
                    if str(v).strip():
                        return str(v).strip()
        else:
            tags = ID3(path)
            for fr in tags.getall("COMM"):
                if fr.text and str(fr.text[0]).strip():
                    return str(fr.text[0]).strip()
    except Exception:
        pass
    return ""

def parse_comment_datetime(text):
    """(datetime, has_time) из текста комментария, либо (None, False)."""
    if not text:
        return None, False
    m = re.search(
        r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:[ T,]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?",
        text,
    )
    if not m:
        return None, False
    try:
        has_time = m.group(4) is not None
        h = int(m.group(4) or 0)
        mi = int(m.group(5) or 0)
        s = int(m.group(6) or 0)
        return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)), h, mi, s), has_time
    except ValueError:
        return None, False

# ---------------------------------------------------------------- реестр

def load_time_slots():
    try:
        with open(TIME_SLOTS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_time_slots(reg):
    with open(TIME_SLOTS_PATH, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=2)

def _album_part(rkey):
    """Часть ключа после || — нормализованное имя альбома."""
    return rkey.split("||", 1)[1] if "||" in rkey else rkey

def _find_existing_record(day, rkey):
    """Ищем уже зарегистрированный релиз по всем блокам дня."""
    for b_idx in (0, 1, 2, 3):
        blk = day.get(str(b_idx))
        if isinstance(blk, dict) and rkey in blk:
            return b_idx, blk[rkey]
    return None, None

def _find_record_by_album(day, album_norm):
    """Ищем бронь по альбому независимо от артиста.

    USLT тегера не содержит строку AlbumArtist, поэтому ключ из USLT может
    оказаться ключом трек-артиста ("501||never say die"), тогда как реестр
    живёт под артистом релиза ("various artists||never say die").
    Возвращает (b_idx, rkey, rec) при ровно одном совпадении, иначе (None, None, None).
    """
    matches = {}
    for b_idx in (0, 1, 2, 3):
        blk = day.get(str(b_idx))
        if not isinstance(blk, dict):
            continue
        for k, v in blk.items():
            if isinstance(v, dict) and _album_part(k) == album_norm:
                matches[k] = (b_idx, v)
    if len(matches) == 1:
        rkey, (b_idx, rec) = next(iter(matches.items()))
        return b_idx, rkey, rec
    return None, None, None

def _count_album_matches(day, album_norm):
    return sum(
        1 for b in (0, 1, 2, 3)
        if isinstance(day.get(str(b)), dict)
        for k, v in day[str(b)].items()
        if isinstance(v, dict) and _album_part(k) == album_norm
    )

def _slot_intervals(day):
    """Занятые интервалы дня в секундах от полуночи: [(start, end, rkey, b_idx)]."""
    out = []
    for b_idx in (0, 1, 2, 3):
        blk = day.get(str(b_idx))
        if not isinstance(blk, dict):
            continue
        for rkey, rec in blk.items():
            if not isinstance(rec, dict):
                continue
            s = b_idx * BLOCK_LEN + int(rec.get("start", 0) or 0)
            n = max(int(rec.get("n", 1) or 1), 1)
            out.append((s, s + n * SLOT_STEP, rkey, b_idx))
    out.sort(key=lambda iv: iv[0])
    return out

def _second_taken(day, sec, skip_rkey, skip_block):
    """Занята ли секунда sec чужой бронью (свою пропускаем)."""
    for iv in _slot_intervals(day):
        if iv[2] == skip_rkey and iv[3] == skip_block:
            continue
        if iv[0] <= sec < iv[1]:
            return True
    return False

def _fmt_time(sec):
    return f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}:{sec % 60:02d}"

def _find_free_slot(day, rkey, n, date_str):
    """Первый свободный слот — как в auto_tagger.py v6.2: первый релиз дня
    с 01:00:00, следующий — на минуту позже; если секунды заняты — шаг в
    минуту от конца занятого слота. Возвращает сек от полуночи или None,
    если до конца суток места нет."""
    span = max(n, 1) * SLOT_STEP
    intervals = _slot_intervals(day)
    cand = DAY_START
    while cand + span <= DAY_LEN:
        clash = next((iv for iv in intervals if cand < iv[1] and iv[0] < cand + span), None)
        if clash is None:
            return cand
        cand = clash[1] + RELEASE_GAP
    return None

# ---------------------------------------------------------------- запись комментария

def write_comment(path, text):
    if path.lower().endswith(".flac"):
        tags = FLAC(path)
        tags["comment"] = text
        tags.save()
    else:
        tags = ID3(path)
        tags.setall("COMM", [COMM(encoding=3, lang="rus", desc="", text=[text])])
        tags.update_to_v23()
        tags.save(path, v2_version=3)

# ---------------------------------------------------------------- сбор групп

def scan_files():
    groups = {}
    skipped = []
    for root, _dirs, files in os.walk(DONE_DIR):
        for name in files:
            if os.path.splitext(name)[1].lower() not in AUDIO_EXT:
                continue
            path = os.path.join(root, name)
            try:
                fields = read_uslt_fields(path)
            except Exception as e:
                skipped.append((name, f"теги не читаются: {e}"))
                continue
            if not fields.get("released"):
                skipped.append((name, "нет строки Released в USLT"))
                continue
            rel_line = fields.get("released", "")
            rdate = released_date_from_line(rel_line)
            if not rdate:
                skipped.append((name, f"дата не распознана: «{rel_line}»"))
                continue
            rtype = fields.get("type", "")
            if rtype not in TYPE_BLOCK:
                tn, total = read_track_info(path)
                total = total or tn or 1
                if norm_rel(fields.get("albumartist") or fields.get("artist", "")) == "various artists":
                    rtype = "Compilation"
                elif total > 6:
                    rtype = "Album"
                elif total <= 2:
                    rtype = "Single"
                else:
                    rtype = "EP"
            album = clean_album(fields.get("title", ""))
            albumartist = fields.get("albumartist", "") or fields.get("artist", "")
            if not album and not albumartist:
                skipped.append((name, "нет ни альбома, ни albumartist в USLT"))
                continue
            rkey = f"{norm_rel(albumartist)}||{norm_rel(album)}"
            tn, total = read_track_info(path)
            groups.setdefault(rkey, []).append({
                "path": path,
                "name": name,
                "date": rdate,
                "type": rtype,
                "tn": tn,
                "total": total,
                "existing_comment": read_existing_comment(path),
                "rel_line": rel_line,
            })
    return groups, skipped

# ---------------------------------------------------------------- подгруппа одной даты

def _track_stamp(base, n, tn, rdate):
    off = (max(n, tn) - tn) * SLOT_STEP if TRACK_TIME_DESC else (tn - 1) * SLOT_STEP
    sec = base + off
    return datetime(rdate.year, rdate.month, rdate.day, sec // 3600, (sec % 3600) // 60, sec % 60), sec

def _process_subgroup(reg, rkey, rdate, sub, plans, state):
    date_str = f"{rdate.day:02d}.{rdate.month:02d}.{rdate.year}"
    tag = f"{rkey} [{date_str}]"

    rtype = sub[0]["type"]
    if any(t["type"] != rtype for t in sub):
        print(f"  ВНИМАНИЕ {tag}: разные типы релиза внутри даты — беру {rtype}")

    totals = [t["total"] for t in sub if t["total"]]
    tns = [t["tn"] for t in sub if t["tn"]]
    n_needed = max(totals + tns) if (totals or tns) else 1
    if len(set(totals)) > 1:
        print(f"  ВНИМАНИЕ {tag}: разные totals в тегах {sorted(set(totals))} — беру {n_needed}")

    no_tn = [t["name"] for t in sub if not t["tn"]]
    if no_tn:
        print(f"  ВНИМАНИЕ {tag}: нет номера трека у {len(no_tn)} файлов — время им не вписать")

    day = reg.get(date_str) or {}
    existing_block, rec = _find_existing_record(day, rkey)

    # --- фолбэк: ключ из USLT может быть ключом трек-артиста (USLT не
    # содержит AlbumArtist). Ищем бронь того же дня по имени альбома.
    if rec is None:
        fb_block, fb_rkey, fb_rec = _find_record_by_album(day, _album_part(rkey))
        if fb_rkey is not None:
            print(f"  ПРИМЕЧАНИЕ {tag}: в USLT нет артиста альбома (взято из артиста трека) — "
                  f"бронь найдена по альбому: {fb_rkey}")
            rkey, existing_block, rec = fb_rkey, fb_block, fb_rec
        elif _count_album_matches(day, _album_part(rkey)) > 1:
            print(f"  ОШИБКА {tag}: в дне {date_str} несколько броней на альбом "
                  f"«{_album_part(rkey)}» — не могу выбрать однозначно, пропускаю")
            return

    if rec is not None:
        # --- бронь существует: НЕ переносим и НЕ расширяем. Валидируем.
        n = max(int(rec.get("n", 1) or 1), 1)
        start = int(rec.get("start", 0) or 0)
        print(f"РЕЛИЗ {rkey} | {rtype} | {date_str}: бронь уже в реестре "
              f"({_fmt_time(int(existing_block) * BLOCK_LEN + start)}, n={n}); файлов на эту дату: {len(sub)}")
        base = int(existing_block) * BLOCK_LEN + start
        for t in sub:
            if not t["tn"]:
                continue
            stamp_dt, _ = _track_stamp(base, n, t["tn"], rdate)
            stamp_short = stamp_dt.strftime("%d.%m.%Y %H:%M:%S")
            stamp_full = COMMENT_PREFIX + stamp_short
            ex_dt, has_time = parse_comment_datetime(t["existing_comment"])

            if ex_dt is not None and has_time:
                # комментарий с временем — истина, никогда не переписываем
                if ex_dt == stamp_dt:
                    print(f"  OK уже с датой: {t['name']} -> {stamp_short}")
                else:
                    print(f"  РАСХОЖДЕНИЕ: {t['name']}: в комментарии "
                          f"{ex_dt.strftime('%d.%m.%Y %H:%M:%S')}, по расчёту {stamp_short} — не трогаю")
                continue

            if ex_dt is not None and not has_time:
                # комментарий только с датой: апгрейдим лишь если дата совпадает
                if ex_dt.date() == stamp_dt.date():
                    print(f"  ОБНОВЛЯЮ (был только дата): {t['name']}: "
                          f"{ex_dt.strftime('%d.%m.%Y')} -> {stamp_short}")
                    plans.append((t["path"], stamp_full))
                else:
                    print(f"  РАСХОЖДЕНИЕ дат: {t['name']}: в комментарии "
                          f"{ex_dt.strftime('%d.%m.%Y')}, по USLT {rdate.strftime('%d.%m.%Y')} — не трогаю")
                continue

            # файла без комментария ставим на бронь этой даты
            if t["tn"] > n:
                print(f"  ВНИМАНИЕ {tag}: бронь рассчитана на {n} трек(ов), а у файла "
                      f"номер {t['tn']} — не вписываю, сверь теги ({t['name']})")
                continue
            sec = base + ((max(n, t["tn"]) - t["tn"]) * SLOT_STEP if TRACK_TIME_DESC else (t["tn"] - 1) * SLOT_STEP)
            if _second_taken(day, sec, rkey, existing_block):
                print(f"  ВНИМАНИЕ {tag}: секунда {_fmt_time(sec)} занята другой бронью — "
                      f"{t['name']} не вписываю")
                continue
            print(f"  -> комментарий {stamp_short}: {t['name']}")
            plans.append((t["path"], stamp_full))
        return

    # --- брони в этот день нет: создаём новую (существующие не трогаем)
    if all(t["existing_comment"] for t in sub):
        print(f"  ПРИМЕЧАНИЕ {tag}: все файлы уже имеют комментарии — "
              f"они указывают на существующие брони, новую бронь не создаю")
        return
    span = max(n_needed, 1) * SLOT_STEP
    if span > DAY_LEN - DAY_START:
        print(f"  ОШИБКА {tag}: {n_needed} треков не помещаются в свободную часть суток — пропускаю")
        return
    day = reg.setdefault(date_str, {})
    new_start = _find_free_slot(day, rkey, n_needed, date_str)
    if new_start is None:
        print(f"  ОШИБКА {tag}: в сутках {date_str} нет места для "
              f"{n_needed} треков — пропускаю (день переполнен)")
        return
    print(f"РЕЛИЗ {rkey} | {rtype} | {date_str}: назначен слот "
          f"({_fmt_time(new_start)}), бронь на {n_needed} трек(ов); файлов на эту дату: {len(sub)}")
    day.setdefault("0", {})[rkey] = {"start": new_start, "n": n_needed, "type": rtype}
    state["reg_changed"] = True
    base = new_start
    for t in sub:
        if not t["tn"]:
            continue
        stamp_dt, _ = _track_stamp(base, n_needed, t["tn"], rdate)
        stamp_full = COMMENT_PREFIX + stamp_dt.strftime("%d.%m.%Y %H:%M:%S")
        stamp_short = stamp_dt.strftime("%d.%m.%Y %H:%M:%S")
        ex_dt, has_time = parse_comment_datetime(t["existing_comment"])
        if ex_dt is not None:
            if has_time and ex_dt == stamp_dt:
                print(f"  OK уже с датой: {t['name']} -> {stamp_short}")
            elif has_time:
                print(f"  РАСХОЖДЕНИЕ: {t['name']}: в комментарии "
                      f"{ex_dt.strftime('%d.%m.%Y %H:%M:%S')}, по расчёту {stamp_short} — не трогаю")
            elif ex_dt.date() == stamp_dt.date():
                print(f"  ОБНОВЛЯЮ (был только дата): {t['name']}: "
                      f"{ex_dt.strftime('%d.%m.%Y')} -> {stamp_short}")
                plans.append((t["path"], stamp_full))
            else:
                print(f"  РАСХОЖДЕНИЕ дат: {t['name']}: в комментарии "
                      f"{ex_dt.strftime('%d.%m.%Y')}, по USLT {rdate.strftime('%d.%m.%Y')} — не трогаю")
            continue
        print(f"  -> комментарий {stamp_short}: {t['name']}")
        plans.append((t["path"], stamp_full))

# ---------------------------------------------------------------- основная логика

def main():
    if not HAS_MUTAGEN:
        print("mutagen не установлен: pip install mutagen")
        return
    if not os.path.isdir(DONE_DIR):
        print(f"Нет папки: {DONE_DIR}")
        return

    groups, skipped = scan_files()
    print(f"Режим: {'ПРОВЕРКА (ничего не меняется)' if DRY_RUN else 'РАБОЧИЙ ЗАПУСК'}")
    print(f"Релизов с Released в USLT: {len(groups)}; пропущено файлов: {len(skipped)}")
    for name, why in skipped:
        print(f"  пропущен {name}: {why}")
    print("=" * 70)

    reg = load_time_slots()
    state = {"reg_changed": False}
    plans = []

    for rkey in sorted(groups):
        tracks = groups[rkey]

        # --- подгруппы по датам: бронь живёт в дне первого выхода
        by_date = {}
        for t in tracks:
            by_date.setdefault(t["date"], []).append(t)

        if len(by_date) > 1:
            dates_str = ", ".join(sorted(d.strftime("%d.%m.%Y") for d in by_date))
            print(f"  ВНИМАНИЕ {rkey}: разные даты в группе ({dates_str}) — "
                  f"обрабатываю каждую дату отдельно")

        for rdate in sorted(by_date):
            _process_subgroup(reg, rkey, rdate, by_date[rdate], plans, state)

    print("=" * 70)

    if state["reg_changed"]:
        if DRY_RUN:
            print("План: в реестр будут добавлены/изменены записи. Запустите с --apply.")
        else:
            if os.path.exists(TIME_SLOTS_PATH):
                shutil.copy2(TIME_SLOTS_PATH, TIME_SLOTS_PATH + ".bak")
            save_time_slots(reg)
            print("Реестр записан; копия: time_slots.json.bak")
    else:
        print("Реестр менять не нужно — все брони на своих местах.")

    if plans:
        if DRY_RUN:
            print(f"План: вписать комментарий в {len(plans)} файл(ов). Запустите с --apply.")
        else:
            ok = 0
            for path, stamp in plans:
                try:
                    write_comment(path, stamp)
                    ok += 1
                except Exception as e:
                    print(f"  ОШИБКА записи {os.path.basename(path)}: {e}")
            print(f"Комментарий вписан в {ok} из {len(plans)} файлов.")
    else:
        print("Файлов для записи комментария нет.")


if __name__ == "__main__":
    main()

import os, re, sys, ctypes
from ctypes import wintypes
from datetime import datetime

from mutagen import File as MutagenFile

IS_WINDOWS = os.name == "nt"
INBOX = r"e:\Music\time (inbox)"
DONE = r"e:\Music\time (done)"
FAILED = os.path.join(DONE, "Не сделанные")

AUDIO_EXT = {".mp3", ".flac"}

# --- разбор даты из комментария ---

DT_PATTERNS = [
    # 2025-05-09 21:57:50 / 2025-05-09T21:57:50
    re.compile(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[T, ]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?"),
    # 09.05.2025 21:57:50 / 9.5.2025 21:57:50
    re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:[T, ]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?"),
]

def parse_comment(text):
    """Ищет дату и время в тексте комментария. Возвращает datetime или None."""
    if not text:
        return None
    text = text.strip()
    for i, pat in enumerate(DT_PATTERNS):
        m = pat.search(text)
        if not m:
            continue
        try:
            if i == 0:
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:
                d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            h = int(m.group(4) or 0)
            mi = int(m.group(5) or 0)
            s = int(m.group(6) or 0)
            dt = datetime(y, mo, d, h, mi, s)
            # отсекаем явно невозможные значения
            if not (1970 <= y <= 3000):
                return None
            return dt
        except ValueError:
            continue
    return None

# --- чтение комментария ---

def get_comment(path):
    mf = MutagenFile(path, easy=False)
    if mf is None:
        return None
    text = None
    if hasattr(mf, "tags") and mf.tags is not None:
        if mf.tags.__class__.__name__ == "ID3":
            # ID3: собираем текст из всех COMM-фреймов
            for fr in mf.tags.getall("COMM"):
                if fr.text and str(fr.text[0]).strip():
                    text = str(fr.text[0])
                    break
            if text is None:
                # встречается нестандартный COMM без описания
                for key in mf.tags.keys():
                    if key.startswith("COMM"):
                        fr = mf.tags[key]
                        if fr.text and str(fr.text[0]).strip():
                            text = str(fr.text[0])
                            break
        else:
            # FLAC / Vorbis-комментарии
            vals = mf.tags.get("comment") or mf.tags.get("description") or []
            for v in vals:
                if v.strip():
                    text = v
                    break
    return text

# --- установка дат ---

def set_file_times(path, dt):
    """Ставит дату создания и дату изменения. Возвращает (ok_creation, ok_mtime, msg)."""
    ts = dt.timestamp()
    ok_m = os.utime(path, (ts, ts))
    ok_c = False
    msg = ""
    if IS_WINDOWS:
        GENERIC_WRITE = 0x40000000
        OPEN_EXISTING = 3
        FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
        FILE_SHARE_READ = 1
        FILE_SHARE_WRITE = 2

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD),
                        ("dwHighDateTime", wintypes.DWORD)]

        kernel32 = ctypes.windll.kernel32
        CreateFileW = kernel32.CreateFileW
        SetFileTime = kernel32.SetFileTime
        CloseHandle = kernel32.CloseHandle
        CreateFileW.restype = wintypes.HANDLE
        CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                wintypes.HANDLE]
        SetFileTime.argtypes = [wintypes.HANDLE, ctypes.POINTER(FILETIME),
                                ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME)]
        CloseHandle.argtypes = [wintypes.HANDLE]

        # локальный момент -> POSIX-секунды -> FILETIME (100 нс от 1601 года)
        posix = dt.timestamp()
        intervals = int((posix + 11644473600) * 10_000_000)
        if intervals < 0:
            intervals = 0
        ft = FILETIME(intervals & 0xFFFFFFFF, (intervals >> 32) & 0xFFFFFFFF)

        h = CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                        None, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, None)
        if h == ctypes.c_void_p(-1).value or h is None:
            e = kernel32.GetLastError()
            return False, ok_m, f"не удалось открыть файл (код {e})"
        res = SetFileTime(h, ctypes.byref(ft), ctypes.byref(ft), ctypes.byref(ft))
        err = kernel32.GetLastError()
        CloseHandle(h)
        if not res:
            return False, ok_m, f"SetFileTime не сработал (код {err})"
        ok_c = True
    else:
        msg = "система не даёт менять дату создания — установлена только дата изменения"
    return ok_c, ok_m, msg

def main():
    check = "--check" in sys.argv
    if not os.path.isdir(INBOX):
        print(f"Нет папки: {INBOX}")
        return
    os.makedirs(DONE, exist_ok=True)
    os.makedirs(FAILED, exist_ok=True)

    files = sorted(f for f in os.listdir(INBOX)
                   if os.path.splitext(f)[1].lower() in AUDIO_EXT
                   and os.path.isfile(os.path.join(INBOX, f)))
    if not files:
        print(f"В {INBOX} нет MP3/FLAC файлов.")
        return

    print("=" * 60)
    print("План действий:" if not check else "Проверка (--check), ничего не меняется:")
    plan = []
    for name in files:
        path = os.path.join(INBOX, name)
        try:
            comment = get_comment(path)
        except Exception as e:
            comment = None
            print(f"  {name}\n    ошибка чтения тегов: {e}")
        dt = parse_comment(comment) if comment else None
        if dt is None:
            plan.append((name, path, None))
            print(f"  {name}\n    комментарий пуст или дата не распознана -> Не сделанные")
        else:
            plan.append((name, path, dt))
            print(f"  {name}\n    дата: {dt.strftime('%Y-%m-%d %H:%M:%S')} -> {DONE}")
    print("=" * 60)
    if check:
        print("Режим --check: изменения не вносились.")
        return

    ok_count = 0
    for name, path, dt in plan:
        dst_dir = DONE if dt is not None else FAILED
        dst = os.path.join(dst_dir, name)
        if dt is None:
            try:
                os.rename(path, dst)
                print(f"  Без даты: {name} -> {dst_dir}")
            except OSError as e:
                print(f"  ОШИБКА переноса {name}: {e}")
            continue
        ok_c, ok_m, msg = set_file_times(path, dt)
        try:
            os.rename(path, dst)
            moved = True
        except OSError as e:
            moved = False
            print(f"  ОШИБКА переноса {name}: {e}")
        if moved:
            stamp = dt.strftime("%Y-%m-%d %H:%M:%S")
            if ok_c:
                print(f"  OK: {name} -> {stamp}")
            else:
                print(f"  OK (только дата изменения): {name} -> {stamp}" + (f" [{msg}]" if msg else ""))
            ok_count += 1
    print("-" * 60)
    print(f"Готово. Обработано: {ok_count} из {len(plan)}.")

if __name__ == "__main__":
    main()

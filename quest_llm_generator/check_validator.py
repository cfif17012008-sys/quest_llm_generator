# -*- coding: utf-8 -*-
"""
check_validator.py — проверка модуля валидации из quest_yandex.py / quest_gigachat.py.

Режимы запуска:
  python check_validator.py quests.csv                       # сводка по прогону (авто)
  python check_validator.py quests.csv --src gigachat        # валидатор GigaChat
  python check_validator.py quests.csv --src yandex          # валидатор YandexGPT/Qwen
  python check_validator.py quest_razdor.json --src gigachat # проверка одного квеста
  python check_validator.py                                  # подсказка

Ключи API не нужны: скрипт только импортирует валидатор и прогоняет через него данные.
"""
import sys
import json
import csv
import os

# ---------------------------------------------------------------- импорт валидатора
SOURCES = {
    "gigachat": ["quest_gigachat"],
    "yandex": ["quest_yandex"],
}


def _load_module(names):
    for name in names:
        try:
            return __import__(name), name
        except ImportError:
            continue
    return None, None


def _get_validator(mod):
    """Ищет функцию валидации: единая функция, составная пара проверок или поиск по ключевым словам."""
    for fname in ("validate_quest", "validate", "check_quest", "check_quest_valid"):
        fn = getattr(mod, fname, None)
        if callable(fn):
            return fn, fname
    f_fields = getattr(mod, "check_all_fields", None) or getattr(mod, "check_fields", None)
    f_lor = getattr(mod, "check_world_consistency", None) or getattr(mod, "check_lore", None)
    if callable(f_fields) and callable(f_lor):
        def combined(quest):
            r = f_fields(quest)
            if isinstance(r, tuple):
                lists = [x for x in r if isinstance(x, list)]
                bools = [x for x in r if isinstance(x, bool)]
                problems = lists[0] if lists else []
                valid = bools[0] if bools else not problems
            elif isinstance(r, list):
                problems, valid = r, not r
            else:
                valid, problems = bool(r), []
            consistency = bool(f_lor(quest))
            return problems, valid, consistency
        return combined, "check_all_fields + check_world_consistency"
    candidates = []
    for name in dir(mod):
        if name.startswith("_"):
            continue
        fn = getattr(mod, name, None)
        if callable(fn):
            low = name.lower()
            if any(k in low for k in ("valid", "check", "quest", "consist", "lor", "проверк")):
                candidates.append(name)
    if len(candidates) == 1:
        return getattr(mod, candidates[0]), candidates[0]
    all_fns = [n for n in dir(mod) if not n.startswith("_") and callable(getattr(mod, n))]
    print("[!] Однозначно функцию валидации найти не удалось.")
    print("    Функции модуля:", ", ".join(all_fns) or "(нет)")
    print("    Пришлите этот список — укажу нужную функцию.")
    return None, None


MOD, MOD_NAME = None, None
SRC = "auto"
VALIDATE = None


def init_validator(src):
    global MOD, MOD_NAME, SRC
    if src == "auto":
        MOD, MOD_NAME = _load_module(SOURCES["gigachat"])
        if MOD is None:
            MOD, MOD_NAME = _load_module(SOURCES["yandex"])
        if MOD is not None:
            SRC = "gigachat" if "gigachat" in MOD_NAME else "yandex"
    else:
        MOD, MOD_NAME = _load_module(SOURCES[src])
        SRC = src
    if MOD is None:
        print("[!] Не найден ни quest_gigachat.py, ни quest_yandex.py в текущей папке.")
        print("    Положите check_validator.py рядом с ними и запустите заново.")
        sys.exit(1)
    return _get_validator(MOD)


def _unpack(result):
    """Универсальная распаковка ответа валидатора (2, 3 или 4 значения)."""
    if not isinstance(result, tuple):
        return [], bool(result), None
    if len(result) == 2:
        a, b = result
        if isinstance(a, list) and isinstance(b, bool):
            return a, b, None
        if isinstance(a, bool) and isinstance(b, list):
            return b, a, None
        return [], bool(a), bool(b)
    problems = [r for r in result if isinstance(r, list)]
    bools = [r for r in result if isinstance(r, bool)]
    problems = problems[0] if problems else []
    valid = bools[0] if len(bools) >= 1 else None
    consistency = bools[1] if len(bools) >= 2 else None
    return problems, valid, consistency


# ---------------------------------------------------------------- разбор ответа модели
def parse_json_response(text):
    """Достаёт JSON-объект из ответа модели (как в основном эксперименте)."""
    if not text:
        return None
    text = text.strip()
    if text.startswith("```"):
        text = text[3:]
        if text.lower().startswith("json"):
            text = text[4:]
        if text.endswith("```"):
            text = text[:-3]
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    return None
    return None


# ---------------------------------------------------------------- гибкий разбор CSV
SPLITTERS = [";", ",", "\t", "|"]


def _looks_like_header(row):
    if not row:
        return False
    low = [str(c).strip().lower() for c in row]
    return any(k in c for c in low for k in ("модель", "model", "режим", "quest_json", "квест"))


def _try_header(headers):
    """Возвращает словарь колонок по смыслу или None.
    Служебные колонки (json_valid, json_validity и т.п.) не перехватывают роль quest_json:
    сначала точные имена колонок, потом содержательные подстроки."""
    low = [str(h).strip().lower() for h in headers]
    cols = {}

    def exact(key, names):
        for i, h in enumerate(low):
            if h in names and key not in cols:
                cols[key] = i
                return

    def fuzzy(key, pred):
        if key in cols:
            return
        for i, h in enumerate(low):
            if pred(h):
                cols[key] = i
                return

    exact("model", ("model", "модель"))
    exact("quest_json", ("quest_json", "квест_json"))
    exact("raw_response", ("raw_response", "raw", "ответ"))
    exact("title", ("title", "название"))
    fuzzy("model", lambda h: "модель" in h or "model" in h or "llm" in h)
    fuzzy("quest_json", lambda h: "quest_json" in h or "квест_json" in h)
    if "quest_json" not in cols:
        # подстраховка: любая json-колонка, кроме служебных (json_valid и подобных)
        fuzzy("quest_json", lambda h: "json" in h
              and not any(x in h for x in ("valid", "валид", "attempt", "latency")))
    fuzzy("raw_response", lambda h: "raw" in h or "ответ" in h)
    fuzzy("title", lambda h: "назван" in h or "title" in h)

    if "model" not in cols:
        return None
    if "quest_json" not in cols and "raw_response" not in cols:
        return None
    return cols


def _collect(rows, cols):
    def get(rec, key):
        i = cols.get(key)
        return rec[i] if i is not None and i < len(rec) else ""
    return [
        {"model": get(r, "model") or "?",
         "title": get(r, "title"),
         "quest_json": get(r, "quest_json") or get(r, "raw_response") or ""}
        for r in rows if any(r)
    ]


def _score(records):
    return sum(1 for r in records if parse_json_response(r["quest_json"]) is not None)


def read_csv_flexible(path):
    """Читает CSV: автоопределение разделителя, поддержка русских колонок,
    пересборка записей, порванных переводами строк. Выбирает вариант разбора,
    дающий больше всего корректных JSON."""
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        raw = f.read()
    if not raw.strip():
        return None

    candidates = []  # (score, n_records, records)

    # 1) обычное чтение: кавычки и переносы строк внутри полей обрабатывает csv.reader
    for delim in SPLITTERS:
        try:
            rows = list(csv.reader(raw.splitlines(), delimiter=delim))
        except Exception:
            continue
        if len(rows) >= 2 and _looks_like_header(rows[0]):
            cols = _try_header(rows[0])
            if cols:
                records = _collect(rows[1:], cols)
                candidates.append((_score(records), len(records), records))

    # 2) пересборка записей, порванных переводами строк (файл без экранирования)
    lines = raw.splitlines()
    for delim in SPLITTERS:
        if not lines:
            break
        header = [c.strip() for c in lines[0].split(delim)]
        if not _looks_like_header(header):
            continue
        cols = _try_header(header)
        if not cols:
            continue
        ncol = len(header)
        need = max(cols.values()) + 1
        records, merged = [], None
        for ln in lines[1:]:
            if not ln.strip():
                continue
            parts = [p.strip() for p in ln.split(delim)]
            starts_new = len(parts) >= need and any(parts[c] for c in cols.values())
            if starts_new:
                if merged:
                    records.append(merged)
                merged = (parts + [""] * (ncol - len(parts)))[:ncol]
            elif merged is not None:
                idx = cols.get("quest_json", cols.get("raw_response", max(cols.values())))
                merged[idx] += " " + ln.strip()
        if merged:
            records.append(merged)
        records = _collect(records, cols)
        candidates.append((_score(records), len(records), records))

    if not candidates:
        return None
    candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return candidates[0][2]


# ---------------------------------------------------------------- проверка
def check_quest(quest_src, title=""):
    quest = parse_json_response(quest_src) if isinstance(quest_src, str) else quest_src
    if not isinstance(quest, dict):
        print(f"  [{title or 'без названия'}] ОТКЛОНЁН — ответ не является JSON-объектом")
        return False, False
    problems, valid, consistency = _unpack(VALIDATE(quest))
    status = "ПРИНЯТ" if valid else "ОТКЛОНЁН"
    print(f"  [{quest.get('title', title or 'без названия')}] {status}")
    for p in problems or []:
        print(f"      - {p}")
    if valid and consistency is False:
        print("      - согласованность с лором: НЕ пройдена")
    return bool(valid), bool(consistency)


def run_single(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    print(f"Проверка квеста: {path}")
    print(f"Валидатор: {SRC} ({MOD_NAME})")
    valid, consistency = check_quest(json.dumps(data, ensure_ascii=False), os.path.basename(path))
    print()
    print(f"Итог: валидность={valid}, согласованность={consistency}")


def run_csv(path):
    rows = read_csv_flexible(path)
    if rows is None:
        print(f"[!] Не удалось разобрать CSV: {path}")
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            lines = f.read().splitlines()[:3]
        print("    Заголовок и первые строки файла:")
        for ln in lines:
            print("      " + ln[:120])
        print("    Пришлите их — подгоню разбор под ваш формат.")
        return
    stats, detail = {}, []
    parsed = 0
    for r in rows:
        quest = parse_json_response(r["quest_json"])
        if not isinstance(quest, dict):
            valid, consistency, reason = False, False, "ответ не является JSON-объектом"
        else:
            parsed += 1
            problems, valid, consistency = _unpack(VALIDATE(quest))
            reason = "; ".join(problems) if problems else ""
        st = stats.setdefault(r["model"], [0, 0, 0])
        st[0] += 1; st[1] += int(bool(valid)); st[2] += int(bool(consistency))
        if not valid:
            t = quest.get("title", r["title"] or "?") if isinstance(quest, dict) else (r["title"] or "?")
            detail.append((r["model"], t, reason))
    if parsed == 0 and len(rows) > 0:
        print(f"[!] Записей прочитано: {len(rows)}, но ни один JSON не распознан.")
        print("    Скорее всего, JSON лежит в колонке с неожиданным именем.")
        print("    Пришлите первые две строки файла — подгоню разбор.")
        return
    print(f"Проверка прогона: {path} ({len(rows)} записей)")
    print(f"Валидатор: {SRC} ({MOD_NAME})")
    print()
    print("Сводка по моделям:")
    print(f"  {'Модель':<12}{'Квестов':>8}{'Валидных':>10}{'Согласов.':>11}{'Валидность':>12}{'Соглас.':>9}")
    for m, (n, v, c) in sorted(stats.items()):
        print(f"  {m:<12}{n:>8}{v:>10}{c:>11}{v / n * 100:>11.0f}%{c / n * 100:>8.0f}%")
    if detail:
        print()
        print("Отклонённые квесты:")
        for m, t, reason in detail[:20]:
            print(f"  [{m}] {t}: {reason}")
        if len(detail) > 20:
            print(f"  ... и ещё {len(detail) - 20} шт.")


def main():
    global VALIDATE
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)
    src = "auto"
    if "--src" in sys.argv:
        i = sys.argv.index("--src")
        if i + 1 < len(sys.argv):
            src = sys.argv[i + 1].lower()
            del sys.argv[i:i + 2]
            if src not in SOURCES:
                print(f"[!] Неизвестный источник: {src} (доступно: yandex, gigachat)")
                sys.exit(1)
    VALIDATE, fname = init_validator(src)
    if VALIDATE is None:
        print(f"[!] В модуле {MOD_NAME} не найдена функция валидации.")
        print("    Пришлите список функций модуля — укажу нужную.")
        sys.exit(1)
    path = sys.argv[1]
    if not os.path.exists(path):
        print(f"Файл не найден: {path}")
        sys.exit(1)
    if path.lower().endswith(".csv"):
        run_csv(path)
    else:
        run_single(path)


if __name__ == "__main__":
    main()

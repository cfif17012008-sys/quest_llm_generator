# -*- coding: utf-8 -*-
"""
common_core.py — общий модуль конвейера генерации игровых квестов.

Сюда вынесено всё общее для трёх моделей (YandexGPT, Qwen, GigaChat):
- списки мира (типы квестов, локации, заказчики, сложность);
- единый системный и пользовательский промпт (с лором мира);
- единые сценарии эксперимента (одинаковый порядок параметров для всех моделей);
- единый валидатор (полнота структуры + согласованность с миром);
- единая ROUGE-L (цель квеста против эталонной цели его типа);
- единый mock-режим и запись CSV.

Скрипты quest_yandex.py и quest_gigachat.py содержат только подключение
к API своего провайдера — метрики разных прогонов сравнимы напрямую.
"""

import csv
import json
import re
import time
from pathlib import Path

# ----------------------------- Конфигурация --------------------------------

RESULTS_DIR = Path("results")
QUESTS_CSV = RESULTS_DIR / "quests.csv"
SUMMARY_CSV = RESULTS_DIR / "summary.csv"

MAX_ATTEMPTS = 3      # единое число попыток для всех моделей
TEMPERATURE = 0.8     # единая температура для всех моделей
MAX_TOKENS = 1500

QUEST_TYPES = [
    "сбор предметов", "устранение угрозы", "расследование",
    "сопровождение", "социальный конфликт",
]
LOCATIONS = [
    "Деревня Приречье", "Тёмный лес", "Руины крепости",
    "Старые шахты", "Монастырь Утреннего Света", "Тракт Мёрден",
]
QUEST_GIVERS = [
    "Мастер Толдан", "Глава гильдии Лоран", "Отшельница Мэра",
    "Капитан Ирвен", "Шахтёр Гром", "Брат Ансельм",
]
DIFFICULTIES = ["низкая", "средняя", "высокая"]

WORLD_LORE = (
    "Сеттинг: фэнтезийное королевство Элдария. "
    "Известные локации: Деревня Приречье (рыбацкая деревня на реке Тихой), "
    "Тёмный лес (древний лес с руинами эльфийской башни), "
    "Руины крепости (развалины форта времён Первой войны), "
    "Старые шахты (заброшенные серебряные копи), "
    "Монастырь Утреннего Света (обитель монахов-целителей), "
    "Тракт Мёрден (торговая дорога между двумя городами). "
    "Известные персонажи: Мастер Толдан (кузнец деревни Приречье), "
    "Глава гильдии Лоран (глава гильдии искателей приключений), "
    "Отшельница Мэра (затворница, сведущая в травничестве), "
    "Капитан Ирвен (командир стражи), "
    "Шахтёр Гром (старый рудокоп), "
    "Брат Ансельм (монах Монастыря Утреннего Света). "
    "Персонажей и локаций, не входящих в этот список, в мире не существует."
)

REQUIRED_FIELDS = [
    "title", "backstory", "objective", "quest_giver", "location",
    "steps", "branches", "rewards", "npc_dialogue", "activation_condition",
]

SCHEMA_HINT = (
    "Формат JSON: "
    "title (строка), backstory (строка), objective (строка), "
    "quest_giver (строка), location (строка), "
    "steps (массив объектов с полями description и transition_condition), "
    "branches (массив объектов с полями condition и outcome), "
    "rewards (массив строк), npc_dialogue (массив из 2-3 реплик), "
    "activation_condition (строка). "
    "steps: минимум 2 элемента. branches: минимум 2 ветки. rewards: минимум 1 награда."
)

SYSTEM_PROMPT = (
    "Ты — геймдизайнер текстовых RPG-квестов. "
    "Твоя задача — сгенерировать ОДИН квест строго в формате JSON: "
    "без пояснений, без markdown-разметки и без обратных кавычек. "
    "Пиши только на русском языке."
)

REFERENCE_OBJECTIVES = {
    "сбор предметов": "Собрать пять древних реликвий в окрестностях деревни и передать их заказчику.",
    "устранение угрозы": "Найти источник опасности и уничтожить его, обеспечив безопасность поселения.",
    "расследование": "Собрать улики, вычислить виновника странных происшествий и доложить заказчику.",
    "сопровождение": "Довести караван или путника до пункта назначения, отбив атаки разбойников.",
    "социальный конфликт": "Разрешить конфликт между двумя группами жителей, добившись примирения сторон.",
}

QUEST_FIELDS = ["model", "quest_type", "location", "quest_giver", "difficulty",
                "attempts", "latency_s", "json_valid", "all_fields",
                "world_consistent", "rouge_l", "title", "quest_json",
                "raw_response", "problems"]
SUMMARY_FIELDS = ["model", "total", "json_valid_pct", "all_fields_pct",
                  "world_consistent_pct", "mean_rouge_l", "mean_latency_s"]


def build_user_prompt(quest_type, location, quest_giver, difficulty):
    """Единый пользовательский промпт для всех моделей (с лором мира)."""
    lines = [
        "Сгенерируй игровой квест по параметрам:",
        "- тип квеста: " + quest_type,
        "- локация: " + location,
        "- заказчик квеста: " + quest_giver,
        "- сложность: " + difficulty,
        WORLD_LORE,
        "Требования: квест должен происходить в указанной локации, "
        "заказчиком должен быть указанный персонаж; не изобретай новых "
        "локаций и персонажей; квест не должен противоречить сам себе.",
        SCHEMA_HINT,
        "Ответ дай только JSON.",
    ]
    return "\n".join(lines)


def build_scenarios(n=20):
    """Единые сценарии: одинаковый порядок параметров для всех моделей."""
    return [
        {
            "index": i,
            "quest_type": QUEST_TYPES[i % len(QUEST_TYPES)],
            "location": LOCATIONS[i % len(LOCATIONS)],
            "quest_giver": QUEST_GIVERS[i % len(QUEST_GIVERS)],
            "difficulty": DIFFICULTIES[i % len(DIFFICULTIES)],
        }
        for i in range(n)
    ]


def parse_json_response(text):
    """Извлекает первый JSON-объект из ответа модели (устойчиво к преамбуле и ```)."""
    if not text:
        return None
    text = re.sub(r"```(?:json)?", "", text)
    match = re.search(r"\{", text)
    if not match:
        return None
    depth, start = 0, match.start()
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

# ----------------------------- Единый валидатор -----------------------------

def check_all_fields(quest):
    """Полнота структуры: все 10 полей присутствуют и имеют корректные типы."""
    problems = []
    if not isinstance(quest, dict):
        return False, ["ответ не является JSON-объектом"]
    for f in REQUIRED_FIELDS:
        if f not in quest or quest[f] in (None, "", [], {}):
            problems.append(f"нет поля: {f}")
    if problems:
        return False, problems
    for f in ("title", "backstory", "objective", "quest_giver",
              "location", "activation_condition"):
        if not isinstance(quest[f], str) or not quest[f].strip():
            problems.append(f"поле {f} не является непустой строкой")
    for f in ("steps", "branches", "rewards", "npc_dialogue"):
        if not isinstance(quest[f], list):
            problems.append(f"поле {f} не является списком")
    return not problems, problems


def check_world_consistency(quest, scenario=None):
    """Согласованность с миром: заказчик и локация совпадают со сценарием
    (если он задан) или принадлежат спискам мира; шаги и ветки корректны."""
    problems = []
    giver = str(quest.get("quest_giver", ""))
    loc = str(quest.get("location", ""))
    if scenario is not None:
        if giver != scenario["quest_giver"]:
            problems.append(f"заказчик не совпадает с заданным: {giver} "
                            f"вместо {scenario['quest_giver']}")
        if loc != scenario["location"]:
            problems.append(f"локация не совпадает с заданной: {loc} "
                            f"вместо {scenario['location']}")
    else:
        if giver and giver not in QUEST_GIVERS:
            problems.append(f"неизвестный заказчик: {giver}")
        if loc and loc not in LOCATIONS:
            problems.append(f"неизвестная локация: {loc}")
    steps = quest.get("steps")
    if not isinstance(steps, list) or len(steps) < 2:
        problems.append("меньше двух шагов")
    else:
        for s in steps:
            if not isinstance(s, dict) or "description" not in s or "transition_condition" not in s:
                problems.append("шаг без поля description или transition_condition")
                break
    branches = quest.get("branches")
    if not isinstance(branches, list) or len(branches) < 2:
        problems.append("меньше двух веток")
    else:
        for b in branches:
            if not isinstance(b, dict) or "condition" not in b or "outcome" not in b:
                problems.append("ветка без поля condition или outcome")
                break
    return not problems, problems


def full_report(quest, scenario=None):
    """Единая проверка квеста: три флага + список проблем."""
    if not isinstance(quest, dict):
        return {"json_valid": False, "all_fields": False,
                "world_consistent": False,
                "problems": ["ответ не является JSON-объектом"]}
    fields_ok, f_prob = check_all_fields(quest)
    world_ok, w_prob = check_world_consistency(quest, scenario)
    return {"json_valid": True, "all_fields": fields_ok,
            "world_consistent": world_ok, "problems": f_prob + w_prob}


def validate_quest(quest, scenario=None):
    """Краткая форма для внешних проверок: (problems, json_valid, world_consistent)."""
    r = full_report(quest, scenario)
    return r["problems"], r["json_valid"], r["world_consistent"]

# ----------------------------- Единая ROUGE-L -------------------------------

def _tokenize(text):
    return re.findall("[а-яёa-z0-9]+", (text or "").lower())


def _lcs_len(a, b):
    m, n = len(a), len(b)
    prev = [0] * (n + 1)
    for i in range(1, m + 1):
        cur = [0] * (n + 1)
        for j in range(1, n + 1):
            cur[j] = prev[j - 1] + 1 if a[i - 1] == b[j - 1] else max(prev[j], cur[j - 1])
        prev = cur
    return prev[n]


def rouge_l(hyp, ref):
    """ROUGE-L (F1 по LCS на словах) — единая формула для всех моделей."""
    a, b = _tokenize(hyp), _tokenize(ref)
    if not a or not b:
        return 0.0
    lcs = _lcs_len(a, b)
    p, r = lcs / len(a), lcs / len(b)
    return 2 * p * r / (p + r) if p + r else 0.0


def rouge_for_quest(quest, scenario):
    """Похожесть цели квеста на эталонную цель его типа — единая метрика."""
    if not isinstance(quest, dict):
        return 0.0
    return rouge_l(quest.get("objective", ""),
                   REFERENCE_OBJECTIVES.get(scenario["quest_type"], ""))

# ----------------------------- Mock-режим -----------------------------------

def mock_quest(scenario):
    """Заглушка: каждая пятая запись (index % 5 == 4) — «битый» ответ
    с несуществующим заказчиком. Одинакова для всех моделей."""
    i = scenario.get("index", 0)
    broken = (i % 5 == 4)
    giver = "Лунный Пастух" if broken else scenario["quest_giver"]
    loc = scenario["location"]
    quest = {
        "title": f"Тень над {loc}",
        "backstory": (f"В окрестностях {loc} участились странные происшествия, "
                      f"и {giver} готов оплатить помощь путника."),
        "objective": "Выяснить источник опасности и устранить его.",
        "quest_giver": giver,
        "location": loc,
        "steps": [
            {"description": "Осмотреть место происшествия",
             "transition_condition": "найдена улика"},
            {"description": "Обезвредить источник угрозы",
             "transition_condition": "угроза устранена"},
        ],
        "branches": [
            {"condition": "решение силовое", "outcome": "репутация стражи растёт"},
            {"condition": "решение мирное", "outcome": "репутация гильдии растёт"},
        ],
        "rewards": ["золото", "репутация"],
        "npc_dialogue": ["Путник, мне нужна твоя помощь.",
                         "Ты справился лучше, чем я надеялся."],
        "activation_condition": "после завершения первого сюжетного задания",
    }
    return quest, broken

# ----------------------------- Основной конвейер ----------------------------

def build_row(model_key, scenario, quest, raw, attempts, latency):
    report = full_report(quest, scenario)
    rouge = rouge_for_quest(quest, scenario) if report["json_valid"] else 0.0
    return {
        "model": model_key,
        "quest_type": scenario["quest_type"],
        "location": scenario["location"],
        "quest_giver": scenario["quest_giver"],
        "difficulty": scenario["difficulty"],
        "attempts": attempts,
        "latency_s": round(latency, 2),
        "json_valid": report["json_valid"],
        "all_fields": report["all_fields"],
        "world_consistent": report["world_consistent"],
        "rouge_l": round(rouge, 4),
        "title": quest.get("title", "") if report["json_valid"] else "",
        "quest_json": json.dumps(quest, ensure_ascii=False) if report["json_valid"] else "",
        "raw_response": raw,
        "problems": "; ".join(report["problems"]),
    }


def run_generation(model_key, call_fn, scenarios, mock=False):
    """Единый цикл: генерация с повторами, валидация, метрики.
    call_fn(system_prompt, user_prompt) -> текст ответа модели."""
    rows = []
    for sc in scenarios:
        prompt = build_user_prompt(sc["quest_type"], sc["location"],
                                   sc["quest_giver"], sc["difficulty"])
        if mock:
            quest, _ = mock_quest(sc)
            raw = json.dumps(quest, ensure_ascii=False)
            attempts, latency, parsed = 1, 0.0, quest
        else:
            attempts, raw, parsed = 0, "", None
            t0 = time.time()
            while attempts < MAX_ATTEMPTS:
                attempts += 1
                try:
                    raw = call_fn(SYSTEM_PROMPT, prompt) if call_fn else ""
                except Exception as exc:
                    print(f"  [{model_key}] сценарий {sc['index'] + 1}: ошибка API — {exc}")
                    raw = ""
                parsed = parse_json_response(raw)
                if parsed is not None:
                    break
            latency = round(time.time() - t0, 2)
        row = build_row(model_key, sc, parsed, raw, attempts, latency)
        rows.append(row)
        print(f"  [{model_key}] {sc['index'] + 1}/{len(scenarios)}: "
              f"valid={row['json_valid']}, fields={row['all_fields']}, "
              f"world={row['world_consistent']}, {row['latency_s']}s")
    return rows


def aggregate(rows):
    stats = {}
    for row in rows:
        s = stats.setdefault(row["model"], {"total": 0, "json_valid": 0,
                                            "all_fields": 0, "world_consistent": 0,
                                            "rouge_sum": 0.0, "latency_sum": 0.0})
        s["total"] += 1
        s["json_valid"] += int(bool(row["json_valid"]))
        s["all_fields"] += int(bool(row["all_fields"]))
        s["world_consistent"] += int(bool(row["world_consistent"]))
        s["rouge_sum"] += float(row["rouge_l"])
        s["latency_sum"] += float(row["latency_s"])
    out = []
    for model, s in stats.items():
        n = s["total"]
        out.append({"model": model, "total": n,
                    "json_valid_pct": round(100 * s["json_valid"] / n, 1),
                    "all_fields_pct": round(100 * s["all_fields"] / n, 1),
                    "world_consistent_pct": round(100 * s["world_consistent"] / n, 1),
                    "mean_rouge_l": round(s["rouge_sum"] / n, 4),
                    "mean_latency_s": round(s["latency_sum"] / n, 2)})
    return out


def _append_csv(path, fieldnames, rows):
    RESULTS_DIR.mkdir(exist_ok=True)
    new_file = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        if new_file:
            writer.writeheader()
        writer.writerows(rows)


def write_results(rows):
    """Дописывает прогоны в results/quests.csv и сводку в results/summary.csv.
    Файлы дозаписываются: результаты разных моделей накапливаются и
    различаются колонкой model — перезаписи данных нет."""
    _append_csv(QUESTS_CSV, QUEST_FIELDS, rows)
    summary = aggregate(rows)
    _append_csv(SUMMARY_CSV, SUMMARY_FIELDS, summary)
    return summary


def print_summary(summary):
    print("")
    print("Сводка по моделям:")
    for s in summary:
        print(f"  {s['model']}: total={s['total']}, json_valid={s['json_valid_pct']}%, "
              f"all_fields={s['all_fields_pct']}%, "
              f"world_consistent={s['world_consistent_pct']}%, "
              f"mean_rouge_l={s['mean_rouge_l']}, mean_latency={s['mean_latency_s']}с")
    print("")
    print("Файлы: results/quests.csv, results/summary.csv")
    print("Значения json_valid_pct / all_fields_pct / world_consistent_pct / "
          "mean_rouge_l перенесите в таблицу 3.1; выводы о лучшей модели "
          "сформулируйте строго по этим числам.")

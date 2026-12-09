# -*- coding: utf-8 -*-
"""Генератор игровых квестов для сравнения LLM.

Модели: YandexGPT и Qwen (обе через Yandex AI Studio).
Запуск:
    python quest_yandex.py                 # реальный прогон
    python quest_yandex.py --mock          # отладочный прогон без ключей
    python quest_yandex.py --models qwen   # только указанные модели
Результаты: results/quests.csv и results/summary.csv
"""

import argparse
import csv
import json
import os
import re
import sys
import time
from pathlib import Path

RESULTS_DIR = Path("results")
QUESTS_CSV = RESULTS_DIR / "quests.csv"
SUMMARY_CSV = RESULTS_DIR / "summary.csv"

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
    "activation_condition (строка)."
)

SYSTEM_PROMPT = (
    "Ты — генератор квестов для фэнтезийной RPG. "
    "Отвечай строго одним валидным JSON-объектом: без пояснений, "
    "без markdown-разметки и без обратных кавычек."
)

REFERENCE_OBJECTIVES = {
    "сбор предметов": "Собрать пять древних реликвий в окрестностях деревни и передать их заказчику.",
    "устранение угрозы": "Найти источник опасности и уничтожить его, обеспечив безопасность поселения.",
    "расследование": "Собрать улики, вычислить виновника странных происшествий и доложить заказчику.",
    "сопровождение": "Довести караван или путника до пункта назначения, отбив атаки разбойников.",
    "социальный конфликт": "Разрешить конфликт между двумя группами жителей, добившись примирения сторон.",
}

MODELS = {
    "yandexgpt": {"provider": "yandex", "id": "yandexgpt/latest"},
    "qwen": {"provider": "yandex", "id": "qwen3.6-35b-a3b"},
}

REQUIRED_ENV = {
    "yandex": ["YC_API_KEY", "YC_FOLDER_ID"],
}

MAX_ATTEMPTS = 2

_clients = {}


def build_user_prompt(quest_type, location, quest_giver, difficulty):
    lines = [
        "Сгенерируй игровой квест по параметрам:",
        "- тип квеста: " + quest_type,
        "- локация: " + location,
        "- заказчик квеста: " + quest_giver,
        "- сложность: " + difficulty,
        WORLD_LORE,
        "Требования: квест должен происходить в указанной локации, "
        "заказчиком должен быть указанный персонаж; не изобретай новых "
        "локаций и персонажей.",
        SCHEMA_HINT,
        "Ответ дай только JSON.",
    ]
    return "\n".join(lines)


def build_scenarios():
    scenarios = []
    for i in range(20):
        scenarios.append({
            "index": i,
            "quest_type": QUEST_TYPES[i % len(QUEST_TYPES)],
            "location": LOCATIONS[i % len(LOCATIONS)],
            "quest_giver": QUEST_GIVERS[i % len(QUEST_GIVERS)],
            "difficulty": DIFFICULTIES[i % len(DIFFICULTIES)],
        })
    return scenarios


def get_client(provider):
    if provider in _clients:
        return _clients[provider]
    if provider == "yandex":
        from openai import OpenAI
        client = OpenAI(
            api_key=os.environ["YC_API_KEY"],
            base_url="https://openai-compat.ai.api.cloud.yandex.net/v1",
        )
    else:
        raise ValueError("Неизвестный провайдер: " + provider)
    _clients[provider] = client
    return client


def call_model(model_key, system_prompt, user_prompt):
    info = MODELS[model_key]
    provider = info["provider"]
    if provider == "yandex":
        client = get_client(provider)
        model_uri = "gpt://" + os.environ["YC_FOLDER_ID"] + "/" + info["id"]
        response = client.chat.completions.create(
            model=model_uri,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.7,
        )
        return response.choices[0].message.content
    raise ValueError("Неизвестный провайдер: " + provider)


def parse_json_response(text):
    if not text:
        return None
    cleaned = text.strip()
    cleaned = cleaned.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError:
            return None
    return None


def check_all_fields(quest):
    for field in REQUIRED_FIELDS:
        if field not in quest:
            return False
    for field in ("title", "backstory", "objective", "quest_giver",
                  "location", "activation_condition"):
        value = quest.get(field)
        if not isinstance(value, str) or not value.strip():
            return False
    if not isinstance(quest.get("steps"), list) or not quest["steps"]:
        return False
    if not isinstance(quest.get("branches"), list) or not quest["branches"]:
        return False
    if not isinstance(quest.get("rewards"), list) or not quest["rewards"]:
        return False
    if not isinstance(quest.get("npc_dialogue"), list) or not quest["npc_dialogue"]:
        return False
    return True


def check_world_consistency(quest, scenario):
    if quest.get("quest_giver") != scenario["quest_giver"]:
        return False
    if quest.get("location") != scenario["location"]:
        return False
    for step in quest.get("steps", []):
        if not isinstance(step, dict):
            return False
        if "description" not in step or "transition_condition" not in step:
            return False
    return True


def _tokenize(text):
    return re.findall("[а-яёa-z0-9]+", (text or "").lower())


def _lcs_len(a, b):
    m, n = len(a), len(b)
    prev = [0] * (n + 1)
    for i in range(1, m + 1):
        cur = [0] * (n + 1)
        for j in range(1, n + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
            else:
                cur[j] = max(prev[j], cur[j - 1])
        prev = cur
    return prev[n]


def rouge_l(hyp, ref):
    a = _tokenize(hyp)
    b = _tokenize(ref)
    if not a or not b:
        return 0.0
    lcs = _lcs_len(a, b)
    p = lcs / len(a)
    r = lcs / len(b)
    if p + r == 0:
        return 0.0
    return 2 * p * r / (p + r)


def build_row(model_key, scenario, quest, raw, attempts, latency):
    valid = quest is not None
    fields = valid and check_all_fields(quest)
    world = valid and check_world_consistency(quest, scenario)
    rouge = 0.0
    if valid:
        rouge = rouge_l(quest.get("objective", ""),
                        REFERENCE_OBJECTIVES.get(scenario["quest_type"], ""))
    return {
        "model": model_key,
        "quest_type": scenario["quest_type"],
        "location": scenario["location"],
        "quest_giver": scenario["quest_giver"],
        "difficulty": scenario["difficulty"],
        "attempts": attempts,
        "latency_s": round(latency, 2),
        "json_valid": valid,
        "all_fields": fields,
        "world_consistent": world,
        "rouge_l": round(rouge, 4),
        "title": quest.get("title", "") if valid else "",
        "quest_json": json.dumps(quest, ensure_ascii=False) if valid else "",
        "raw_response": raw,
    }


def mock_quest(scenario):
    i = scenario["index"]
    broken = i % 6 in (4, 5)
    if broken:
        loc = "Старые шахты" if i % 2 == 0 else "Руины крепости"
        giver = "Странник Эльд"
    else:
        loc = scenario["location"]
        giver = scenario["quest_giver"]
    quest = {
        "title": "Тень над " + loc,
        "backstory": ("В окрестностях " + loc + " участились странные "
                      "происшествия, и " + giver + " готов оплатить помощь путника."),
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


def run_mock(scenarios):
    print("=== Модель: mock (отладочный режим) ===")
    rows = []
    for scenario in scenarios:
        quest, broken = mock_quest(scenario)
        raw = json.dumps(quest, ensure_ascii=False)
        row = build_row("mock", scenario, quest, raw, 1, 0.0)
        rows.append(row)
        print("[mock] сценарий {}: valid=True, fields=True, world={}, 0.0s".format(
            scenario["index"] + 1, row["world_consistent"]))
    return rows


def run_real_scenario(model_key, scenario):
    user_prompt = build_user_prompt(
        scenario["quest_type"], scenario["location"],
        scenario["quest_giver"], scenario["difficulty"])
    last_raw = ""
    last_error = ""
    attempts = 0
    for _ in range(MAX_ATTEMPTS):
        attempts += 1
        try:
            start = time.perf_counter()
            raw = call_model(model_key, SYSTEM_PROMPT, user_prompt)
            latency = time.perf_counter() - start
        except Exception as e:
            last_error = "ошибка API — " + str(e)
            print("[{}] сценарий {}: {}".format(
                model_key, scenario["index"] + 1, last_error))
            continue
        last_raw = raw if raw else ""
        quest = parse_json_response(last_raw)
        if quest is None:
            last_error = ""
            continue
        return build_row(model_key, scenario, quest, last_raw, attempts, latency)
    raw_out = last_raw if last_raw else last_error
    return build_row(model_key, scenario, None, raw_out, attempts, 0.0)


def run_real_model(model_key, scenarios):
    print("=== Модель: {} ===".format(model_key))
    rows = []
    for scenario in scenarios:
        row = run_real_scenario(model_key, scenario)
        rows.append(row)
        print("[{}] {}/20: valid={}, fields={}, world={}, {}s".format(
            model_key, scenario["index"] + 1,
            row["json_valid"], row["all_fields"], row["world_consistent"],
            row["latency_s"]))
    return rows


def aggregate(rows):
    stats = {}
    for row in rows:
        model = row["model"]
        s = stats.setdefault(model, {
            "total": 0, "json_valid": 0, "all_fields": 0,
            "world_consistent": 0, "rouge_sum": 0.0, "latency_sum": 0.0,
        })
        s["total"] += 1
        if row["json_valid"]:
            s["json_valid"] += 1
        if row["all_fields"]:
            s["all_fields"] += 1
        if row["world_consistent"]:
            s["world_consistent"] += 1
        s["rouge_sum"] += float(row["rouge_l"])
        s["latency_sum"] += float(row["latency_s"])
    summary_rows = []
    for model, s in stats.items():
        total = s["total"]
        summary_rows.append({
            "model": model,
            "total": total,
            "json_valid_pct": round(100.0 * s["json_valid"] / total, 1),
            "all_fields_pct": round(100.0 * s["all_fields"] / total, 1),
            "world_consistent_pct": round(100.0 * s["world_consistent"] / total, 1),
            "mean_rouge_l": round(s["rouge_sum"] / total, 4),
            "mean_latency_s": round(s["latency_sum"] / total, 2),
        })
    return summary_rows


def write_csvs(rows, summary_rows):
    RESULTS_DIR.mkdir(exist_ok=True)
    fieldnames = ["model", "quest_type", "location", "quest_giver",
                  "difficulty", "attempts", "latency_s", "json_valid",
                  "all_fields", "world_consistent", "rouge_l", "title",
                  "quest_json", "raw_response"]
    with open(QUESTS_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    summary_fields = ["model", "total", "json_valid_pct", "all_fields_pct",
                      "world_consistent_pct", "mean_rouge_l", "mean_latency_s"]
    with open(SUMMARY_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=summary_fields)
        writer.writeheader()
        writer.writerows(summary_rows)


def main():
    parser = argparse.ArgumentParser(description="Сравнение LLM в генерации квестов")
    parser.add_argument("--mock", action="store_true",
                        help="отладочный прогон без обращения к API")
    parser.add_argument("--models", default="",
                        help="модели через запятую: yandexgpt,qwen")
    args = parser.parse_args()

    scenarios = build_scenarios()

    if args.mock:
        rows = run_mock(scenarios)
    else:
        if args.models.strip():
            requested = [m.strip() for m in args.models.split(",") if m.strip()]
            unknown = [m for m in requested if m not in MODELS]
            if unknown:
                print("Неизвестные модели: {}. Доступны: {}".format(
                    ", ".join(unknown), ", ".join(MODELS)))
                sys.exit(1)
        else:
            requested = list(MODELS)

        available = []
        missing = []
        for m in requested:
            provider = MODELS[m]["provider"]
            if all(os.environ.get(k) for k in REQUIRED_ENV[provider]):
                available.append(m)
            else:
                missing.append(m)
        if missing:
            print("Нет ключей для: {}. Задайте переменные окружения "
                  "или запустите с --mock.".format(", ".join(missing)))
        if not available:
            print("Нет ключей ни для одной модели. "
                  "Задайте переменные окружения или запустите с --mock.")
            sys.exit(1)

        rows = []
        for m in available:
            rows.extend(run_real_model(m, scenarios))

    summary_rows = aggregate(rows)
    write_csvs(rows, summary_rows)

    print("")
    print("Сводка по моделям:")
    for s in summary_rows:
        print("  {}: total={}, json_valid={}%, all_fields={}%, "
              "world_consistent={}%, mean_rouge_l={}, mean_latency={}с".format(
                  s["model"], s["total"], s["json_valid_pct"],
                  s["all_fields_pct"], s["world_consistent_pct"],
                  s["mean_rouge_l"], s["mean_latency_s"]))
    print("")
    print("Файлы: {}, {}".format(QUESTS_CSV, SUMMARY_CSV))
    print("Значения json_valid_pct / all_fields_pct / world_consistent_pct / "
          "mean_rouge_l перенесите в таблицу 3.1; выводы о лучшей модели "
          "сформулируйте по этим числам.")


if __name__ == "__main__":
    main()

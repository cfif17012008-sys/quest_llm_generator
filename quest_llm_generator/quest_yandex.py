# -*- coding: utf-8 -*-
"""
quest_yandex.py — прогон YandexGPT и Qwen через общий конвейер (common_core).

Все общие части (промпты, сценарии, валидатор, ROUGE-L, mock, CSV) живут
в common_core.py, поэтому метрики сравнимы с прогоном GigaChat напрямую.

Запуск:
    python quest_yandex.py --mock
    python quest_yandex.py --models yandexgpt qwen
    python quest_yandex.py --demo
"""

import argparse
import json
import os
import sys

from common_core import (DIFFICULTIES, LOCATIONS, MAX_TOKENS, QUEST_GIVERS,
                         QUEST_TYPES, SYSTEM_PROMPT, TEMPERATURE,
                         validate_quest, build_scenarios, build_user_prompt,
                         mock_quest, parse_json_response, print_summary,
                         run_generation, write_results)

MODELS = {"yandexgpt": "yandexgpt/latest", "qwen": "qwen3.6-35b-a3b"}
REQUIRED_KEYS = {"yandexgpt": ["YC_API_KEY", "YC_FOLDER_ID"],
                 "qwen": ["YC_API_KEY", "YC_FOLDER_ID"]}
YC_BASE_URL = "https://ai.api.cloud.yandex.net/v1"

# Qwen3.6 — «рассуждающая» модель: по умолчанию расходует токены на внутренние
# размышления (reasoning_content), и при лимите 1500 до ответа дело не доходит
# (content приходит пустым). Для Qwen отключаем размышления
# (reasoning_effort="none") и даём увеличенный лимит на сам ответ JSON.
QWEN_MAX_TOKENS = 4000

_yc_client = None


def get_yc_client():
    """OpenAI-совместимый клиент Яндекса: один ключ закрывает YandexGPT и Qwen."""
    global _yc_client
    if _yc_client is None:
        from openai import OpenAI
        _yc_client = OpenAI(api_key=os.environ["YC_API_KEY"],
                            base_url=YC_BASE_URL,
                            project=os.environ["YC_FOLDER_ID"])
    return _yc_client


def make_call_fn(model_key):
    model_id = MODELS[model_key]

    def call_fn(system_prompt, user_prompt):
        client = get_yc_client()
        uri = f"gpt://{os.environ['YC_FOLDER_ID']}/{model_id}"
        params = dict(
            model=uri,
            messages=[{"role": "system", "content": system_prompt},
                      {"role": "user", "content": user_prompt}],
            temperature=TEMPERATURE,
            max_tokens=QWEN_MAX_TOKENS if model_id.startswith("qwen") else MAX_TOKENS,
        )
        if model_id.startswith("qwen"):
            params["reasoning_effort"] = "none"  # отключение размышлений Qwen
        resp = client.chat.completions.create(**params)
        return resp.choices[0].message.content or ""

    return call_fn


def run_experiment(mock, models=None):
    scenarios = build_scenarios(20)
    if mock:
        print("\n=== Модель: mock ===")
        rows = run_generation("mock", None, scenarios, mock=True)
        print_summary(write_results(rows))
        return
    for key in models:
        print(f"\n=== Модель: {key} ===")
        rows = run_generation(key, make_call_fn(key), scenarios)
        print_summary(write_results(rows))


# ----------------------------- Gradio-демо ----------------------------------

def demo_generate(quest_type, location, giver, difficulty, model_choice):
    if os.environ.get("YC_API_KEY") and model_choice in MODELS:
        raw = make_call_fn(model_choice)(
            SYSTEM_PROMPT,
            build_user_prompt(quest_type, location, giver, difficulty))
    else:
        sc = {"index": 0, "quest_type": quest_type, "location": location,
              "quest_giver": giver, "difficulty": difficulty}
        quest, _ = mock_quest(sc)
        raw = json.dumps(quest, ensure_ascii=False)
    parsed = parse_json_response(raw)
    if not parsed:
        return "Модель вернула невалидный JSON — попробуйте ещё раз.", raw
    return json.dumps(parsed, ensure_ascii=False, indent=2), raw


def run_demo():
    import gradio as gr
    iface = gr.Interface(
        fn=demo_generate,
        inputs=[
            gr.Dropdown(QUEST_TYPES, label="Тип квеста"),
            gr.Dropdown(LOCATIONS, label="Локация"),
            gr.Dropdown(QUEST_GIVERS, label="Заказчик"),
            gr.Dropdown(DIFFICULTIES, label="Сложность"),
            gr.Dropdown(list(MODELS.keys()), value="qwen", label="Модель"),
        ],
        outputs=[gr.Textbox(label="Квест (JSON)"), gr.Textbox(label="Сырой ответ модели")],
        title="Генератор квестов RPG — сравнение LLM",
    )
    iface.launch()


def main():
    parser = argparse.ArgumentParser(description="Прогон YandexGPT/Qwen (общий конвейер)")
    parser.add_argument("--mock", action="store_true", help="отладка без API-ключей")
    parser.add_argument("--demo", action="store_true", help="Gradio-интерфейс")
    parser.add_argument("--models", nargs="*", choices=list(MODELS.keys()),
                        help="подмножество моделей, напр.: --models qwen")
    args = parser.parse_args()

    if args.demo:
        run_demo()
        return
    if args.mock:
        run_experiment(mock=True)
        return

    missing_models = [m for m, keys in REQUIRED_KEYS.items()
                      if not all(os.getenv(k) for k in keys)]
    wanted = args.models or list(MODELS.keys())
    active = [m for m in wanted if m not in missing_models]
    skipped = [m for m in wanted if m in missing_models]
    if not active:
        print("Нет ключей ни для одной модели. Задайте переменные окружения "
              "или запустите с --mock.")
        sys.exit(1)
    if skipped:
        print(f"Пропущены модели без ключей: {', '.join(skipped)}")
    run_experiment(mock=False, models=active)


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
quest_gigachat.py — прогон GigaChat через общий конвейер (common_core).

Все общие части (промпты, сценарии, валидатор, ROUGE-L, mock, CSV) живут
в common_core.py, поэтому метрики сравнимы с прогоном YandexGPT/Qwen напрямую.

Запуск:
    python quest_gigachat.py --mock
    python quest_gigachat.py
    python quest_gigachat.py --models gigachat
"""

import argparse
import os
import sys

from common_core import (TEMPERATURE, validate_quest, build_scenarios, print_summary,
                         run_generation, write_results)

MODELS = {"gigachat": {"provider": "gigachat", "id": "GigaChat-2"}}
REQUIRED_ENV = {"gigachat": ["GIGACHAT_CREDENTIALS"]}

_clients = {}


def get_client():
    if "gigachat" not in _clients:
        from gigachat import GigaChat
        _clients["gigachat"] = GigaChat(
            credentials=os.environ["GIGACHAT_CREDENTIALS"],
            model=MODELS["gigachat"]["id"],
            verify_ssl_certs=False,
        )
    return _clients["gigachat"]


def call_fn(system_prompt, user_prompt):
    from gigachat.models import Chat, Messages, MessagesRole
    payload = Chat(messages=[
        Messages(role=MessagesRole.SYSTEM, content=system_prompt),
        Messages(role=MessagesRole.USER, content=user_prompt),
    ], temperature=TEMPERATURE)
    response = get_client().chat(payload)
    return response.choices[0].message.content


def run_experiment(mock, models=None):
    scenarios = build_scenarios(20)
    if mock:
        print("\n=== Модель: mock ===")
        rows = run_generation("mock", None, scenarios, mock=True)
        print_summary(write_results(rows))
        return
    for key in models:
        print(f"\n=== Модель: {key} ===")
        rows = run_generation(key, call_fn, scenarios)
        print_summary(write_results(rows))


def main():
    parser = argparse.ArgumentParser(description="Прогон GigaChat (общий конвейер)")
    parser.add_argument("--mock", action="store_true",
                        help="отладочный прогон без обращения к API")
    parser.add_argument("--models", default="",
                        help="модели через запятую: gigachat")
    args = parser.parse_args()

    if args.mock:
        run_experiment(mock=True)
        return

    if args.models.strip():
        requested = [m.strip() for m in args.models.split(",") if m.strip()]
        unknown = [m for m in requested if m not in MODELS]
        if unknown:
            print("Неизвестные модели: {}. Доступны: {}".format(
                ", ".join(unknown), ", ".join(MODELS)))
            sys.exit(1)
    else:
        requested = list(MODELS)

    available = [m for m in requested
                 if all(os.environ.get(k) for k in REQUIRED_ENV[MODELS[m]["provider"]])]
    missing = [m for m in requested if m not in available]
    if missing:
        print("Нет ключей для: {}. Задайте переменные окружения "
              "или запустите с --mock.".format(", ".join(missing)))
    if not available:
        print("Нет ключей ни для одной модели. "
              "Задайте переменные окружения или запустите с --mock.")
        sys.exit(1)

    run_experiment(mock=False, models=available)


if __name__ == "__main__":
    main()

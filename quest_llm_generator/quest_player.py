# -*- coding: utf-8 -*-
"""
quest_player.py — интерактивный проигрыватель сгенерированных квестов.

Позволяет пройти квест в JSON-формате, полученном от генератора
(quest_yandex.py / quest_gigachat.py): выполняются стадии, в точках
ветвления игрок выбирает вариант действия, по итогу выдаются награды.

Запуск:
    python quest_player.py quest_razdor.json
    python quest_player.py results/quests.csv        # предложит выбрать квест из прогона
"""

import json
import sys
from pathlib import Path


def load_quest_from_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_quest_from_csv(path):
    """Позволяет выбрать квест из CSV-файла результатов прогона."""
    import csv
    with open(path, encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r.get("quest_json", "").strip()]
    if not rows:
        print("В CSV нет распарсенных квестов.")
        sys.exit(1)
    print("Доступные квесты:")
    for i, r in enumerate(rows, 1):
        print(f"  {i}. [{r['model']}] {r['title']} ({r['quest_type']})")
    while True:
        choice = input("Выберите номер квеста: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(rows):
            return json.loads(rows[int(choice) - 1]["quest_json"])
        print("Некорректный ввод, попробуйте снова.")


def load_quest(arg):
    path = Path(arg)
    if not path.exists():
        print(f"Файл не найден: {path}")
        sys.exit(1)
    if path.suffix == ".csv":
        return load_quest_from_csv(path)
    return load_quest_from_json(path)


def show_stage(quest, step, number, total):
    print("\n" + "-" * 62)
    print(f"СТАДИЯ {number} из {total}")
    print("-" * 62)
    print(step["description"])
    cond = step.get("transition_condition", "")
    if cond:
        print(f"\n(условие перехода: {cond})")


def choose_branch(quest):
    """Точка ветвления: игрок выбирает вариант действия."""
    branches = quest.get("branches", [])
    if not branches:
        return None
    if len(branches) == 1:
        return branches[0]
    print("\nКак вы поступите?")
    for i, b in enumerate(branches, 1):
        print(f"  {i}. {b['condition']}")
    while True:
        choice = input("Введите номер действия: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(branches):
            return branches[int(choice) - 1]
        print("Некорректный ввод, попробуйте снова.")


def play(quest):
    print("=" * 62)
    print("НОВЫЙ КВЕСТ:", quest.get("title", "Без названия"))
    print("=" * 62)
    activation = quest.get("activation_condition", "")
    if activation:
        print(f"Активация: {activation}\n")
    print("Предыстория:", quest.get("backstory", ""))
    print("\nЗаказчик:", quest.get("quest_giver", ""))
    print("Локация:", quest.get("location", ""))
    print("Цель:", quest.get("objective", ""))

    dialogue = quest.get("npc_dialogue", [])
    if dialogue:
        print("\nРеплики NPC:")
        for line in dialogue:
            print(f'  «{line}»')

    input("\nНажмите Enter, чтобы начать квест...")

    steps = quest.get("steps", [])
    for i, step in enumerate(steps, 1):
        show_stage(quest, step, i, len(steps))
        if i < len(steps):
            input("Нажмите Enter, чтобы продолжить...")
        else:
            input("Нажмите Enter, чтобы перейти к развязке...")

    branch = choose_branch(quest)
    if branch:
        print("\n" + "=" * 62)
        print("РАЗВЯЗКА")
        print("=" * 62)
        print(f"Ваш выбор: {branch['condition']}")
        print(f"\n{branch['outcome']}")
    else:
        print("\nКвест завершён.")

    rewards = quest.get("rewards", [])
    if rewards:
        print("\nПолученные награды:")
        for r in rewards:
            print(f"  • {r}")

    print("\n" + "=" * 62)
    print("КВЕСТ ЗАВЕРШЁН. Спасибо за игру!")
    print("=" * 62)


def main():
    if len(sys.argv) < 2:
        print("Использование: python quest_player.py <файл квеста JSON или CSV>")
        print("Примеры:")
        print("  python quest_player.py quest_razdor.json")
        print("  python quest_player.py results/quests.csv")
        sys.exit(1)
    quest = load_quest(sys.argv[1])
    play(quest)


if __name__ == "__main__":
    main()

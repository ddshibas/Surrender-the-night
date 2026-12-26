"""Dependency-free Telegram prototype for Surrender the Night."""

from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import random
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "data" / "state.json"
API_BASE = "https://api.telegram.org/bot{}"


def load_dotenv() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
FLOOR_ONE = ["enemy", "treasure", "enemy", "enemy", "boss"]
FLOOR_ROOM_COUNTS = {1: 5, 2: 7, 3: 9, 4: 10, 5: 12}
BOSSES = {
    1: ("Палатный врач", "поднимает руку и готовит тяжёлый удар", "doctor.png"),
    2: ("Старшая сестра", "вытягивает перед собой длинные ножницы", "nurse_scissors.png"),
    3: ("Заведующий отделением", "раскрывает потрёпанную карту пациента", "observer.png"),
    4: ("Тень пациента", "приближается, не отрываясь от стекла", "shadow_glass.png"),
    5: ("Человек у выхода", "молча указывает на дверь за вашей спиной", "patient.png"),
}
ENEMIES = [
    ("Санитар с дубинкой", 4),
    ("Врач со шприцем", 5),
    ("Каталочник", 6),
    ("Пациент в смирительной рубашке", 5),
    ("Сестра с ножницами", 4),
    ("Уборщик", 5),
    ("Наблюдатель", 4),
    ("Звонарь", 5),
    ("Тень за стеклом", 6),
]
WEAPONS = [("Скальпель", 1), ("Нож", 2), ("Меч", 3), ("Мачете", 4)]
WEAPON_WEIGHTS = [50, 25, 17, 8]
ENEMY_ASSETS = {
    "Санитар с дубинкой": "sanitar.png",
    "Пациент в смирительной рубашке": "patient.png",
    "Врач со шприцем": "doctor.png",
    "Сестра с ножницами": "nurse_scissors.png",
    "Уборщик": "cleaner.png",
    "Наблюдатель": "observer.png",
    "Звонарь": "call_bell_patient.png",
    "Тень за стеклом": "shadow_glass.png",
}
WEAPON_ASSETS = {
    "Скальпель": "scalpel.png",
    "Нож": "knife.png",
    "Меч": "surgical_sword.png",
    "Мачете": "machete.png",
}
STORY_LINES = [
    "Запах дождя. Почему здесь пахнет дождём?",
    "Я помню голос. Не помню, кому он принадлежал.",
    "Я точно уже видел эту дверь.",
    "Если выйду, придётся вспомнить.",
]
RIDDLES = [
    {"question": "Я не живой, но расту. Мне нужен воздух, а вода меня убивает.",
     "answers": ["Огонь", "Тень", "Стекло"], "correct": 0},
    {"question": "Доктор назначил три таблетки: первую принять сейчас, вторую через полчаса, третью ещё через полчаса. Через сколько времени будут приняты все три?",
     "answers": ["Через полчаса", "Через час", "Через полтора часа"], "correct": 1},
    {"question": "У меня есть лицо и руки, но нет тела. Я молчу, хотя всё время что-то показываю.",
     "answers": ["Часы", "Врач", "Манекен"], "correct": 0},
    {"question": "Я повторяю ваши слова, хотя никогда не понимаю их.",
     "answers": ["Запись", "Эхо", "Голос за дверью"], "correct": 1},
]
RIDDLE_WRAPS = [
    "У кровати стоит дежурный врач. Он не поднимает глаз от карточки и задаёт вопрос.",
    "Старый диктофон щёлкает. Из динамика звучит вопрос, произнесённый вашим голосом.",
    "На запотевшем стекле медленно проступают слова. В коридоре за спиной никого нет.",
]
RIDDLE_ITEM = "Бирка врача"


def load_states() -> dict[str, dict[str, Any]]:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


STATES = load_states()


def save_states() -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(STATES, ensure_ascii=False, indent=2), encoding="utf-8")


def api(method: str, payload: dict[str, Any] | None = None, timeout: int = 40) -> Any:
    if not TOKEN:
        raise RuntimeError("Переменная TELEGRAM_BOT_TOKEN не задана")
    data = urllib.parse.urlencode({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                                   for k, v in (payload or {}).items()}).encode()
    req = urllib.request.Request(API_BASE.format(TOKEN) + "/" + method, data=data)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram API {method}: {detail}") from exc
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))
    return result["result"]


def button(text: str, callback: str) -> dict[str, str]:
    return {"text": text, "callback_data": callback}


def keyboard(rows: list[list[dict[str, str]]]) -> dict[str, Any]:
    return {"inline_keyboard": rows}


def hp_text(state: dict[str, Any]) -> str:
    return f"{state['hp_half'] / 2:g}/{state['max_hp_half'] / 2:g} HP"


def gear_damage(state: dict[str, Any]) -> int:
    return 2 + (state.get("weapon_bonus_half") or 0) + state.get("riddle_item_bonus_half", 0)


def status_line(state: dict[str, Any]) -> str:
    temporary = " (+1 врем.)" if state.get("temp_hp_half", 0) else ""
    relic = f" · Реликвия: {RIDDLE_ITEM}" if state.get("riddle_item_bonus_half") else ""
    left_pills = f"\n💊 Оставлено белых пилюль: {state.get('left_white_pills', 0)}" if state.get("left_white_pills") else ""
    return (f"❤️ HP: {hp_text(state)}{temporary}\n"
            f"🪙 Жетоны: {state['coins']} · 🗝 Ключи: {state['keys']} · 💣 Бомбы: {state['bombs']}\n"
            f"⚔️ Оружие: {state.get('weapon') or 'нет'} · Активный предмет: {state.get('active_item') or 'нет'}{relic}{left_pills}")


def send(chat_id: int, text: str, kb: dict[str, Any] | None = None,
         bottom_options: bool = False) -> int:
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if kb:
        payload["reply_markup"] = kb
    elif bottom_options:
        payload["reply_markup"] = {"keyboard": [[{"text": "⚙️ Опции"}]], "resize_keyboard": True}
    return int(api("sendMessage", payload)["message_id"])


def send_photo(chat_id: int, filename: str, caption: str = "") -> int | None:
    path = ROOT / "assets" / filename
    if not path.exists():
        return None
    boundary = "----SurrenderNight" + uuid.uuid4().hex
    parts = []
    fields = {"chat_id": str(chat_id)}
    if caption:
        fields["caption"] = caption
    for name, value in fields.items():
        parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                      f"{value}\r\n").encode())
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"{path.name}\"\r\n"
                  f"Content-Type: {mime}\r\n\r\n").encode())
    parts.append(path.read_bytes())
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    req = urllib.request.Request(API_BASE.format(TOKEN) + "/sendPhoto", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=40) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram sendPhoto error"))
    return int(result["result"]["message_id"])


def clear_scene(chat_id: int, state: dict[str, Any], keep: int | None = None) -> None:
    retained = []
    for message_id in state.get("scene_ids", []):
        if message_id == keep:
            retained.append(message_id)
            continue
        try:
            api("deleteMessage", {"chat_id": chat_id, "message_id": message_id})
        except Exception:
            pass
    state["scene_ids"] = retained


def send_room(chat_id: int, state: dict[str, Any]) -> None:
    state["scene_ids"] = []
    state["scene_ids"].append(send(
        chat_id, f"🌘 <b>ЭТАЖ {state.get('floor', 1)} · КОМНАТА {state['room']}/{state.get('floor_rooms', 5)}</b>"))
    enemy = state.get("enemy") or {}
    image = ENEMY_ASSETS.get(enemy.get("name"))
    if enemy.get("boss"):
        image = BOSSES.get(state.get("floor", 1), ("", "", ""))[2]
    if image:
        photo_id = send_photo(chat_id, image, enemy.get("name", ""))
        if photo_id:
            state["scene_ids"].append(photo_id)
    state["scene_ids"].append(send(chat_id, room_text(state), room_buttons(state)))


def edit(chat_id: int, message_id: int, text: str, kb: dict[str, Any] | None = None) -> None:
    payload: dict[str, Any] = {"chat_id": chat_id, "message_id": message_id,
                               "text": text, "parse_mode": "HTML"}
    if kb:
        payload["reply_markup"] = kb
    api("editMessageText", payload)


def new_run() -> dict[str, Any]:
    return {
        "active": True, "floor": 1, "floor_rooms": 5, "room": 1, "current_room": "enemy",
        "remaining_rooms": ["treasure", "enemy", "enemy"],
        "hp_half": 6, "max_hp_half": 6,
        "temp_hp_half": 0, "temp_hp_rooms": 0,
        "coins": 0, "keys": 1, "bombs": 0, "weapon": None,
        "weapon_bonus_half": 0, "active_item": None, "active_cooldown": 0,
        "missed_key_rooms": 0, "left_white_pills": 0,
        "enemy": None, "log": [], "rooms_cleared": 0, "scene_ids": [],
        "inventory_ids": [], "weapon_bonus_half": 0,
        "weapons": [],
        "active_item": None,
    }


def current_room(state: dict[str, Any]) -> str:
    return state["current_room"]


def room_buttons(state: dict[str, Any]) -> dict[str, Any]:
    room = current_room(state)
    if room == "choice":
        rows = [[button("Налево", "left"), button("Направо", "right")]]
        if state.get("left_white_pills", 0) and state["hp_half"] < state["max_hp_half"]:
            rows.append([button("Вернуться за белой пилюлей", "left_pill")])
        rows.append([button("Журнал", "journal")])
        return keyboard(rows)
    if room == "treasure":
        if state.get("treasure_open"):
            return keyboard([[button("Дальше", "continue")], [button("Журнал", "journal")]])
        if state["keys"] > 0:
            return keyboard([[button("Открыть комнату сокровищ", "open_treasure")],
                             [button("Пропустить", "continue")], [button("Журнал", "journal")]])
        return keyboard([[button("Идти дальше", "continue")], [button("Журнал", "journal")]])
    if room == "event":
        if state.get("riddle_solved") or state.get("riddle_failed"):
            return keyboard([[button("Дальше", "continue")], [button("Журнал", "journal")]])
        riddle = RIDDLES[state["riddle_index"]]
        return keyboard([[button(answer, f"riddle:{i}")] for i, answer in enumerate(riddle["answers"])] +
                         [[button("Журнал", "journal")]])
    if room in ("enemy", "boss") and state.get("enemy"):
        rows = [
            [button("Атаковать", "attack"), button("Тяжёлый удар", "heavy")],
            [button("Уклониться", "dodge"), button("Ударить в ответ", "counter")],
        ]
        if state["bombs"] > 0:
            rows.append([button(f"💣 Бомба ({state['bombs']})", "bomb")])
        if state.get("active_item"):
            label = "Использовать: " + state["active_item"]
            if state.get("active_cooldown", 0) > 0:
                label += f" · перезарядка {state['active_cooldown']} к."
            else:
                rows.append([button(label, "use_item")])
        rows.append([button("Журнал", "journal")])
        return keyboard(rows)
    return keyboard([[button("Продолжить", "continue")], [button("Журнал", "journal")]])


def room_text(state: dict[str, Any]) -> str:
    room = current_room(state)
    if room == "choice":
        story = state.get("transition_line")
        story_block = f"\n\n<i>«{story}»</i>" if story else ""
        return (f"🚪 <b>КОМНАТА {state['room']} ПРОЙДЕНА</b>\n\n"
                "Коридор расходится в две стороны.\n\nКуда идём - налево или направо?"
                f"{story_block}\n\n"
                f"{status_line(state)}")
    if room == "treasure":
        if state.get("treasure_open"):
            return (state.get("treasure_text") or "Предмет уже подобран.") + "\n\n" + status_line(state)
        if state["keys"]:
            return "🚪 За дверью - комната сокровищ.\nНа подставке лежит предмет. Потратить ключ, чтобы забрать его?\n\n" + status_line(state)
        return "Дверь в комнату сокровищ заперта, а ключа нет.\n\n" + status_line(state)
    if room == "event":
        riddle = RIDDLES[state["riddle_index"]]
        if state.get("riddle_result"):
            return state["riddle_result"] + "\n\n" + status_line(state)
        if state.get("riddle_failed"):
            answer = riddle["answers"][riddle["correct"]]
            return (f"{state['riddle_wrap']}\n\nВы отвечаете неверно. Правильный ответ: {answer}.\n\n"
                    + status_line(state))
        return (f"🕯 <b>СЛУЧАЙНОЕ СОБЫТИЕ</b>\n\n{state['riddle_wrap']}\n\n"
                f"<i>{riddle['question']}</i>\n\nВыберите ответ.\n\n{status_line(state)}")
    if room == "boss":
        enemy = state.get("enemy") or {}
        return (f"👁 <b>БОСС: {enemy.get('name', 'Неизвестный')}</b>\n\n"
                f"Он {enemy.get('intent', 'пристально смотрит на вас')}.\n\n{status_line(state)}")
    enemy = state.get("enemy")
    if not enemy:
        return "Комната пуста.\n\n" + status_line(state)
    return (f"⚠️ <b>ВРАГ: {enemy['name']}</b>\n"
            f"HP врага: {enemy['hp_half'] / 2:g}\n\n"
            f"Намерение: {enemy['intent']}.\n\n{status_line(state)}")


def start_room(state: dict[str, Any]) -> None:
    room = current_room(state)
    state.pop("enemy", None)
    state.pop("treasure_open", None)
    state.pop("riddle_solved", None)
    state.pop("riddle_failed", None)
    state.pop("riddle_result", None)
    if room in ("enemy", "boss"):
        if room == "boss":
            name, intent, _ = BOSSES[state.get("floor", 1)]
            state["enemy"] = {"name": name, "hp_half": 6 + (state.get("floor", 1) - 1), "boss": True,
                              "intent": intent}
        else:
            name, hp = state.pop("forced_enemy", None) or random.choice(ENEMIES)
            scaled_hp = round(hp * (1.1 ** (state.get("floor", 1) - 1)))
            state["enemy"] = {"name": name, "hp_half": scaled_hp, "boss": False,
                              "intent": random.choice(["замахивается", "готовится прыгнуть", "поднимает оружие"])}
    elif room == "event":
        state["riddle_index"] = random.randrange(len(RIDDLES))
        state["riddle_wrap"] = random.choice(RIDDLE_WRAPS)


def prepare_next_room(state: dict[str, Any]) -> None:
    remaining = state["remaining_rooms"]
    if not remaining:
        state["room"] = state.get("floor_rooms", 5)
        state["current_room"] = "boss"
        start_room(state)
        return
    options: dict[str, dict[str, Any]] = {}
    has_treasure = "treasure" in remaining
    has_enemy = "enemy" in remaining
    has_event = "event" in remaining
    if has_event:
        other = "treasure" if has_treasure and not has_enemy else ("enemy" if has_enemy else "event")
        options = {"left": {"room": "event"}, "right": {"room": other}}
    elif has_treasure and has_enemy:
        options = {"left": {"room": "treasure"}, "right": {"room": "enemy"}}
    elif has_treasure:
        options = {"left": {"room": "treasure"}, "right": {"room": "treasure"}}
    else:
        left_enemy = random.choice(ENEMIES)
        right_enemy = random.choice([enemy for enemy in ENEMIES if enemy != left_enemy])
        options = {"left": {"room": "enemy", "enemy": left_enemy},
                   "right": {"room": "enemy", "enemy": right_enemy}}
    state["next_options"] = options
    state["current_room"] = "choice"
    state.pop("transition_line", None)
    line_index = state["rooms_cleared"] // 2 - 1
    if state["rooms_cleared"] > 0 and state["rooms_cleared"] % 2 == 0 and line_index < len(STORY_LINES):
        state["transition_line"] = STORY_LINES[line_index]


def start_floor(state: dict[str, Any], floor: int) -> None:
    room_count = FLOOR_ROOM_COUNTS[floor]
    state["floor"] = floor
    state["floor_rooms"] = room_count
    state["room"] = 1
    state["current_room"] = "enemy"
    state["remaining_rooms"] = ["treasure"] + ["enemy"] * (room_count - 3)
    # Floor one stays event-free; a later floor may trade one ordinary room for a riddle.
    if floor > 1 and random.random() < 0.33:
        enemy_index = next((i for i, room in enumerate(state["remaining_rooms"]) if room == "enemy"), None)
        if enemy_index is not None:
            state["remaining_rooms"][enemy_index] = "event"
    state["active"] = True
    state.pop("next_options", None)
    state.pop("transition_line", None)
    start_room(state)


def choose_path(state: dict[str, Any], side: str) -> None:
    option = state["next_options"][side]
    room = option["room"]
    state["remaining_rooms"].remove(room)
    state["room"] += 1
    state["current_room"] = room
    if option.get("enemy"):
        state["forced_enemy"] = option["enemy"]
    state.pop("next_options", None)
    state.pop("transition_line", None)
    start_room(state)


def leave_room(state: dict[str, Any]) -> None:
    state["rooms_cleared"] += 1
    if state.get("active_cooldown", 0) > 0:
        state["active_cooldown"] -= 1
    if state.get("temp_hp_rooms", 0) > 0:
        state["temp_hp_rooms"] -= 1
        if state["temp_hp_rooms"] == 0:
            state["temp_hp_half"] = 0
    prepare_next_room(state)


def activate_item(state: dict[str, Any]) -> str:
    item = state.get("active_item")
    if not item:
        return "Активный предмет не экипирован."
    if state.get("active_cooldown", 0) > 0:
        return f"Предмет перезаряжается ещё {state['active_cooldown']} комнаты."
    enemy = state.get("enemy")
    if item == "Юла" and enemy:
        enemy["hp_half"] -= 2
        text = "Юла раскручивается и наносит врагу 1 HP урона."
        state["active_cooldown"] = 4
    elif item == "Тяжёлые ботинки" and enemy:
        state["last_item_asset"] = "agility_boots.png"
        if enemy["boss"]:
            enemy["hp_half"] -= 2
            text = "Вы топаете. Босс не теряет равновесие, но получает 1 HP урона."
        else:
            enemy["stunned"] = True
            text = "Вы топаете. Враг теряет равновесие и пропускает действие."
        state["active_cooldown"] = 5
    elif item == "Колба с ядом" and enemy:
        state["last_item_asset"] = "poison_vial.png"
        enemy["poison_turns"] = 3
        text = "Яд начинает действовать: до 3 ходов враг будет терять по 1 HP."
        state["active_cooldown"] = 4
    elif item == "Таблетница":
        if random.random() < 0.85:
            state["last_item_asset"] = "white-pill.png"
            if state["hp_half"] < state["max_hp_half"]:
                state["hp_half"] = min(state["max_hp_half"], state["hp_half"] + 2)
                text = "Из таблетницы выпала белая пилюля. Вы восстановили 1 HP."
            else:
                text = "Из таблетницы выпала белая пилюля, но здоровье полное."
        else:
            state["last_item_asset"] = "black-pill.png"
            state["temp_hp_half"] = 2
            state["temp_hp_rooms"] = 3
            text = "Из таблетницы выпала чёрная пилюля: +1 временный HP на 3 комнаты."
        state["active_cooldown"] = 5
    else:
        return "Этот предмет нельзя использовать сейчас."
    return text


def reward_after_room(state: dict[str, Any], allow_pills: bool = True) -> list[str]:
    rewards: list[str] = []
    # One shared roll prevents coins and bombs from dropping together.
    roll = random.random()
    if roll < 0.30:
        coins = 5 if random.random() < 0.10 else 1
        state["coins"] += coins
        rewards.append(f"Найдены жетоны: {coins}.")
    elif roll < 0.45 and state["bombs"] < 20:
        state["bombs"] += 1
        rewards.append("Найдена бомба.")

    if allow_pills:
        pill_roll = random.random()
        if pill_roll < 0.30:
            state["last_item_asset"] = "white-pill.png"
            if state["hp_half"] < state["max_hp_half"]:
                state["hp_half"] = min(state["max_hp_half"], state["hp_half"] + 2)
                rewards.append("Белая пилюля восстанавливает 1 HP.")
            else:
                state["left_white_pills"] = state.get("left_white_pills", 0) + 1
                rewards.append("Белая пилюля остаётся в комнате: здоровье полное.")
        elif pill_roll < 0.50:
            state["last_item_asset"] = "black-pill.png"
            state["temp_hp_half"] = 2
            state["temp_hp_rooms"] = 3
            rewards.append("Чёрная пилюля даёт +1 временный HP на 3 комнаты.")
        elif pill_roll < 0.51:
            state["max_hp_half"] += 2
            rewards.append("Золотая пилюля навсегда увеличивает максимум HP на 1. Новая ячейка пуста.")

    if state["keys"] < 20:
        state["missed_key_rooms"] += 1
        if random.random() < 0.20 or state["missed_key_rooms"] >= 5:
            state["keys"] += 1
            state["missed_key_rooms"] = 0
            rewards.append("Найден ключ.")
    return rewards


def reward_for_riddle(state: dict[str, Any]) -> str:
    if random.random() < 0.01:
        if not state.get("riddle_item_bonus_half"):
            state["riddle_item_bonus_half"] = 1
            return f"Редкая находка: <b>{RIDDLE_ITEM}</b>. Ваши атаки наносят на 0.5 HP больше."
        state["coins"] += 5
        return "Редкая находка уже была у вас. Вместо неё вы получаете 5 жетонов."
    reward = random.choices(["pill", "coin", "key", "bomb"], weights=[35, 30, 20, 15], k=1)[0]
    if reward == "pill":
        if state["hp_half"] < state["max_hp_half"]:
            state["hp_half"] = min(state["max_hp_half"], state["hp_half"] + 2)
            return "Верный ответ. На столе белая пилюля - вы восстанавливаете 1 HP."
        state["coins"] += 1
        return "Верный ответ. Белая пилюля вам сейчас не нужна, поэтому вы находите 1 жетон."
    if reward == "coin":
        amount = 5 if random.random() < 0.10 else 1
        state["coins"] += amount
        return f"Верный ответ. Вы находите {amount} жетон(ов)."
    if reward == "key":
        if state["keys"] < 20:
            state["keys"] += 1
            return "Верный ответ. Вы находите ключ."
        state["coins"] += 1
        return "Верный ответ. Ключей уже некуда складывать - вместо него вы находите 1 жетон."
    if state["bombs"] < 20:
        state["bombs"] += 1
        return "Верный ответ. Вы находите бомбу."
    state["coins"] += 1
    return "Верный ответ. Бомб уже некуда складывать - вместо неё вы находите 1 жетон."


def damage_player(state: dict[str, Any], amount_half: int) -> str:
    remaining = amount_half
    temp = min(state.get("temp_hp_half", 0), remaining)
    state["temp_hp_half"] = state.get("temp_hp_half", 0) - temp
    remaining -= temp
    state["hp_half"] = max(0, state["hp_half"] - remaining)
    return f"Вы получаете {amount_half / 2:g} HP урона."


def enemy_turn(state: dict[str, Any], enemy: dict[str, Any]) -> list[str]:
    messages = []
    if enemy.pop("stunned", False):
        return [f"{enemy['name']} теряет равновесие и пропускает действие."]
    if enemy.get("poison_turns", 0) > 0:
        enemy["hp_half"] -= 2
        enemy["poison_turns"] -= 1
        messages.append("Яд наносит врагу 1 HP урона.")
        if enemy["hp_half"] <= 0:
            return messages
    messages.append(damage_player(state, 2 if enemy["boss"] else 1))
    return messages


def win_or_advance(state: dict[str, Any]) -> str | None:
    if state["hp_half"] <= 0:
        state["active"] = False
        return "just sleep"
    if current_room(state) == "boss":
        boss_name = state.get("boss_name", "Босс")
        if state.get("floor", 1) < max(FLOOR_ROOM_COUNTS):
            next_floor = state.get("floor", 1) + 1
            start_floor(state, next_floor)
            healed = min(2, state["max_hp_half"] - state["hp_half"])
            state["hp_half"] += healed
            transition = (f"{boss_name} повержен. Дверь за ним открывается на лестничную клетку. "
                          f"Табло лифта показывает «{next_floor}», хотя вы не слышали, чтобы он двигался.")
            if healed:
                transition += " На ступеньке лежит белая пилюля: вы восстанавливаете 1 HP."
            else:
                state["left_white_pills"] = state.get("left_white_pills", 0) + 1
                transition += " Белая пилюля остаётся на ступеньке: здоровье полное."
            return transition
        state["active"] = False
        return (f"{boss_name} падает. Вы проходите через выход и на мгновение верите, что выбрались. "
                "Но за дверью снова больничный коридор. Он кажется знакомым. Вы пытаетесь вспомнить, "
                "когда уже были здесь, но память ускользает, оставляя смутную тревогу.")
    return None


def open_treasure(state: dict[str, Any]) -> str:
    if state["keys"] < 1:
        return "Ключа нет."
    state["keys"] -= 1
    state["treasure_open"] = True
    assets: list[str] = []
    # The treasure room gives a guaranteed buffing weapon directly, not a chest.
    chosen = random.choices(WEAPONS, weights=WEAPON_WEIGHTS, k=1)[0]
    weapons = state.setdefault("weapons", [])
    current_weapon = state.get("weapon")

    if current_weapon and not any(
        item["name"] == current_weapon for item in weapons
    ):
        weapons.append({
            "name": current_weapon,
            "bonus_half": state["weapon_bonus_half"]
        })

    weapons.append({
        "name": chosen[0],
        "bonus_half": chosen[1]
    })

    state["weapon"] = chosen[0]
    state["weapon_bonus_half"] = chosen[1]

    text = (
        f"На подставке лежит <b>{chosen[0]}</b>.\n\n"
        f"Бонус к урону: +{chosen[1] / 2:g} HP.\n"
        "Предмет экипирован."
    )

    assets.append(WEAPON_ASSETS[chosen[0]])

    state["treasure_assets"] = assets
    state["treasure_text"] = text

    return text


def act(state: dict[str, Any], action: str) -> str:
    enemy = state.get("enemy")
    if not enemy:
        return "Сейчас некому противостоять."
    player_damage_half = gear_damage(state)
    messages: list[str] = []

    if action == "heavy":
        messages.append("Враг успевает атаковать, пока вы готовите тяжёлый удар.")
        messages.extend(enemy_turn(state, enemy))
        if state["hp_half"] <= 0:
            state["active"] = False
            return "just sleep"
        if enemy["hp_half"] > 0:
            enemy["hp_half"] -= player_damage_half * 2
            messages.append(f"Тяжёлый удар наносит {player_damage_half:g} HP урона.")
    elif action == "dodge":
        if random.random() < 0.60:
            messages.append("Вы уклоняетесь от атаки.")
        else:
            messages.append("Уклониться не удалось.")
            messages.extend(enemy_turn(state, enemy))
    elif action == "counter":
        if random.random() < 0.70:
            enemy["hp_half"] -= player_damage_half
            messages.append(f"Удар в ответ попал и нанёс {player_damage_half / 2:g} HP урона.")
        else:
            messages.append("Вы промахиваетесь.")
        if enemy["hp_half"] > 0:
            messages.extend(enemy_turn(state, enemy))
    elif action == "bomb":
        if state["bombs"] < 1:
            return "Бомб больше нет."
        state["bombs"] -= 1
        enemy["hp_half"] -= 4
        messages.append("💣 Бомба наносит врагу 2 HP урона.")
        if enemy["hp_half"] > 0:
            messages.extend(enemy_turn(state, enemy))
    elif action == "use_item":
        messages.append(activate_item(state))
        if enemy["hp_half"] > 0:
            messages.extend(enemy_turn(state, enemy))
    else:
        enemy["hp_half"] -= player_damage_half
        messages.append(f"Атака наносит {player_damage_half / 2:g} HP урона.")
        if enemy["hp_half"] > 0:
            messages.extend(enemy_turn(state, enemy))

    if state["hp_half"] <= 0:
        state["active"] = False
        return "\n".join(messages) + "\n\njust sleep"
    if enemy["hp_half"] <= 0:
        state["boss_name"] = enemy["name"] if enemy.get("boss") else state.get("boss_name")
        state["enemy"] = None
        state["rooms_cleared"] += 1
        if state.get("active_cooldown", 0) > 0:
            state["active_cooldown"] -= 1
        if state.get("temp_hp_rooms", 0) > 0:
            state["temp_hp_rooms"] -= 1
            if state["temp_hp_rooms"] == 0:
                state["temp_hp_half"] = 0
        rewards = reward_after_room(state, allow_pills=not enemy.get("boss", False))
        messages.append(f"{enemy['name']} повержен.")
        if current_room(state) == "boss":
            ending = win_or_advance(state)
            return "\n".join(messages + ([ending] if ending else []))
        messages.extend(rewards)
        prepare_next_room(state)
        if current_room(state) == "boss":
            return "\n".join(messages)
        return "\n".join(messages) + "\n\n" + room_text(state)
    return "\n".join(messages) + "\n\n" + room_text(state)


def journal(state: dict[str, Any]) -> str:
    return ("Журнал забега\n" + status_line(state) + "\n"
            f"Комнаты пройдены: {state['rooms_cleared']}\n"
            f"Оружие: {state.get('weapon') or 'нет'}")


def handle_message(update: dict[str, Any]) -> None:
    msg = update.get("message", {})
    chat_id = msg.get("chat", {}).get("id")
    user_id = msg.get("from", {}).get("id")
    text = (msg.get("text") or "").strip()
    if not chat_id or not user_id:
        return
    key = str(user_id)
    if text in ("/start", "/help"):
        send(chat_id, "В карте написано, что вас привезли сюда после ночного происшествия. "
             "Вы не помните ни дороги, ни того, кто был рядом. На обороте листа вашим почерком выведено: "
             "«Здесь всё бессмысленно». Ниже другой рукой добавлено: "
             "«Тогда почему ты всё ещё ищешь выход?»",
             bottom_options=True)
        send(chat_id, "Начать забег?", keyboard([[button("Начать забег", "new")]]))
    elif text in ("⚙️ Опции", "Опции"):
        send(chat_id, "Опции", keyboard([
            [button("Начать забег заново", "new")],
            [button("Журнал забега", "journal")],
        ]))
    elif text == "/new":
        if key in STATES:
            clear_scene(chat_id, STATES[key])
        STATES[key] = new_run()
        start_room(STATES[key])
        save_states()
        send_room(chat_id, STATES[key])
    elif text == "/journal" and key in STATES:
        send(chat_id, journal(STATES[key]))
    else:
        send(chat_id, "Используйте /start, чтобы начать забег.")


def handle_callback(update: dict[str, Any]) -> None:
    query = update["callback_query"]
    data = query.get("data", "")
    message = query.get("message", {})
    chat_id = message.get("chat", {}).get("id")
    message_id = message.get("message_id")
    user_id = query.get("from", {}).get("id")
    if not chat_id or not message_id or not user_id:
        return
    key = str(user_id)
    try:
        api("answerCallbackQuery", {"callback_query_id": query["id"]})
    except Exception:
        # A stale callback should not block the actual button action.
        pass
    if data == "new":
        if key in STATES:
            clear_scene(chat_id, STATES[key], keep=message_id)
        STATES[key] = new_run()
        start_room(STATES[key])
        save_states()
        try:
            edit(chat_id, message_id, "Забег начинается...", keyboard([]))
        except Exception:
            pass
        send_room(chat_id, STATES[key])
        return
    state = STATES.get(key)
    if not state:
        edit(chat_id, message_id, "Забег не найден. Начните новый через /start.")
        return
    if data == "journal":
        edit(chat_id, message_id, journal(state), keyboard([[button("Назад", "back")]]))
        return
    if data == "back":
        edit(chat_id, message_id, room_text(state), room_buttons(state))
        return
    if not state.get("active"):
        edit(chat_id, message_id, "Забег завершён.", keyboard([[button("Новый забег", "new")]]))
        return
    if data == "open_treasure":
        open_treasure(state)
        save_states()
        edit(chat_id, message_id, "Дверь открывается...", keyboard([]))
        for asset in state.pop("treasure_assets", []):
            photo_id = send_photo(chat_id, asset)
            if photo_id:
                state.setdefault("inventory_ids", []).append(photo_id)
        state.setdefault("scene_ids", []).append(send(chat_id, room_text(state), room_buttons(state)))
        save_states()
        return
    if data in {"left", "right"} and current_room(state) == "choice":
        clear_scene(chat_id, state)
        choose_path(state, data)
        save_states()
        send_room(chat_id, state)
        return
    if data.startswith("riddle:") and current_room(state) == "event":
        if state.get("riddle_solved") or state.get("riddle_failed"):
            return
        try:
            answer_index = int(data.partition(":")[2])
        except ValueError:
            return
        riddle = RIDDLES[state["riddle_index"]]
        if answer_index == riddle["correct"]:
            state["riddle_solved"] = True
            state["riddle_result"] = reward_for_riddle(state)
        else:
            state["riddle_failed"] = True
        save_states()
        edit(chat_id, message_id, room_text(state), room_buttons(state))
        return
    if data == "left_pill" and current_room(state) == "choice":
        if state.get("left_white_pills", 0) < 1 or state["hp_half"] >= state["max_hp_half"]:
            return
        state["left_white_pills"] -= 1
        state["hp_half"] = min(state["max_hp_half"], state["hp_half"] + 2)
        save_states()
        edit(chat_id, message_id,
             "Вы возвращаетесь за оставленной белой пилюлей и восстанавливаете 1 HP.\n\n" + room_text(state),
             room_buttons(state))
        return
    if data == "continue":
        if current_room(state) == "boss":
            return
        leave_room(state)
        save_states()
        clear_scene(chat_id, state, keep=message_id)
        if current_room(state) == "boss":
            edit(chat_id, message_id, "Комната сокровищ пройдена.", keyboard([]))
            send_room(chat_id, state)
        else:
            edit(chat_id, message_id, room_text(state), room_buttons(state))
        return
    if data in {"attack", "heavy", "dodge", "counter", "bomb", "use_item"}:
        previous_room = current_room(state)
        previous_floor = state.get("floor", 1)
        result = act(state, data)
        save_states()
        item_asset = state.pop("last_item_asset", None)
        if state.get("active"):
            if state.get("floor", 1) != previous_floor:
                clear_scene(chat_id, state)
                send(chat_id, result)
                send_room(chat_id, state)
                return
            if previous_room != "boss" and current_room(state) == "boss":
                clear_scene(chat_id, state)
                send(chat_id, result)
                send_room(chat_id, state)
            else:
                if current_room(state) != previous_room:
                    clear_scene(chat_id, state, keep=message_id)
                edit(chat_id, message_id, result, room_buttons(state))
        else:
            clear_scene(chat_id, state, keep=message_id)
            if state["hp_half"] <= 0:
                edit(chat_id, message_id, "<b>ВЫ ПОГИБЛИ</b>\n\nНачать заново?",
                     keyboard([[button("Начать заново?", "new")]]))
            else:
                edit(chat_id, message_id, result + "\n\nНачать заново?",
                     keyboard([[button("Начать заново?", "new")]]))
        if item_asset:
            photo_id = send_photo(chat_id, item_asset)
            if photo_id:
                state.setdefault("scene_ids", []).append(photo_id)
                save_states()


async def main() -> None:
    if not TOKEN:
        raise SystemExit("Задайте TELEGRAM_BOT_TOKEN в .env или окружении.")
    offset = 0
    print("Surrender the Night bot is polling Telegram updates.")
    while True:
        try:
            updates = await asyncio.to_thread(api, "getUpdates", {"offset": offset, "timeout": 25}, 35)
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    if "message" in update:
                        await asyncio.to_thread(handle_message, update)
                    elif "callback_query" in update:
                        await asyncio.to_thread(handle_callback, update)
                except Exception as exc:  # Keep the polling loop alive after a malformed update.
                    print(f"Update handling error: {exc}")
        except (urllib.error.URLError, TimeoutError, RuntimeError) as exc:
            print(f"Telegram connection error: {exc}")
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())

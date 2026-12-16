"""Глобальные константы и настройки баланса Top-Down Tactics.

Все значения времени указаны в секундах, расстояния — в пикселях,
скорости — в пикселях в секунду. Симуляция работает с фиксированным шагом,
поэтому результаты не зависят от FPS.
"""

from __future__ import annotations

from pathlib import Path

# ---------------------------------------------------------------------------
# Пути проекта
# ---------------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent
BOTS_DIR = ROOT_DIR / "bots"
LOGS_DIR = ROOT_DIR / "logs"
REPORTS_DIR = ROOT_DIR / "reports"
DOCS_FILE = ROOT_DIR / "BOT_API_DOCS.md"

# ---------------------------------------------------------------------------
# Симуляция
# ---------------------------------------------------------------------------
TICK_RATE = 60                 # тиков симуляции в секунду
TICK_DT = 1.0 / TICK_RATE
MAX_TICKS_PER_FRAME = 600      # предохранитель для режима ускорения

# ---------------------------------------------------------------------------
# Матч и раунды
# ---------------------------------------------------------------------------
DEFAULT_TEAM_SIZE = 3          # 3 или 5 ботов в команде
MAX_TEAM_SIZE = 5
ROUND_TIME = 60.0              # длительность боевой фазы
BUY_TIME = 4.0                 # длительность фазы закупки
ROUND_END_TIME = 2.5           # пауза между раундами
MATCH_MAX_ROUNDS = 20          # максимум раундов в матче
WINS_TO_WIN = 11               # побед для победы в матче
SIDE_SWAP_AFTER = 10           # смена сторон после 10-го раунда
DRAW_SCORE = (10, 10)          # при 10:10 после 20 раундов — ничья

# ---------------------------------------------------------------------------
# Бомба
# ---------------------------------------------------------------------------
BOMB_TIMER = 40.0              # время до взрыва после закладки
PLANT_TIME = 3.0               # время закладки
DEFUSE_TIME = 5.0              # время разминирования
DEFUSE_KIT_PRICE = 400
DEFUSE_KIT_MULT = 2.0
BOMB_DAMAGE = 400.0            # урон в эпицентре
BOMB_RADIUS = 620.0            # радиус поражения
BOMB_PLANT_RADIUS = 95.0       # радиус плента для закладки
BOMB_DEFUSE_RADIUS = 55.0      # дистанция разминирования
BOMB_PICKUP_RADIUS = 34.0      # подбор сброшенной бомбы
WEAPON_PICKUP_RADIUS = 34.0

# ---------------------------------------------------------------------------
# Игрок
# ---------------------------------------------------------------------------
PLAYER_HP = 100
PLAYER_RADIUS = 11.0
HEAD_RADIUS = PLAYER_RADIUS * 0.4
HEADSHOT_MULT = 2.0
BASE_SPEED = 200.0
TEAM_SEPARATION_SPEED = 40.0
LADDER_INTERACT_RADIUS = 12.0
TRADE_WINDOW = 5.0
CROUCH_SPEED_MULT = 0.45
WALK_SPEED_MULT = 0.60
CROUCH_SPREAD_MULT = 0.80
VIEW_RANGE = 900.0
VIEW_FOV_DEG = 110.0
VIEW_FOV = VIEW_FOV_DEG * 3.141592653589793 / 180.0
SCOPE_FOV = 40.0 * 3.141592653589793 / 180.0
SCOPE_VIEW_RANGE = 1800.0
SCOPE_SPEED_MULT = 0.75
SCOPE_SPREAD_MULT = 0.5

# Ближний бой: нож есть у всех и не тратит патроны. Если магазин и запас
# пусты, действие shoot автоматически превращается в удар ножом.
KNIFE_RANGE = 46.0
KNIFE_DAMAGE = 55.0
KNIFE_COOLDOWN = 0.5
KNIFE_ARC_DEG = 70.0
KNIFE_ARMOR_PEN = 0.25
KNIFE_HEAR_RADIUS = 320.0
KNIFE_REWARD = 300

# В упор бот замечает врага, даже если тот вне конуса обзора: слышно
# дыхание/шаги и видно боковым зрением. Это спасает от «слепых» дуэлей.
PROXIMITY_RADIUS = 56.0
DOOR_INTERACT_RADIUS = 48.0
DOOR_HEALTH = 80.0
WINDOW_HEALTH = 20.0
WINDOW_DAMAGE_MULT = 0.85
HOSTAGE_INTERACT_RADIUS = 34.0
HOSTAGE_RESCUE_RADIUS = 34.0
VIP_EXTRACT_RADIUS = 34.0
MATCH_MODES = ("bomb", "hostage", "vip")
COVER_MATERIALS = {
    "wood": {"health": 70.0, "damage_mult": 0.65},
    "plaster": {"health": 45.0, "damage_mult": 0.8},
    "barrel": {"health": 40.0, "damage_mult": 0.0, "blast_radius": 110.0, "blast_damage": 75.0},
    "gas": {"health": 35.0, "damage_mult": 0.0, "blast_radius": 160.0, "blast_damage": 105.0},
    "alarm": {"health": 25.0, "damage_mult": 0.0},
    "support": {"health": 70.0, "damage_mult": 0.0},
}

# Слух
SHOT_HEAR_RADIUS = 950.0
STEP_HEAR_RADIUS = 260.0
STEP_INTERVAL = 0.32
STEP_MIN_SPEED_MULT = 0.5
DECOY_DURATION = 5.0
DECOY_SOUND_INTERVAL = 0.5
SOUND_MEMORY = 0.8             # сколько секунд звуки доступны боту
# Насколько точно бот определяет направление на звук (градусы, половина
# возможной ошибки). Стена увеличивает ошибку и уменьшает слышимость.
SOUND_BEARING_ERROR = {
    "shot": 6.0,
    "step": 28.0,
    "knife": 18.0,
    "explosion": 4.0,
    "plant": 9.0,
    "defuse": 7.0,
    "smoke": 14.0,
    "flash": 14.0,
    "bomb_drop": 12.0,
    "door": 15.0,
    "breach": 8.0,
    "grenade_bounce": 20.0,
    "alarm": 10.0,
}
SOUND_OCCLUDED_RADIUS_MULT = 0.55
SOUND_OCCLUDED_ERROR_MULT = 1.8
SOUND_NEAR_BAND = 0.35         # доля радиуса слышимости
SOUND_MID_BAND = 0.70

# ---------------------------------------------------------------------------
# Честная информация
# ---------------------------------------------------------------------------
# Память о враге «расплывается» со временем: радиус неопределённости в px.
MEMORY_UNCERTAINTY_BASE = 35.0
MEMORY_UNCERTAINTY_PER_SEC = 110.0
MEMORY_MAX_UNCERTAINTY = 520.0
MEMORY_MAX_CONTACTS = 128
# Радио: структурированные сообщения команде.
RADIO_COOLDOWN = 0.4
RADIO_DELAY = 0.3
RADIO_MEMORY = 8.0
RADIO_MAX_PER_ROUND = 30
RADIO_MAX_PER_MATCH_TEAM = 400
RADIO_CONTACT_UNCERTAINTY = 120.0
# Бомба: писк слышно в этом радиусе, точную позицию без зрения не даём.
BOMB_BEEP_RADIUS = 360.0
BOMB_SIGHT_RADIUS = 180.0

# Урон
DISTANCE_FALLOFF = 0.30        # на максимальной дистанции остаётся 70% урона
FRIENDLY_FIRE = False

# ---------------------------------------------------------------------------
# Экономика
# ---------------------------------------------------------------------------
START_MONEY = 800
MAX_MONEY = 16000
KILL_REWARD = 300
WIN_REWARD = 3250
LOSS_REWARDS = (1400, 1900, 2400, 2900, 3400)
PLANT_REWARD = 300
DEFUSE_REWARD = 300
ARMOR_PRICE = 650
HELMET_PRICE = 350
ARMOR_POINTS = 100
ARMOR_ABSORB = 0.5             # доля урона, которую поглощает броня

# ---------------------------------------------------------------------------
# Гранаты
# ---------------------------------------------------------------------------
GRENADE_LIMIT = 4
GRENADE_SPEED_PENALTY = 0.025
GRENADE_RANGE = 460.0
GRENADE_TRAVEL = 0.75
GRENADE_RADIUS = 4.0
GRENADE_BOUNCE_MULT = 0.55
GRENADE_MIN_FUSE = 0.1
GRENADE_MAX_FUSE = 3.0
HE_RADIUS = 150.0
HE_DAMAGE = 98.0
HE_WALL_FACTOR = 0.3
SMOKE_RADIUS = 85.0
SMOKE_DURATION = 14.0
FLASH_RADIUS = 350.0
FLASH_DURATION = 3.0
FIRE_RADIUS = 70.0
FIRE_DURATION = 7.0
FIRE_DAMAGE_PER_SECOND = 20.0
FIRE_DAMAGE_INTERVAL = 0.25

# ---------------------------------------------------------------------------
# Боты
# ---------------------------------------------------------------------------
BOT_CALL_TIMEOUT = 0.05        # лимит времени на один вызов метода бота
BOT_SETUP_TIMEOUT = 1.0        # лимит на on_round_start / buy
BOT_MAX_ERRORS_PER_MATCH = 6   # после стольких ошибок бот отключается до конца матча
BOT_MAX_CHAT_PER_ROUND = 8
# Боты думают не каждый тик: при 60 Гц это 20 решений в секунду.
# Между решениями движок продолжает применять последнее действие
# (движение, стрельбу, перезарядку), поэтому картинка остаётся плавной.
BOT_THINK_INTERVAL = 3

# ---------------------------------------------------------------------------
# Стороны
# ---------------------------------------------------------------------------
ATTACK = "attack"
DEFENSE = "defense"
SIDES = (ATTACK, DEFENSE)
SIDE_LABELS = {ATTACK: "T / Атака", DEFENSE: "CT / Защита"}
SIDE_SHORT = {ATTACK: "T", DEFENSE: "CT"}

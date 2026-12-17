"""Interface translations and the persistent language preference."""

from __future__ import annotations

import json
import os
import tempfile
import warnings
from pathlib import Path


LANGUAGES = {
    "en": "English",
    "ru": "Русский",
    "zh": "简体中文",
    "ja": "日本語",
    "de": "Deutsch",
    "fr": "Français",
    "es": "Español",
}
LOGGING_MODES = ("off", "decisions", "full")

# Each row follows the order of LANGUAGES; placeholders are shared by all entries.
_ROWS = {
    "caption": ("Top-Down Tactics — Verona: bots versus bots", "Top-Down Tactics — Верона: боты против ботов", "Top-Down Tactics — 维罗纳：机器人对战", "Top-Down Tactics — ヴェローナ：ボット対戦", "Top-Down Tactics — Verona: Bots gegen Bots", "Top-Down Tactics — Vérone : bots contre bots", "Top-Down Tactics — Verona: bots contra bots"),
    "ready": ("Ready", "готов", "就绪", "準備完了", "Bereit", "Prêt", "Listo"),
    "load_error": ("Load error", "ошибка загрузки", "加载错误", "読み込みエラー", "Ladefehler", "Erreur de chargement", "Error de carga"),
    "error": ("Error", "ошибка", "错误", "エラー", "Fehler", "Erreur", "Error"),
    "tagline": ("Only bots. Only tactics. The best code wins.", "Только боты. Только тактика. Побеждает лучший код.", "只有机器人，只有战术。最好的代码获胜。", "ボットと戦術だけ。最高のコードが勝つ。", "Nur Bots. Nur Taktik. Der beste Code gewinnt.", "Des bots, de la tactique. Le meilleur code gagne.", "Solo bots. Solo táctica. Gana el mejor código."),
    "setting": ("Verona, Italy · rooftops, cobblestones and narrow streets", "Верона · Италия — черепичные крыши, брусчатка и узкие улицы", "意大利维罗纳 · 屋顶、石板路与狭窄街道", "イタリア・ヴェローナ：屋根、石畳、細い路地", "Verona, Italien · Dächer, Kopfsteinpflaster und enge Straßen", "Vérone, Italie · toits, pavés et ruelles", "Verona, Italia · tejados, adoquines y calles estrechas"),
    "honest": ("partial", "новая (частичная)", "部分信息", "限定情報", "teilweise", "partielle", "parcial"),
    "legacy": ("legacy", "прежняя", "旧版", "従来", "klassisch", "ancienne", "anterior"),
    "info_line": ("Information: {info} · Mode: {mode} · Sites: {sites}", "Модель информации: {info} · Режим: {mode} · Точки: {sites}", "信息：{info} · 模式：{mode} · 目标点：{sites}", "情報：{info} · モード：{mode} · 拠点：{sites}", "Information: {info} · Modus: {mode} · Ziele: {sites}", "Information : {info} · Mode : {mode} · Sites : {sites}", "Información: {info} · Modo: {mode} · Zonas: {sites}"),
    "mode_bomb": ("Bomb", "Бомба", "炸弹", "爆弾", "Bombe", "Bombe", "Bomba"),
    "mode_hostage": ("Hostage", "Заложник", "人质", "人質", "Geisel", "Otage", "Rehén"),
    "mode_vip": ("VIP", "VIP", "VIP", "VIP", "VIP", "VIP", "VIP"),
    "sites_all": ("All", "Все", "全部", "すべて", "Alle", "Tous", "Todas"),
    "sites_random": ("Random", "Случайная", "随机", "ランダム", "Zufall", "Aléatoire", "Aleatoria"),
    "match": ("Single match", "Одиночный матч", "单场比赛", "シングルマッチ", "Einzelspiel", "Match unique", "Partida individual"),
    "tournament": ("Tournament", "Турнир", "锦标赛", "トーナメント", "Turnier", "Tournoi", "Torneo"),
    "tournament_menu": ("Tournament (round-robin)", "Турнир (каждый с каждым)", "锦标赛（循环赛）", "トーナメント（総当たり）", "Turnier (jeder gegen jeden)", "Tournoi (toutes rondes)", "Torneo (todos contra todos)"),
    "exit": ("Exit", "Выход", "退出", "終了", "Beenden", "Quitter", "Salir"),
    "settings": ("Settings", "Настройки", "设置", "設定", "Einstellungen", "Paramètres", "Ajustes"),
    "settings_subtitle": ("Match logging and diagnostics", "Журналы матчей и диагностика", "比赛记录与诊断", "試合ログと診断", "Matchprotokolle und Diagnose", "Journaux de match et diagnostic", "Registros y diagnóstico de partidas"),
    "logging_mode": ("Battle logs: {mode}", "Журналирование матчей: {mode}", "比赛日志：{mode}", "試合ログ：{mode}", "Spielprotokolle: {mode}", "Journaux de match : {mode}", "Registros de partida: {mode}"),
    "logging_off": ("Off", "Выключено", "关闭", "オフ", "Aus", "Désactivé", "Desactivado"),
    "logging_decisions": ("Bot decisions", "Решения ботов", "机器人决策", "ボットの判断", "Bot-Entscheidungen", "Décisions des bots", "Decisiones de bots"),
    "logging_full": ("Full replay", "Полный реплей", "完整回放", "完全リプレイ", "Vollständiges Replay", "Replay complet", "Repetición completa"),
    "logging_tournaments": ("Record tournament matches: {state}", "Записывать матчи турниров: {state}", "记录锦标赛比赛：{state}", "大会の試合を記録：{state}", "Turnierspiele aufzeichnen: {state}", "Enregistrer les matchs de tournoi : {state}", "Registrar partidas de torneo: {state}"),
    "enabled": ("On", "Да", "开", "はい", "Ein", "Oui", "Sí"),
    "disabled": ("Off", "Нет", "关", "いいえ", "Aus", "Non", "No"),
    "logging_description": ("Bot decisions saves each bot's exact observation, response, runtime status and match result. Full replay also saves every world tick and supports --verify-trace; it uses more disk space.", "«Решения ботов» сохраняет точные наблюдения, ответы, ошибки ботов и итог матча. «Полный реплей» дополнительно записывает каждый тик мира и поддерживает --verify-trace, но занимает больше места.", "“机器人决策”保存机器人收到的观察、响应、运行状态和比赛结果。“完整回放”还保存每个世界时间步并支持 --verify-trace，但占用更多磁盘空间。", "「ボットの判断」は観測、応答、実行状態、試合結果を保存します。「完全リプレイ」は各ワールド更新も保存し、--verify-trace に対応しますが、より多くのディスク容量を使います。", "Bot-Entscheidungen speichert Beobachtung, Antwort, Laufzeitstatus und Ergebnis. Das vollständige Replay speichert zusätzlich jeden Welttick und unterstützt --verify-trace, benötigt aber mehr Speicherplatz.", "Décisions des bots enregistre les observations, réponses, états d'exécution et résultats. Le replay complet enregistre aussi chaque tick du monde et prend en charge --verify-trace, mais utilise plus d'espace disque.", "Decisiones de bots guarda observaciones, respuestas, estado de ejecución y resultado. La repetición completa también guarda cada tick del mundo y admite --verify-trace, pero ocupa más espacio."),
    "logging_folder": ("Folder: {path}", "Папка: {path}", "文件夹：{path}", "フォルダー：{path}", "Ordner: {path}", "Dossier : {path}", "Carpeta: {path}"),
    "logging_started": ("Recording match to {path}", "Запись матча: {path}", "正在记录比赛：{path}", "試合を記録中：{path}", "Spiel wird aufgezeichnet: {path}", "Enregistrement du match : {path}", "Grabando partida: {path}"),
    "logging_saved": ("Match log saved: {path}", "Журнал матча сохранён: {path}", "比赛日志已保存：{path}", "試合ログを保存：{path}", "Spielprotokoll gespeichert: {path}", "Journal enregistré : {path}", "Registro guardado: {path}"),
    "how": ("HOW IT WORKS", "КАК ЭТО РАБОТАЕТ", "游戏说明", "遊び方", "SO FUNKTIONIERT'S", "COMMENT ÇA MARCHE", "CÓMO FUNCIONA"),
    "help_bot": ("Each .py file in bots/ is a team.", "Каждый .py-файл в папке bots/ — отдельная команда.", "bots/ 中每个 .py 文件都是一支队伍。", "bots/ 内の .py ファイルがそれぞれチームです。", "Jede .py-Datei in bots/ ist ein Team.", "Chaque fichier .py dans bots/ est une équipe.", "Cada archivo .py en bots/ es un equipo."),
    "help_info": ("Bots see and hear only what their view and sounds reveal.", "Боты знают только то, что видят и слышат.", "机器人只能获取视野和声音提供的信息。", "ボットが得る情報は視界と音に限られます。", "Bots wissen nur, was sie sehen und hören.", "Les bots ne savent que ce qu'ils voient et entendent.", "Los bots solo conocen lo que ven y oyen."),
    "help_error": ("A bot error or timeout forfeits its team's match.", "Ошибка или таймаут бота ведёт к поражению команды.", "机器人出错或超时，其队伍判负。", "ボットのエラーや時間切れはチームの敗北です。", "Ein Bot-Fehler oder Timeout führt zur Teamniederlage.", "Une erreur ou un délai dépassé fait perdre l'équipe.", "Un error o tiempo agotado causa la derrota del equipo."),
    "help_rounds": ("First to 11 wins; sides switch after round 10. 10:10 is a draw.", "До 11 побед; смена сторон после 10-го раунда. 10:10 — ничья.", "先赢 11 局者获胜；第 10 局后换边。10:10 为平局。", "11勝先取。10ラウンド後に交代。10:10は引き分け。", "11 Siege entscheiden; Seitenwechsel nach Runde 10. 10:10 ist ein Remis.", "11 victoires pour gagner ; changement après 10 manches. 10:10 est nul.", "Gana quien llegue a 11; cambio tras 10 rondas. 10:10 es empate."),
    "help_ticks": ("Fixed simulation ticks keep results independent of FPS and speed.", "Фиксированные тики делают результат независимым от FPS и скорости.", "固定模拟步长使结果不受帧率和速度影响。", "固定刻みのシミュレーションはFPSや速度に影響されません。", "Feste Simulationsschritte machen Ergebnisse unabhängig von FPS und Tempo.", "Les pas fixes rendent le résultat indépendant des FPS et de la vitesse.", "Los pasos fijos hacen el resultado independiente de los FPS y la velocidad."),
    "loaded": ("Teams loaded: {count}", "Загружено команд: {count}", "已加载队伍：{count}", "読み込んだチーム：{count}", "Geladene Teams: {count}", "Équipes chargées : {count}", "Equipos cargados: {count}"),
    "failed": ("Failed to load: {names}", "Не загрузились: {names}", "加载失败：{names}", "読み込み失敗：{names}", "Nicht geladen: {names}", "Échec du chargement : {names}", "No se pudieron cargar: {names}"),
    "need_bots": ("Add at least two bots to bots/ and restart.", "Положите минимум два бота в папку bots/ и перезапустите.", "请将至少两个机器人放入 bots/ 并重启。", "bots/ に2つ以上のボットを追加して再起動してください。", "Mindestens zwei Bots in bots/ ablegen und neu starten.", "Ajoutez au moins deux bots dans bots/ puis redémarrez.", "Añade al menos dos bots a bots/ y reinicia."),
    "menu_hint": ("ENTER — match · T — tournament · S — settings · F11 — fullscreen · ESC — exit", "ENTER — матч · T — турнир · S — настройки · F11 — полный экран · ESC — выход", "ENTER — 比赛 · T — 锦标赛 · S — 设置 · F11 — 全屏 · ESC — 退出", "ENTER — 試合 · T — 大会 · S — 設定 · F11 — 全画面 · ESC — 終了", "ENTER — Spiel · T — Turnier · S — Einstellungen · F11 — Vollbild · ESC — Ende", "ENTRÉE — match · T — tournoi · S — paramètres · F11 — plein écran · ÉCHAP — quitter", "ENTER — partida · T — torneo · S — ajustes · F11 — pantalla completa · ESC — salir"),
    "match_intro": ("Select two teams: the first attacks (T), the second defends (CT).", "Выберите две команды: первая атакует (T), вторая защищается (CT).", "选择两支队伍：第一支进攻（T），第二支防守（CT）。", "2チームを選択：1番目は攻撃（T）、2番目は防衛（CT）。", "Zwei Teams wählen: Das erste greift an (T), das zweite verteidigt (CT).", "Choisissez deux équipes : la première attaque (T), la seconde défend (CT).", "Elige dos equipos: el primero ataca (T), el segundo defiende (CT)."),
    "team_attack": ("TEAM 1 · T / ATTACK", "КОМАНДА 1 · T / АТАКА", "队伍 1 · T / 进攻", "チーム1 · T / 攻撃", "TEAM 1 · T / ANGRIFF", "ÉQUIPE 1 · T / ATTAQUE", "EQUIPO 1 · T / ATAQUE"),
    "team_defense": ("TEAM 2 · CT / DEFENSE", "КОМАНДА 2 · CT / ЗАЩИТА", "队伍 2 · CT / 防守", "チーム2 · CT / 防衛", "TEAM 2 · CT / VERTEIDIGUNG", "ÉQUIPE 2 · CT / DÉFENSE", "EQUIPO 2 · CT / DEFENSA"),
    "replace": ("Click a card below to replace", "нажмите на карточку ниже, чтобы заменить", "点击下方卡片更换", "下のカードをクリックして変更", "Unten ein Team zum Ersetzen anklicken", "Cliquez sur une carte pour remplacer", "Haz clic abajo para reemplazar"),
    "not_selected": ("Not selected", "не выбрана", "未选择", "未選択", "Nicht gewählt", "Non sélectionnée", "Sin seleccionar"),
    "selection_hint": ("M — random teams · S — team size · ENTER — start", "M — случайные соперники · S — размер команды · ENTER — начать", "M — 随机队伍 · S — 队伍人数 · ENTER — 开始", "M — ランダム · S — 人数 · ENTER — 開始", "M — Zufall · S — Teamgröße · ENTER — Start", "M — aléatoire · S — taille · ENTRÉE — début", "M — aleatorio · S — tamaño · ENTER — iniciar"),
    "team_size_switch": ("Bots per team: {count} (click: {other})", "Ботов в команде: {count} (нажмите — {other})", "每队机器人：{count}（点击切换为 {other}）", "チーム人数：{count}（クリックで {other}）", "Bots pro Team: {count} (Klick: {other})", "Bots par équipe : {count} (clic : {other})", "Bots por equipo: {count} (clic: {other})"),
    "team_size": ("Bots per team: {count}", "Ботов в команде: {count}", "每队机器人：{count}", "チーム人数：{count}", "Bots pro Team: {count}", "Bots par équipe : {count}", "Bots por equipo: {count}"),
    "start_match": ("START MATCH", "НАЧАТЬ МАТЧ", "开始比赛", "試合開始", "SPIEL STARTEN", "LANCER LE MATCH", "INICIAR PARTIDA"),
    "back": ("BACK", "НАЗАД", "返回", "戻る", "ZURÜCK", "RETOUR", "VOLVER"),
    "tournament_intro": ("Select participants. Each team plays every other team once: {count} matches.", "Выберите участников. Каждый сыграет с каждым один раз: {count} матчей.", "选择参赛队伍。每两队交手一次：共 {count} 场。", "参加チームを選択。全組み合わせで1試合：{count}試合。", "Teilnehmer wählen. Jedes Team spielt einmal gegen jedes: {count} Spiele.", "Choisissez les équipes. Chacune affronte les autres : {count} matchs.", "Elige participantes. Todos juegan entre sí una vez: {count} partidas."),
    "points": ("Points: win 3 · draw 1 · loss 0. Tie-break: round difference.", "Очки: победа 3 · ничья 1 · поражение 0. Тай-брейк: разница раундов.", "积分：胜 3 · 平 1 · 负 0。平分按局数差排名。", "勝ち3点・引き分け1点・負け0点。同点はラウンド差。", "Punkte: Sieg 3 · Remis 1 · Niederlage 0. Tie-Break: Rundendifferenz.", "Points : victoire 3 · nul 1 · défaite 0. Départage : différence de manches.", "Puntos: victoria 3 · empate 1 · derrota 0. Desempate: diferencia de rondas."),
    "all": ("All", "Все", "全部", "すべて", "Alle", "Tous", "Todos"),
    "none": ("None", "Никого", "全不选", "選択解除", "Keine", "Aucun", "Ninguno"),
    "start_tournament": ("START TOURNAMENT", "НАЧАТЬ ТУРНИР", "开始锦标赛", "大会開始", "TURNIER STARTEN", "LANCER LE TOURNOI", "INICIAR TORNEO"),
    "bot_grid_range": ("Teams {start}–{end} of {total} · wheel / PgUp / PgDn", "Команды {start}–{end} из {total} · колесо / PgUp / PgDn", "队伍 {start}–{end} / {total} · 滚轮 / PgUp / PgDn", "チーム {start}–{end} / {total} · ホイール / PgUp / PgDn", "Teams {start}–{end} von {total} · Mausrad / PgUp / PgDn", "Équipes {start}–{end} sur {total} · molette / PgUp / PgDn", "Equipos {start}–{end} de {total} · rueda / PgUp / PgDn"),
    "bot_grid_previous": ("Previous", "Назад по списку", "上一页", "前へ", "Zurück", "Précédent", "Anterior"),
    "bot_grid_next": ("Next", "Далее по списку", "下一页", "次へ", "Weiter", "Suivant", "Siguiente"),
    "failed_note": ("Failed to load: {names}", "Не загрузились и не участвуют: {names}", "加载失败：{names}", "読み込み失敗：{names}", "Nicht geladen: {names}", "Échec du chargement : {names}", "No se pudieron cargar: {names}"),
    "select_two": ("Select two teams", "Выберите две команды", "请选择两支队伍", "2チームを選択してください", "Zwei Teams wählen", "Choisissez deux équipes", "Elige dos equipos"),
    "distinct_teams": ("Choose two different teams", "Нужны две разные команды", "请选择两支不同的队伍", "異なる2チームを選んでください", "Zwei verschiedene Teams wählen", "Choisissez deux équipes différentes", "Elige dos equipos diferentes"),
    "tournament_min": ("A tournament needs at least two teams", "Для турнира нужно минимум две команды", "锦标赛至少需要两支队伍", "大会には2チーム以上が必要です", "Ein Turnier braucht mindestens zwei Teams", "Un tournoi nécessite au moins deux équipes", "Un torneo necesita al menos dos equipos"),
    "instant": ("INSTANT", "МГНОВЕННО", "即时", "即時", "SOFORT", "INSTANTANÉ", "INSTANTÁNEO"),
    "bot_timeout": ("A bot exceeded its time limit", "Один из ботов превысил лимит времени", "机器人超过时间限制", "ボットが制限時間を超えました", "Ein Bot hat das Zeitlimit überschritten", "Un bot a dépassé le délai", "Un bot superó el límite de tiempo"),
    "failure_timeout": ("timeout", "таймаут", "超时", "タイムアウト", "Zeitüberschreitung", "délai dépassé", "tiempo agotado"),
    "failure_method_timeout": ("time limit exceeded in {method}()", "превышен лимит в {method}()", "{method}() 超时", "{method}() が制限時間を超過", "Zeitlimit in {method}() überschritten", "délai dépassé dans {method}()", "tiempo excedido en {method}()"),
    "failure_method_timeout_ms": ("{ms} ms limit exceeded in {method}()", "превышен лимит {ms} мс в {method}()", "{method}() 超过 {ms} 毫秒限制", "{method}() が {ms} ミリ秒の制限を超過", "{ms}-ms-Limit in {method}() überschritten", "limite de {ms} ms dépassée dans {method}()", "límite de {ms} ms excedido en {method}()"),
    "failure_player": ("player {number}", "игрок {number}", "玩家 {number}", "プレイヤー {number}", "Spieler {number}", "joueur {number}", "jugador {number}"),
    "failure_constructor_timeout": ("constructor did not respond within {seconds} s", "конструктор не ответил за {seconds} с", "构造函数在 {seconds} 秒内未响应", "コンストラクターが {seconds} 秒以内に応答しませんでした", "Konstruktor antwortete nicht innerhalb von {seconds} s", "constructeur sans réponse après {seconds} s", "el constructor no respondió en {seconds} s"),
    "failure_no_class": ("bot class not found", "класс бота не найден", "未找到机器人类", "ボットクラスが見つかりません", "Bot-Klasse nicht gefunden", "classe du bot introuvable", "no se encontró la clase del bot"),
    "failure_no_update_class": ("AttributeError: no Bot class with update() in file", "AttributeError: в файле нет класса Bot с методом update()", "AttributeError: 文件中没有带 update() 的 Bot 类", "AttributeError: update() を持つ Bot クラスがありません", "AttributeError: keine Bot-Klasse mit update() in der Datei", "AttributeError: aucune classe Bot avec update() dans le fichier", "AttributeError: no hay clase Bot con update() en el archivo"),
    "preparing": ("Preparing the next match…", "Подготовка следующего матча…", "正在准备下一场比赛…", "次の試合を準備中…", "Nächstes Spiel wird vorbereitet…", "Préparation du prochain match…", "Preparando la siguiente partida…"),
    "protocol": ("Protocol: {path}", "Протокол: {path}", "比赛记录：{path}", "記録：{path}", "Protokoll: {path}", "Compte rendu : {path}", "Acta: {path}"),
    "save_error": ("Could not save: {error}", "Не удалось сохранить: {error}", "保存失败：{error}", "保存できません：{error}", "Speichern fehlgeschlagen: {error}", "Enregistrement impossible : {error}", "No se pudo guardar: {error}"),
    "side_attack": ("T / Attack", "T / Атака", "T / 进攻", "T / 攻撃", "T / Angriff", "T / Attaque", "T / Ataque"),
    "side_defense": ("CT / Defense", "CT / Защита", "CT / 防守", "CT / 防衛", "CT / Verteidigung", "CT / Défense", "CT / Defensa"),
    "map_label": ("VERONA · ITALY", "ВЕРОНА · ИТАЛИЯ", "维罗纳 · 意大利", "ヴェローナ · イタリア", "VERONA · ITALIEN", "VÉRONE · ITALIE", "VERONA · ITALIA"),
    "knife": ("Knife", "Нож", "刀", "ナイフ", "Messer", "Couteau", "Cuchillo"),
    "fire": ("Fire", "Огонь", "火焰", "炎", "Feuer", "Feu", "Fuego"),
    "buy": ("BUY {time}", "ЗАКУПКА {time}", "购买 {time}", "購入 {time}", "KAUF {time}", "ACHAT {time}", "COMPRA {time}"),
    "round_end": ("ROUND OVER", "КОНЕЦ РАУНДА", "本局结束", "ラウンド終了", "RUNDE BEENDET", "FIN DE MANCHE", "FIN DE RONDA"),
    "round_number": ("ROUND {number} / {total}", "РАУНД {number} / {total}", "第 {number} / {total} 局", "ラウンド {number} / {total}", "RUNDE {number} / {total}", "MANCHE {number} / {total}", "RONDA {number} / {total}"),
    "alive": ("Alive {count}", "живых {count}", "存活 {count}", "生存 {count}", "Am Leben {count}", "En vie {count}", "Vivos {count}"),
    "roster": ("ROSTER", "СОСТАВ", "阵容", "メンバー", "TEAM", "EFFECTIF", "PLANTILLA"),
    "speed_zoom": ("Speed: {speed} · zoom: {zoom}%", "Скорость: {speed} · масштаб: {zoom}%", "速度：{speed} · 缩放：{zoom}%", "速度：{speed} · ズーム：{zoom}%", "Tempo: {speed} · Zoom: {zoom}%", "Vitesse : {speed} · zoom : {zoom}%", "Velocidad: {speed} · zoom: {zoom}%"),
    "pause": ("PAUSED", "ПАУЗА", "暂停", "一時停止", "PAUSE", "PAUSE", "PAUSA"),
    "speed_hint": ("1/2/5 — speed · 0 — instant", "1/2/5 — темп · 0 — мгновенно", "1/2/5 — 速度 · 0 — 即时", "1/2/5 — 速度 · 0 — 即時", "1/2/5 — Tempo · 0 — sofort", "1/2/5 — vitesse · 0 — instantané", "1/2/5 — velocidad · 0 — instantáneo"),
    "zoom_hint": ("Wheel / +− — zoom", "Колесо / +− — масштаб", "滚轮 / +− — 缩放", "ホイール / +− — ズーム", "Rad / +− — Zoom", "Molette / +− — zoom", "Rueda / +− — zoom"),
    "camera_hint": ("Arrows / right mouse — camera · C — center", "Стрелки / ПКМ — камера · C — центр", "方向键 / 右键 — 镜头 · C — 居中", "矢印 / 右クリック — カメラ · C — 中央", "Pfeile / rechte Maus — Kamera · C — Mitte", "Flèches / clic droit — caméra · C — centre", "Flechas / clic derecho — cámara · C — centrar"),
    "pause_hint": ("F11 — fullscreen · SPACE — pause", "F11 — полный экран · ПРОБЕЛ — пауза", "F11 — 全屏 · 空格 — 暂停", "F11 — 全画面 · SPACE — 一時停止", "F11 — Vollbild · LEERTASTE — Pause", "F11 — plein écran · ESPACE — pause", "F11 — pantalla completa · ESPACIO — pausa"),
    "protocol_hint": ("P — protocol · ESC — menu", "P — протокол · ESC — меню", "P — 记录 · ESC — 菜单", "P — 記録 · ESC — メニュー", "P — Protokoll · ESC — Menü", "P — compte rendu · ÉCHAP — menu", "P — acta · ESC — menú"),
    "menu_back_hint": ("ESC — menu", "ESC — меню", "ESC — 菜单", "ESC — メニュー", "ESC — Menü", "ÉCHAP — menu", "ESC — menú"),
    "match_progress": ("Match {current}/{total}", "матч {current}/{total}", "比赛 {current}/{total}", "試合 {current}/{total}", "Spiel {current}/{total}", "Match {current}/{total}", "Partida {current}/{total}"),
    "table_header": ("#  Team       P  W  D  L +/- Pt", "#  Команда    И  В  Н  П +/- О", "#  队伍       场 胜 平 负 +/- 分", "#  チーム     試 勝 分 敗 +/- 点", "#  Team       S  G  U  V +/- P", "#  Équipe     J  G  N  P +/- Pt", "#  Equipo     J  G  E  P +/- Pt"),
    "history": ("ROUND HISTORY", "ИСТОРИЯ РАУНДОВ", "回合记录", "ラウンド履歴", "RUNDENVERLAUF", "HISTORIQUE DES MANCHES", "HISTORIAL DE RONDAS"),
    "continue": ("SPACE — continue", "ПРОБЕЛ — продолжить", "空格 — 继续", "SPACE — 再開", "LEERTASTE — weiter", "ESPACE — continuer", "ESPACIO — continuar"),
    "draw": ("DRAW", "НИЧЬЯ", "平局", "引き分け", "UNENTSCHIEDEN", "MATCH NUL", "EMPATE"),
    "double_forfeit": ("DOUBLE FORFEIT", "ДВОЙНОЕ ПОРАЖЕНИЕ", "双方判负", "両チーム不戦敗", "DOPPELTE AUFGABE", "DOUBLE FORFAIT", "DOBLE DERROTA TÉCNICA"),
    "victory": ("VICTORY: {name}", "ПОБЕДА: {name}", "胜利：{name}", "勝利：{name}", "SIEG: {name}", "VICTOIRE : {name}", "VICTORIA: {name}"),
    "restart_hint": ("R — new match · ESC — menu", "R — новый матч · ESC — в меню", "R — 新比赛 · ESC — 菜单", "R — 新しい試合 · ESC — メニュー", "R — neues Spiel · ESC — Menü", "R — nouveau match · ÉCHAP — menu", "R — nueva partida · ESC — menú"),
    "tournament_finished": ("TOURNAMENT COMPLETE", "ТУРНИР ЗАВЕРШЁН", "锦标赛结束", "大会終了", "TURNIER BEENDET", "TOURNOI TERMINÉ", "TORNEO FINALIZADO"),
    "tournament_points": ("win 3 · draw 1 · loss 0 | tie-break: points → round difference → rounds", "победа 3 · ничья 1 · поражение 0 | тай-брейк: очки → разница раундов → раунды", "胜 3 · 平 1 · 负 0 | 排名：积分 → 净胜局 → 胜局", "勝ち3 · 引き分け1 · 負け0 | 順位：点数 → ラウンド差 → 勝利数", "Sieg 3 · Remis 1 · Niederlage 0 | Wertung: Punkte → Rundendifferenz → Runden", "victoire 3 · nul 1 · défaite 0 | départage : points → différence → manches", "victoria 3 · empate 1 · derrota 0 | desempate: puntos → diferencia → rondas"),
    "final_header": ("#  Team                    P   W   D   L    Rounds   +/- Points", "#  Команда                 И   В   Н   П    Раунды   +/- Очки", "#  队伍                    场   胜   平   负      局数   +/- 积分", "#  チーム                  試   勝   分   敗      ラウンド +/- 点", "#  Team                    S   G   U   V    Runden   +/- Punkte", "#  Équipe                  J   G   N   P   Manches   +/- Points", "#  Equipo                  J   G   E   P    Rondas   +/- Puntos"),
    "matches": ("MATCHES", "МАТЧИ", "比赛", "試合", "SPIELE", "MATCHS", "PARTIDAS"),
    "outcome_draw": ("draw", "ничья", "平局", "引き分け", "Remis", "match nul", "empate"),
    "outcome_double": ("double forfeit", "двойное техническое поражение", "双方技术判负", "両チーム不戦敗", "doppelte Aufgabe", "double forfait", "doble derrota técnica"),
    "outcome_win": ("{name} wins", "победа {name}", "{name} 获胜", "{name} の勝利", "Sieg für {name}", "victoire de {name}", "victoria de {name}"),
    "outcome_forfeit": (" (forfeit)", " (техническая)", "（技术判负）", "（不戦勝）", " (Aufgabe)", " (forfait)", " (técnica)"),
    "more_matches": ("…{count} more matches in protocol", "…ещё {count} матчей — в протоколе", "…另有 {count} 场比赛见记录", "…残り {count} 試合は記録を参照", "…{count} weitere Spiele im Protokoll", "…{count} matchs de plus dans le compte rendu", "…{count} partidas más en el acta"),
    "final_hint": ("P — save protocol · ENTER — new tournament · ESC — menu", "P — сохранить протокол · ENTER — новый турнир · ESC — в меню", "P — 保存记录 · ENTER — 新锦标赛 · ESC — 菜单", "P — 記録を保存 · ENTER — 新大会 · ESC — メニュー", "P — Protokoll speichern · ENTER — neues Turnier · ESC — Menü", "P — enregistrer · ENTRÉE — nouveau tournoi · ÉCHAP — menu", "P — guardar acta · ENTER — nuevo torneo · ESC — menú"),
    "reason_elimination": ("elimination", "уничтожение", "全歼", "全滅", "Eliminierung", "élimination", "eliminación"),
    "reason_time": ("time expired", "время истекло", "时间结束", "時間切れ", "Zeit abgelaufen", "temps écoulé", "tiempo agotado"),
    "reason_bomb_exploded": ("bomb exploded", "бомба взорвана", "炸弹爆炸", "爆弾爆発", "Bombe explodiert", "bombe explosée", "bomba explotada"),
    "reason_bomb_defused": ("bomb defused", "бомба разминирована", "炸弹已拆除", "爆弾解除", "Bombe entschärft", "bombe désamorcée", "bomba desactivada"),
    "reason_hostage_rescued": ("hostage rescued", "заложник спасён", "人质获救", "人質救出", "Geisel gerettet", "otage sauvé", "rehén rescatado"),
    "reason_vip_extracted": ("VIP extracted", "VIP эвакуирован", "VIP 已撤离", "VIP 脱出", "VIP evakuiert", "VIP évacué", "VIP evacuado"),
    "reason_vip_killed": ("VIP killed", "VIP убит", "VIP 被击杀", "VIP 死亡", "VIP getötet", "VIP éliminé", "VIP eliminado"),
    "event_sides": ("Teams switched sides", "Команды поменялись сторонами", "队伍已换边", "チームの陣営が交代しました", "Teams haben die Seiten gewechselt", "Les équipes ont changé de camp", "Los equipos cambiaron de bando"),
    "event_round": ("Round {number}: buy phase", "Раунд {number}: закупка", "第 {number} 局：购买阶段", "ラウンド {number}：購入フェーズ", "Runde {number}: Kaufphase", "Manche {number} : achats", "Ronda {number}: fase de compra"),
    "event_go": ("Go!", "В бой!", "开始！", "開始！", "Los!", "À l'attaque !", "¡Adelante!"),
    "event_bomb_dropped": ("Bomb dropped", "Бомба сброшена", "炸弹已掉落", "爆弾が落ちた", "Bombe fallen gelassen", "Bombe abandonnée", "Bomba soltada"),
    "event_bomb_pickup": ("{name} picked up the bomb", "{name} подобрал бомбу", "{name} 捡起了炸弹", "{name} が爆弾を拾った", "{name} hat die Bombe aufgenommen", "{name} a ramassé la bombe", "{name} recogió la bomba"),
    "event_planted": ("Bomb planted at {site}{actor}", "Бомба заложена на точке {site}{actor}", "炸弹已安放在 {site}{actor}", "{site} に爆弾設置{actor}", "Bombe bei {site} gelegt{actor}", "Bombe posée en {site}{actor}", "Bomba colocada en {site}{actor}"),
    "event_defused": ("Bomb defused{actor}", "Бомба разминирована{actor}", "炸弹已拆除{actor}", "爆弾解除{actor}", "Bombe entschärft{actor}", "Bombe désamorcée{actor}", "Bomba desactivada{actor}"),
    "event_exploded": ("Bomb exploded!", "Бомба взорвалась!", "炸弹爆炸！", "爆弾が爆発！", "Bombe explodiert!", "La bombe a explosé !", "¡La bomba explotó!"),
    "event_round_end": ("Round {number}: {name} — {reason} (loss bonus ${bonus})", "Раунд {number}: {name} — {reason} (бонус проигравшим ${bonus})", "第 {number} 局：{name} — {reason}（败方补偿 ${bonus}）", "ラウンド {number}：{name} — {reason}（敗北ボーナス ${bonus}）", "Runde {number}: {name} — {reason} (Verliererbonus ${bonus})", "Manche {number} : {name} — {reason} (bonus de défaite ${bonus})", "Ronda {number}: {name} — {reason} (bono de derrota ${bonus})"),
}

_CODES = tuple(LANGUAGES)
TRANSLATIONS = {
    code: {key: values[index] for key, values in _ROWS.items()}
    for index, code in enumerate(_CODES)
}


def translate(language: str, key: str, **values: object) -> str:
    """Translate a known interface key and interpolate named values."""
    return TRANSLATIONS[language][key].format(**values)


def settings_path() -> Path:
    """Return a per-user configuration path without modifying the workspace."""
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "TopDownTactics" / "settings.json"


def _read_settings(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as stream:
            data = json.load(stream)
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("settings must be a JSON object")
    return data


def _write_settings(data: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".settings-", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False)
            stream.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load_language(path: Path | None = None) -> str:
    """Load the selected language; missing settings default to English."""
    path = settings_path() if path is None else path
    try:
        with path.open(encoding="utf-8") as stream:
            data = json.load(stream)
        if (not isinstance(data, dict) or not isinstance(data.get("language"), str)
                or data["language"] not in LANGUAGES):
            raise ValueError("invalid language setting")
        return data["language"]
    except FileNotFoundError:
        return "en"
    except (OSError, ValueError, UnicodeError) as exc:
        warnings.warn(f"Could not load language settings from {path}: {exc}", RuntimeWarning)
        return "en"


def save_language(language: str, path: Path | None = None) -> None:
    """Persist a supported language using an atomic replacement."""
    if language not in LANGUAGES:
        raise ValueError(f"Unsupported language: {language}")
    path = settings_path() if path is None else path
    try:
        data = _read_settings(path)
    except (ValueError, UnicodeError):
        data = {}
    data["language"] = language
    _write_settings(data, path)


def load_logging_settings(path: Path | None = None) -> tuple[str, bool]:
    """Load match logging preferences; automatic logging is off by default."""
    path = settings_path() if path is None else path
    try:
        data = _read_settings(path)
        mode = data.get("match_logging", "off")
        log_tournaments = data.get("log_tournaments", True)
        if mode not in LOGGING_MODES or type(log_tournaments) is not bool:
            raise ValueError("invalid match logging settings")
        return mode, log_tournaments
    except (OSError, ValueError, UnicodeError) as exc:
        warnings.warn(f"Could not load match logging settings from {path}: {exc}",
                      RuntimeWarning)
        return "off", True


def save_logging_settings(mode: str, log_tournaments: bool,
                          path: Path | None = None) -> None:
    """Persist match logging preferences without replacing other settings."""
    if mode not in LOGGING_MODES or type(log_tournaments) is not bool:
        raise ValueError("Invalid match logging settings")
    path = settings_path() if path is None else path
    data = _read_settings(path)
    data["match_logging"] = mode
    data["log_tournaments"] = log_tournaments
    _write_settings(data, path)

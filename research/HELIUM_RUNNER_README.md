# ALFA HELIUM V3 FINAL — інструкція розгортання, відновлення та зупинки (для Майка)

## Межі та гарантії V3 FINAL
- Режим за замовчуванням: `NATIVE_ARM_A_FILTER_COHORT_ACCOUNT_PROXY` (фільтр-когорта + 3 окремі рахунки по `100.00 USDT`: `CONTROL`, `HELIUM-1`, `HELIUM-2`).
- Експериментальний модуль `research/helium_sim_probe.py` (`SimAccount`, `assess_market_stream`) відокремлений від робочого режиму. Якщо відсутні живі потоки M1 / mark / L2, він явно повертає `NEEDS_M1_MARK_STREAM` і не вигадує дані та не блокує основну когорту.
- Не змінює `main`, primary `PAPER`, `SL/TP/BE`, затверджений ризик (немає штучного ліміту `5 USDT`), часткові закриття чи книги Shadow A/B/C і `TARGET10 Adaptive`.
- Конкурентність: ексклюзивне ОС-блокування `fcntl.flock` на весь цикл `READ -> VALIDATE -> ADVANCE -> COMMIT`. Після аварійного завершення процесу ядро ОС автоматично звільняє lock.
- Автоматичне відновлення: при перериванні на будь-якому етапі запису (`state.json`, `control.ledger.json`, `helium_1.ledger.json`, `helium_2.ledger.json`, `manifest.json`) наступний запуск автоматично відкочується до `state.prev.json` або завершує транзакцію без втрати підтверджених записів і без дублювання угод. При неможливості безпечного відновлення — зупинка з кодом `3` (`INTEGRITY_HALT`).
- Незалежний контроль цілісності: для безперервного режиму `--loop` зовнішній `checkpoint_file` (`FileCheckpointStore` **поза** `state_dir`) є **обов’язковим** (без нього runner завершується з кодом `2`; запуск без checkpoint дозволений лише з явним тестовим прапором `--allow-no-checkpoint-test-mode`). Перед створенням genesis обов’язково перевіряється наявність checkpoint: якщо checkpoint уже існує, а локальний стан відсутній — створення genesis та перезапис checkpoint блокуються (`GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT`). `GitHubAppCheckpointAdapter` є **лише контрактом/заглушкою інтерфейсу** і потребує явного підключення чинного приватного транспорту ALFA (`ops/alfa_shadow_transport.py`); це **не** готова live-інтеграція.
- Приватність за замовчуванням: `stdout`/`stderr` runner і CLI виводять лише безпечний операційний статус (без балансів, PnL, символів, позицій і журналів). Усі файли, включно з тимчасовими `.tmp` і резервними копіями, створюються з правами `0600` у директоріях `0700`. Прапор `--print-private-summary` дозволений **лише** в приватному TTY.
- Залежності: **лише Python 3.11+ stdlib** та локальний `git` (платні тарифи не потрібні).

## Одна послідовність команд для розгортання Майком
```bash
# 1. Застосувати патч поверх PR #27 (fe7f7e4) у чисту гілку
git fetch origin
git checkout -b fix/pr27-helium-v3-final fe7f7e4
git am 0001-helium-v3-final.patch

# 2. Прогнати всі регресійні та V3 тести
python3 -m unittest -v research.test_impulse_band_gate research.test_shadow_impulse_rehab research.test_helium_prospective research.test_helium_v3_release

# 3. Створити приватні директорії ПОЗА Git-репозиторієм (окремо ledger і checkpoint)
sudo mkdir -p /var/lib/alfa-helium-private /var/lib/alfa-helium-witness /etc/alfa-helium
sudo chmod 700 /var/lib/alfa-helium-private /var/lib/alfa-helium-witness
sudo cp research/helium_runner.config.example.json /etc/alfa-helium/config.json
# Відредагувати repo_dir, state_dir, checkpoint_file у /etc/alfa-helium/config.json

# 4. Перевірка без запису (--dry-run)
python3 -m research.helium_runner --config /etc/alfa-helium/config.json --dry-run --once

# 5. Ініціалізація та перший цикл
python3 -m research.helium_runner --config /etc/alfa-helium/config.json --once

# 6. Постійний фоновий запуск (120 сек) — через systemd / tmux / supervisor
python3 -m research.helium_runner --config /etc/alfa-helium/config.json --loop --interval 120
```

## Перевірка цілісності та статусу (приватно, без витоків)
```bash
python3 -m research.helium_prospective verify --state-dir /var/lib/alfa-helium-private --checkpoint-file /var/lib/alfa-helium-witness/checkpoint.json
python3 -m research.helium_prospective status --state-dir /var/lib/alfa-helium-private --checkpoint-file /var/lib/alfa-helium-witness/checkpoint.json
# Лише у приватному локальному TTY (не для CI/Actions):
python3 -m research.helium_prospective status --state-dir /var/lib/alfa-helium-private --print-private-summary
```

## Керівництво з відновлення після збоїв (Crash Recovery)
1. **Код виходу `0`:** цикл пройшов штатно (`INITIALIZED`, `ADVANCED` або `UP_TO_DATE`).
2. **Обірвана транзакція (`transaction.json` має `"phase": "IN_PROGRESS"`):** при наступному запуску runner/CLI **автоматично** перевіряє `prev_state_sha256` у `state.prev.json`, відновлює останній підтверджений стан і атомарно перезаписує журнали. Нічого вручну видаляти не потрібно.
3. **Код виходу `3` (`INTEGRITY_HALT`):** запис автоматично заблоковано. Можливі причини:
   - `LOCAL_ROLLBACK_DETECTED` або `CHECKPOINT_MISMATCH` — локальну директорію відкочено або змінено незалежний checkpoint.
   - `TX_ID_MISMATCH` — розбіжність між `transaction.json`, `manifest.json` та `state.json`.
   - `CHECKSUM_MISMATCH` — пошкоджено або змінено приватний файл журналу.
   - `RECOVERY_FAILED` — `state.prev.json` відсутній або не збігається з `prev_state_sha256`.
   - **Дія:** НЕ скидати стан і не видаляти `checkpoint.json` без аудиту. Перевірити `verify`, порівняти журнали з останнім захищеним бекапом та перевірити `git log origin/alfa-runtime`.

## Безпечна зупинка (Safe Shutdown)
- Надіслати `SIGTERM` (`kill -TERM <PID>`) або `SIGINT` (`Ctrl+C`).
- Runner обробляє сигнали граціозно: поточний цикл під `flock` завершується повністю (або комітиться атомарно), після чого цикл зупиняється без залишкових `.tmp` файлів і блокувань.
- При аварійному `SIGKILL` (`kill -9`) ОС звільняє `fcntl.flock` автоматично, а наступний запуск відновлює транзакцію через `state.prev.json`.

## Приватні файли (ніколи не комітити в Git / Actions / артефакти)
- У `state_dir` (`0700`, файли `0600`): `.helium.lock`, `state.json`, `state.prev.json`, `manifest.json`, `transaction.json`, `control.ledger.json`, `helium_1.ledger.json`, `helium_2.ledger.json`.
- Поза `state_dir`: `checkpoint.json` (`0600`, містить лише метадані без торгових результатів: `tx_id`, `cycles`, `cursor_source`, `cursor_ts`, `manifest_sha256`, `seq`).

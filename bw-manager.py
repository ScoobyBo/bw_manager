import subprocess
import json
import base64
import argparse
import sys
import importlib.util
import os
import platform

_yaml = None  



#Запускает команду Bitwarden CLI (bw) с учётом BW_SESSION и возвращает её результат
def run_bw(cmd, input_data=None):
    env = os.environ.copy()
    try:
        return subprocess.check_output(cmd, input=input_data, stderr=subprocess.STDOUT, env=env).decode().strip()
    except subprocess.CalledProcessError as e:
        print(f"[Ошибка] Команда {' '.join(cmd)} завершилась с ошибкой:\n{e.output.decode()}")
        sys.exit(1)



# Проверяет установлен ли pyyaml, если нет — устанавливает
def check_pyyaml():
    if importlib.util.find_spec("yaml") is None:
        print("[!] PyYAML не найден, устанавливаю...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyyaml"])
    else:
        print("[OK] PyYAML установлен")



# Подрубает pyyaml ленивым способом, чтобы скрипт не упал на моменте инициализации
def get_yaml():
    global _yaml
    if _yaml is None:
        try:
            import yaml
            _yaml = yaml
        except ImportError:
            print("[Ошибка] Модуль PyYAML не найден. Запустите сначала: python bw_manager.py init-env")
            sys.exit(1)
    return _yaml



# Подготавливает окружение: проверка pyyaml, login, unlock, установка BW_SESSION
def init_env():
    check_pyyaml()
    # Проверяет статус Bitwarden
    try:
        status = json.loads(run_bw(["bw", "status"]))
    except Exception:
        print("[Ошибка] Не удалось получить статус Bitwarden CLI. Установлен ли bw?")
        sys.exit(1)

    if status.get("status") != "unlocked":
        if status.get("status") == "unauthenticated":
            print("[!] Пользователь не залогинен. Запускаю bw login (введите e-mail и пароль)...")
            subprocess.call(["bw", "login"]) 
        print("[!] Хранилище заблокировано. Выполняю bw unlock (введите мастер-пароль)...")
        session_key = subprocess.check_output(["bw", "unlock", "--raw"]).decode().strip()
        set_session(session_key)
    else:
        print("[OK] Хранилище уже разблокировано")



# Устанавливает переменную окружения BW_SESSION для Linux и Windows
def set_session(session_key):
    if not session_key:
        print("[Ошибка] Не удалось получить сессионный ключ")
        sys.exit(1)

    os.environ["BW_SESSION"] = session_key  

    if system == "windows":
        subprocess.call(["setx", "BW_SESSION", session_key])
        print("[OK] Сессионный ключ сохранён в переменной окружения (Windows)")
    else:
        print(f'[OK] Сессионный ключ установлен. Чтобы использовать в других сессиях, выполните:\n\n'
              f'export BW_SESSION="{session_key}"\n')



# Получает ID организации по имени
def get_org_id(name):
    orgs = json.loads(run_bw(["bw", "list", "organizations"]))
    for o in orgs:
        if o['name'] == name:
            print(f"[OK] Найдена организация '{name}' с ID {o['id']}")
            return o['id']
    print(f"[Ошибка] Организация с именем '{name}' не найдена")
    sys.exit(1)



# Получает ID текущего пользователя в рамках организации
def get_user_id(org_id):
    email = json.loads(run_bw(["bw", "status"]))['userEmail']
    members = json.loads(run_bw(["bw", "list", "org-members", "--organizationid", org_id]))
    for m in members:
        if m['email'] == email:
            print(f"[OK] Найден пользователь {email} с ID {m['id']}")
            return m['id']
    print(f"[Ошибка] Пользователь {email} не найден в организации {org_id}")
    sys.exit(1)



# Ищет коллекцию по имени и возвращает её ID (или None)
def get_coll_id(org_id, name):
    colls = json.loads(run_bw(["bw", "list", "org-collections", "--organizationid", org_id]))
    for c in colls:
        if c['name'] == name:
            print(f"[OK] Коллекция '{name}' найдена (ID {c['id']})")
            return c['id']
    return None



# Создаёт новую коллекцию в организации
def create_collection(org_id, name):
    tpl = json.loads(run_bw(["bw", "get", "template", "org-collection"]))
    tpl.update({
        "organizationId": org_id,
        "name": name,
        "groups": [],
        "users": [{
            "id": get_user_id(org_id),
            "manage": True,
            "readOnly": False,
            "hidePasswords": False
        }]
    })
    enc = base64.b64encode(json.dumps(tpl).encode()).decode()
    out = run_bw(["bw", "create", "org-collection", "--organizationid", org_id, enc])
    cid = json.loads(out)['id']
    print(f"[OK] Создана коллекция '{name}' с ID {cid}")
    return cid



# Настройка кастомного Bitwarden сервера
def configure_server():
    server = input("Введите URL вашего Bitwarden сервера (например, https://vault.example.com): ").strip()
    if not server.startswith("http"):
        print("[Ошибка] URL должен начинаться с http:// или https://")
        return
    try:
        run_bw(["bw", "config", "server", server])
        print(f"[OK] Сервер настроен: {server}")
    except Exception as e:
        print(f"[Ошибка] Не удалось настроить сервер: {e}")



# Создаёт новый логин (item) в коллекции
def create_item(org_id, coll_id, group, key, val):

    tpl = json.loads(run_bw(["bw", "get", "template", "item"]))
    tpl.update({
        "organizationId": org_id,
        "collectionIds": [coll_id],
        "name": f"{group} {key}",
        "login": {
            "username": str(key),
            "password": str(val)
        }
    })
    enc = base64.b64encode(json.dumps(tpl).encode()).decode()
    run_bw(["bw", "create", "item", "--organizationid", org_id, enc])
    print(f"[OK] Добавлен item: группа='{group}', логин='{key}'")


def menu():

    while True:
        print("\nВыберите действие:")
        print("1. init-env")
        print("2. create-collections")
        print("3. add-items")
        print("4. configure-server")
        print("0. выход")

        choice = input("> ").strip()

        if choice == "1":
            init_env()

        elif choice == "2":
            org = input("Введите имя организации: ").strip()
            file = input("Введите путь к файлу с коллекциями: ").strip()
            org_id = get_org_id(org)
            with open(file, encoding='utf-8') as f:
                for name in [l.strip() for l in f if l.strip()]:
                    if not get_coll_id(org_id, name):
                        create_collection(org_id, name)
                    else:
                        print(f"[Пропуск] Коллекция '{name}' уже существует")

        elif choice == "3":
            org = input("Введите имя организации: ").strip()
            coll = input("Введите имя коллекции: ").strip()
            file = input("Введите путь к YAML-файлу с логинами: ").strip()
            org_id = get_org_id(org)
            coll_id = get_coll_id(org_id, coll) or create_collection(org_id, coll)
            with open(file, encoding='utf-8') as f:
                yaml = get_yaml()
                data = yaml.safe_load(f)
            if not isinstance(data, dict):
                print(f"[Ошибка] Файл {file} имеет неверный формат YAML")
                continue
            for g, pairs in data.items():
                if not isinstance(pairs, dict):
                    print(f"[Ошибка] В группе '{g}' данные должны быть словарём username: password")
                    continue
                for k, v in pairs.items():
                    create_item(org_id, coll_id, g, k, v)
            
        elif choice == "4":
            configure_server()

        elif choice == "0":
            print("Выход...")
            break

        else:
            print("[Ошибка] Неверный выбор, попробуйте снова.")


def main():

    menu()


if __name__ == "__main__":
    main()

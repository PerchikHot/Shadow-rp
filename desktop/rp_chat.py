"""Shadow RP desktop: local character chats and optional OpenAI-compatible AI."""
import os
import threading
import tkinter as tk
from pathlib import Path
from unicodedata import normalize
from tkinter import filedialog, messagebox, simpledialog, scrolledtext
from rp_backup import (encode_backup, decode_backup, merge_backups,
                       merge_backups_as_copies, export_character, MAX_BYTES)
from rp_storage import (load_data, save_data, create_import_checkpoint,
                        load_last_character, remember_last_character, load_drafts, save_drafts)
from rp_bookmarks import (Bookmark, create_bookmark, load_bookmarks, resolve_bookmark,
                          save_bookmarks, set_bookmark)
from rp_scene_export import scene_text, write_scene
from rp_context import build_rp_messages, validate_endpoint
from rp_memory import exchange_at, pin_last_exchange
from rp_lorebook import parse_lorebook
from rp_history import (parse_search_query, search_dialogue, rewind_to_user_turn, branch_from_user_turn,
                        branch_from_saved_turn, fresh_story_from_card)
from rp_reply_safety import card_context, can_apply_reply, has_continuation_anchor
from rp_transport import chat_completion
from rp_scenarios import SCENARIOS, scenario_by_index

DATA = Path(os.environ.get("APPDATA", str(Path.home()))) / "ShadowRP" / "chats.json"
BG, PANEL, FG, BLUE = "#080f20", "#172640", "#edf5ff", "#60baff"
CONTINUE_SCENE = (
    "Continue the current scene from where it stopped. Add the next story beat "
    "through your character or the environment without repeating the last reply. "
    "Do not speak, decide, or act for the player. This is a continuation command, "
    "not new player dialogue."
)


def filter_character_names(names, query):
    """Case-insensitive sidebar search; never modifies character storage."""
    if not isinstance(query, str):
        raise ValueError("Search text must be a string")
    needle = query.strip().casefold()
    return [name for name in names if needle in name.casefold()]


def _global_search_query(query):
    if not isinstance(query, str):
        raise ValueError("Введите текст для поиска.")
    if len(query) > 1024:
        raise ValueError("Сократи запрос: не больше 1024 символов вместе с фильтром и пробелами.")
    _, role_filter = parse_search_query(query)
    phrase = query
    if role_filter is not None:
        parts = query.strip().split(maxsplit=1)
        phrase = parts[1] if len(parts) == 2 else ""
    needle = " ".join(normalize("NFC", phrase).split())
    # Match the user's visible phrase limit before case folding can expand it.
    if len(needle) > 200:
        raise ValueError("Сократи фразу для поиска до 200 символов, не считая фильтра.")
    return needle.casefold(), role_filter


def search_all_stories(characters, query, limit=150):
    """Search every saved character story without changing or exporting private data."""
    try:
        needle, role_filter = _global_search_query(query)
    except ValueError:
        return []
    if not needle:
        return []
    results = []
    for name, card in characters.items():
        if not isinstance(card, dict):
            continue
        for index, turn in enumerate(card.get("messages", [])):
            if not isinstance(turn, dict) or not isinstance(turn.get("content"), str):
                continue
            if role_filter is not None and turn.get("role") != role_filter:
                continue
            # Normalize only the displayed preview; saved dialogue stays untouched.
            content = " ".join(normalize("NFC", turn["content"]).split())
            folded = content.casefold()
            at = folded.find(needle)
            if at < 0:
                continue
            if len(folded) == len(content):
                match_end = at + len(needle)
            else:
                # A casefold expansion is atomic in the original dialogue.
                # "ss" may match "ß", but a lone "s" must not match half of it.
                boundaries = {0: 0}
                offset = 0
                for position, char in enumerate(content, 1):
                    offset += len(char.casefold())
                    boundaries[offset] = position
                while at >= 0:
                    match_end = at + len(needle)
                    if at in boundaries and match_end in boundaries:
                        at, match_end = boundaries[at], boundaries[match_end]
                        break
                    at = folded.find(needle, at + 1)
                if at < 0:
                    continue
            width = max(140, match_end - at)
            start = max(0, at - 42, match_end - width)
            excerpt = content[start:start + width]
            results.append((name, index, turn.get("role", ""), excerpt))
            if len(results) >= limit:
                return results
    return results


def load():
    return load_data(DATA)[0]


def save(data):
    save_data(DATA, data)


def generate(endpoint, api_key, model, description, messages, scenario="", memory="",
             *, appearance="", greeting="", protocol="", lorebook="", continue_scene=False):
    base = validate_endpoint(endpoint)
    payload = build_rp_messages(
        description, scenario, memory, messages,
        appearance=appearance, greeting=greeting, protocol=protocol, lorebook=lorebook,
        history_char_budget=24000 - (len(CONTINUE_SCENE) if continue_scene else 0))
    if continue_scene:
        # Providers that require a final user role get a request-only directive.
        # It is never inserted in the persisted scene or the draft.
        payload.append({"role": "user", "content": CONTINUE_SCENE})
    return chat_completion(base, api_key, model, payload)


class App:
    def __init__(self, root):
        self.root = root
        self.data, self.recovered_backup = load_data(DATA)
        self.scene_bookmarks = load_bookmarks(DATA)
        self.pending = 0
        self._active_reply_id = None
        self._reply_workers = set()
        self._load_drafts()
        self.active = load_last_character(DATA, self.data["characters"])
        root.title("Shadow RP — ИИ-ролевой чат")
        root.geometry("1050x700")
        root.configure(bg=BG)
        root.minsize(760, 520)
        # Shared dark-blue visual language for every actual Windows button,
        # including dynamically created character and history controls.
        root.option_add("*Button.background", "#20385E")
        root.option_add("*Button.foreground", FG)
        root.option_add("*Button.activeBackground", "#345C93")
        root.option_add("*Button.activeForeground", "#FFFFFF")
        root.option_add("*Button.relief", "flat")
        root.option_add("*Button.borderWidth", 0)
        root.option_add("*Button.font", ("Segoe UI", 10, "bold"))
        root.option_add("*Button.cursor", "hand2")
        sidebar = tk.Frame(root, bg=PANEL, width=235)
        sidebar.pack(side="left", fill="y")
        tk.Label(sidebar, text="SHADOW RP", bg=PANEL, fg=BLUE, font=("Segoe UI", 18, "bold")).pack(pady=18)
        tk.Label(sidebar, text="ПОИСК ПЕРСОНАЖА", bg=PANEL, fg="#9DB8D9",
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=12)
        self.character_query = tk.StringVar()
        self.character_search = tk.Entry(sidebar, textvariable=self.character_query,
                                         bg=BG, fg=FG, insertbackground=FG,
                                         relief="flat", font=("Segoe UI", 11))
        self.character_search.pack(fill="x", padx=10, pady=(4, 7), ipady=6)
        root.bind("<Control-f>", lambda _: self.character_search.focus_set())
        self.character_count = tk.Label(sidebar, bg=PANEL, fg="#92B3D7",
                                        font=("Segoe UI", 9))
        self.character_count.pack(anchor="w", padx=12, pady=(0, 4))
        self.characters = tk.Listbox(sidebar, bg=BG, fg=FG, selectbackground="#23539a", borderwidth=0, font=("Segoe UI", 12), highlightthickness=0)
        self.characters.pack(fill="both", expand=True, padx=10)
        self.characters.bind("<<ListboxSelect>>", self.select)
        self.character_query.trace_add("write", lambda *_: self.refresh())
        # Keep the actual chat list usable at 760x520. Previously 13 action
        # buttons consumed the sidebar height and pushed characters offscreen.
        actions_host = tk.Frame(sidebar, bg=PANEL)
        actions_host.pack(side="bottom", fill="x", padx=8, pady=(4, 8))
        tk.Label(actions_host, text="ИНСТРУМЕНТЫ ПЕРСОНАЖА", bg=PANEL,
                 fg="#A8D9FF", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        actions_canvas = tk.Canvas(actions_host, bg=PANEL, height=215,
                                   highlightthickness=0, borderwidth=0)
        actions_scroll = tk.Scrollbar(actions_host, orient="vertical",
                                     command=actions_canvas.yview)
        actions_canvas.configure(yscrollcommand=actions_scroll.set)
        actions_scroll.pack(side="right", fill="y")
        actions_canvas.pack(side="left", fill="both", expand=True)
        actions_inner = tk.Frame(actions_canvas, bg=PANEL)
        actions_window = actions_canvas.create_window(
            (0, 0), window=actions_inner, anchor="nw")
        actions_inner.bind("<Configure>", lambda _: actions_canvas.configure(
            scrollregion=actions_canvas.bbox("all")))
        actions_canvas.bind("<Configure>", lambda event: actions_canvas.itemconfigure(
            actions_window, width=event.width))
        tk.Button(actions_inner, text="+ Персонаж", command=self.add).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Новая история с персонажем",
                  command=self.start_fresh_story).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Описание персонажа", command=self.edit).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Внешность", command=lambda: self.edit_field("appearance", "Внешность", "Внешность, одежда, особенности:")).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Приветствие", command=lambda: self.edit_field("greeting", "Приветствие", "Первая реплика персонажа:")).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Правила RP", command=lambda: self.edit_field("protocol", "Правила RP", "Стиль речи и правила поведения персонажа:")).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Сценарий", command=lambda: self.edit_field("scenario", "Сценарий", "Мир, ситуация, сюжет:")).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="✦ Шаблоны сценариев", command=self.choose_scenario).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Закреплённая память", command=lambda: self.edit_field("memory", "Память", "Подтверждённые факты и события:")).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="▤ Лорбук мира", command=self.edit_lorebook).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="📌 Запомнить сцену", command=self.pin_scene).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Поиск и откат диалога", command=self.history_tools).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="⌕ Поиск по всем историям", command=self.global_history_search).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="▦ Главы истории", command=self.story_chapters).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Закладки сцен", command=self.show_bookmarks).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Экспорт персонажа", command=self.export_active_character).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Экспорт чатов", command=self.export_chats).pack(fill="x", padx=10, pady=5)
        tk.Button(actions_inner, text="Импорт чатов", command=self.import_chats).pack(fill="x", padx=10, pady=5)
        main = tk.Frame(root, bg=BG)
        main.pack(side="left", fill="both", expand=True, padx=14, pady=14)
        self.title = tk.Label(main, bg=BG, fg=FG, font=("Segoe UI", 17, "bold"))
        self.title.pack(anchor="w")
        self.subtitle = tk.Label(main, bg=BG, fg="#9DB8D9",
                                 font=("Segoe UI", 10), anchor="w", justify="left",
                                 wraplength=620)
        self.subtitle.pack(fill="x", pady=(2, 0))
        self.history = scrolledtext.ScrolledText(main, bg=PANEL, fg=FG, wrap="word", state="disabled", font=("Segoe UI", 11), borderwidth=0)
        self.history.pack(fill="both", expand=True, pady=10)
        tk.Button(main, text="↓ К последней реплике",
                  command=lambda: self.history.see("end")).pack(anchor="e", pady=(0, 6))
        self.history.tag_configure("player_name",
            foreground="#85CAFF", font=("Segoe UI", 11, "bold"))
        self.history.tag_configure("character_name",
            foreground="#C2B0FF", font=("Segoe UI", 11, "bold"))
        self.history.tag_configure("message", foreground=FG,
            spacing3=10)
        self.history.tag_configure("jump_target", background="#23416A")
        config = tk.Frame(main, bg=BG)
        config.pack(fill="x")
        self.endpoint = tk.Entry(config, width=35)
        self.endpoint.insert(0, os.environ.get("SHADOWRP_API_BASE", "http://localhost:1234/v1"))
        self.endpoint.pack(side="left", padx=3)
        self.model = tk.Entry(config, width=18)
        self.model.insert(0, os.environ.get("SHADOWRP_MODEL", "local-model"))
        self.model.pack(side="left", padx=3)
        self.key = tk.Entry(config, show="*", width=16)
        self.key.insert(0, os.environ.get("SHADOWRP_API_KEY", ""))
        self.key.pack(side="left", padx=3)
        tk.Label(main, text="API base URL  |  Model  |  API key (не сохраняется)", bg=BG, fg=BLUE).pack(anchor="w")
        bottom = tk.Frame(main, bg=BG)
        bottom.pack(fill="x", pady=8)
        # Paragraphs and dialogue belong in a multiline RP composer.
        self.entry = tk.Text(bottom, bg=PANEL, fg=FG, insertbackground=FG,
                             font=("Segoe UI", 11), wrap="word", height=4,
                             undo=True, relief="flat", padx=8, pady=6)
        self.entry.pack(side="left", fill="both", expand=True)
        if self.active is not None:
            self.entry.insert("1.0", self.drafts.get(self.active, ""))
        self.entry.edit_reset()
        self.entry.edit_modified(False)
        self.entry.bind("<<Modified>>", self._schedule_drafts)
        root.protocol("WM_DELETE_WINDOW", self._close)
        self.entry.bind("<Control-Return>", self._send_shortcut)
        self.entry.bind("<Control-KP_Enter>", self._send_shortcut)
        self.button = tk.Button(bottom, text="Отправить ИИ", command=self.send)
        self.button.pack(side="left", padx=6)
        self.retry_button = tk.Button(bottom, text="Повторить ответ", command=self.retry_last, state="disabled")
        self.retry_button.pack(side="left", padx=3)
        composer_actions = tk.Frame(main, bg=BG)
        composer_actions.pack(fill="x")
        self.continue_button = tk.Button(composer_actions, text="Продолжить диалог",
                                         command=self.continue_scene, state="disabled")
        self.continue_button.pack(side="right", padx=3)
        tk.Label(composer_actions, text="Ctrl+Enter — отправить  •  Черновик сохранится",
                 bg=BG, fg="#9DB8D9", font=("Segoe UI", 9)).pack(side="left")
        reply_status = tk.Frame(main, bg=BG)
        reply_status.pack(fill="x")
        self.status = tk.Label(reply_status, text="Подключи совместимый API или локальную модель", bg=BG, fg=BLUE)
        self.status.pack(side="left")
        self.stop_reply_button = tk.Button(reply_status, text="Прекратить ожидание",
                                           command=self.stop_waiting, state="disabled")
        self.stop_reply_button.pack(side="right", padx=3)
        if self.recovered_backup:
            self.status.config(text="Восстановлено из резервной копии: основной файл повреждён")
        self.refresh()

    def export_active_character(self):
        """Share only the selected character, without other private chats."""
        if not self.active:
            messagebox.showwarning("Экспорт", "Сначала выбери персонажа.", parent=self.root)
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Экспорт персонажа Shadow RP",
            defaultextension=".json", initialfile="shadow-rp-character.json",
            filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            # Validate before writing: failed exports must not truncate files.
            raw = export_character(self.data, self.active)
            Path(path).write_bytes(raw)
            self.status.config(text="Персонаж экспортирован для Android/Windows")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Ошибка экспорта", str(exc), parent=self.root)

    def export_chats(self):
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Экспорт Shadow RP",
            defaultextension=".json", initialfile="shadow-rp-backup.json",
            filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            Path(path).write_bytes(encode_backup(self.data))
            self.status.config(text="Архив чатов сохранён")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Ошибка экспорта", str(exc))

    def import_chats(self):
        if self.pending:
            messagebox.showwarning("Импорт", "Дождись ответа ИИ перед импортом.")
            return
        path = filedialog.askopenfilename(
            parent=self.root, title="Импорт Shadow RP",
            filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            with open(path, "rb") as source:
                raw = source.read(MAX_BYTES + 1)
            imported = decode_backup(raw)
            count = len(imported["characters"])
            collisions = len({name.casefold() for name in imported["characters"]} &
                             {name.casefold() for name in self.data["characters"]})
            # Yes = replace same-name chats, No = import as separate copies,
            # Cancel = keep everything unchanged. Both modes are validated
            # before writing any file and preserve a pre-import checkpoint.
            choice = messagebox.askyesnocancel(
                "Импорт Shadow RP",
                f"Персонажей в архиве: {count}. Совпадений: {collisions}.\n\n"
                "Да — заменить совпадающие карточки и истории.\n"
                "Нет — сохранить обе версии с суффиксом «(импорт N)».\n"
                "Отмена — ничего не изменять.\n\n"
                "Перед импортом будет создана резервная копия.",
                parent=self.root)
            if choice is None:
                return
            merged = (merge_backups(self.data, imported) if choice
                      else merge_backups_as_copies(self.data, imported))
            checkpoint = create_import_checkpoint(DATA, self.data)
            save(merged)
            self.data = merged
            if self.active not in merged["characters"]:
                self._activate_character(next(iter(merged["characters"]), None), remember=False)
            self.refresh()
            self.status.config(text=f"Чаты импортированы. Резервная копия: {checkpoint.name}")
        except (OSError, ValueError, UnicodeError) as exc:
            messagebox.showerror("Ошибка импорта", str(exc))

    def refresh(self):
        all_names = list(self.data["characters"])
        names = filter_character_names(all_names, self.character_query.get())
        self.character_count.config(text=f"Показано: {len(names)} из {len(all_names)}")
        self.characters.delete(0, "end")
        for name in names:
            self.characters.insert("end", name)
        if self.active in names:
            self.characters.selection_set(names.index(self.active))
        self.title.config(text=self.active or "Нет персонажей")
        active_card = self.data["characters"].get(self.active, {}) if self.active else {}
        scenario = str(active_card.get("scenario", "")).strip()
        self.subtitle.config(text=("СЦЕНАРИЙ  /  " + scenario[:180]) if scenario
                             else "ВЫБЕРИ ПЕРСОНАЖА  •  CTRL+F — ПОИСК")
        # Keep the same top text index on redraw while someone is reading.
        # Index rather than scroll fraction stays stable when a reply is appended.
        top = None
        if self.active is not None and getattr(self, "_rendered_character", None) == self.active:
            view = self.history.yview()
            if len(view) == 2 and view[1] < 0.999:
                top = self.history.index("@0,0")
        self.history.config(state="normal")
        self.history.delete("1.0", "end")
        self._turn_positions = []
        if self.active:
            card = self.data["characters"][self.active]
            if not card["messages"] and card.get("greeting", "").strip():
                self.history.insert("end", f"{self.active}: ", "character_name")
                self.history.insert("end", f"{card['greeting']}\n\n", "message")
            for msg in card["messages"]:
                # Let Tk count its own indices; Python offsets miss some Unicode text.
                self._turn_positions.append(self.history.index("end-1c"))
                speaker = "Ты" if msg["role"] == "user" else self.active
                name_tag = "player_name" if msg["role"] == "user" else "character_name"
                self.history.insert("end", f"{speaker}: ", name_tag)
                self.history.insert("end", f"{msg['content']}\n\n", "message")
        self.history.config(state="disabled")
        self._rendered_character = self.active
        if top is None:
            self.history.see("end")
        else:
            self.history.yview(top)
        # A failed request leaves the user turn intact, so retry it without
        # creating a duplicate message or losing character continuity.
        item = self.data["characters"].get(self.active) if self.active else None
        last = item["messages"][-1] if item and item["messages"] else None
        self.retry_button.config(state="normal" if self._can_start_reply() and
                                 last and last["role"] == "user" else "disabled")
        self.continue_button.config(state="normal" if self._can_start_reply() and
                                    self._has_scene_anchor(item) else "disabled")

    def _show_history_turn(self, name, index):
        """Bring one saved turn into view without editing the history."""
        card = self.data["characters"].get(name)
        if card is None or type(index) is not int or not 0 <= index < len(card["messages"]):
            return False
        self._activate_character(name)
        if self.character_query.get():
            self.character_query.set("")
        if getattr(self, "_rendered_character", None) != name or (
                len(getattr(self, "_turn_positions", ())) != len(card["messages"])):
            self.refresh()
        position = self._turn_positions[index]
        self.history.tag_remove("jump_target", "1.0", "end")
        self.history.tag_add("jump_target", position, f"{position} lineend")
        self.history.mark_set("insert", position)
        self.history.yview(position)
        self.history.see(position)
        self.history.focus_set()
        return True

    def _send_shortcut(self, _event):
        self.send()
        return "break"

    def _load_drafts(self):
        self.drafts = load_drafts(DATA, self.data["characters"])
        self._draft_snapshot = dict(self.drafts)
        self._draft_timer = None

    def _schedule_drafts(self, _event):
        if not self.entry.edit_modified():
            return
        self.entry.edit_modified(False)
        if self._draft_timer is not None:
            self.root.after_cancel(self._draft_timer)
        self._draft_timer = self.root.after(350, self._flush_drafts)

    def _flush_drafts(self):
        if self._draft_timer is not None:
            self.root.after_cancel(self._draft_timer)
            self._draft_timer = None
        if self.active is not None:
            text = self.entry.get("1.0", "end-1c")
            if text.strip():
                self.drafts[self.active] = text
            else:
                self.drafts.pop(self.active, None)
        return self._save_drafts()

    def _save_drafts(self):
        if "_draft_snapshot" not in self.__dict__ or self._draft_snapshot == self.drafts:
            return
        try:
            save_drafts(DATA, self.drafts)
        except (OSError, ValueError) as exc:
            self.status.config(text=f"Не удалось сохранить черновик: {exc}")
            return False
        self._draft_snapshot = dict(self.drafts)

    def _close(self):
        # Flush the final keystroke, including one still in the debounce window.
        if self._flush_drafts() is False and not messagebox.askyesno(
                "Черновик не сохранён", "Закрыть приложение без сохранения черновика?",
                parent=self.root):
            return
        self.root.destroy()

    def _activate_character(self, name, *, remember=True):
        """Keep unsent text and undo history out of other character chats."""
        if name is not None and name not in self.data["characters"]:
            return False
        changed = name != self.active
        if changed:
            if self.active is not None:
                self.drafts[self.active] = self.entry.get("1.0", "end-1c")
            self.active = name
            self.entry.delete("1.0", "end")
            self.entry.insert("1.0", self.drafts.get(name, ""))
            self.entry.edit_reset()
            self._save_drafts()
        if remember and name is not None:
            remember_last_character(DATA, name)
        return changed

    def select(self, _):
        selection = self.characters.curselection()
        if selection and self._activate_character(self.characters.get(selection[0])):
            self.refresh()

    def add(self):
        name = simpledialog.askstring("Новый персонаж", "Имя персонажа:", parent=self.root)
        if name and name.strip():
            name = name.strip()
            if name in self.data["characters"]:
                messagebox.showwarning("Имя занято", "Такой персонаж уже существует")
                return
            card = {"description": "", "scenario": "", "memory": "", "messages": []}
            candidate = {**self.data, "characters": {**self.data["characters"], name: card}}
            try:
                save(candidate)
            except (OSError, ValueError) as exc:
                messagebox.showerror("Ошибка сохранения", str(exc), parent=self.root)
                return
            self.data = candidate
            self._activate_character(name)
            self.refresh()

    def start_fresh_story(self):
        source = self.active
        if source is None or self.pending:
            self.status.config(text="Выбери персонажа и дождись ответа или останови ожидание.")
            return
        new_name = simpledialog.askstring(
            "Новая история с персонажем",
            "Название новой истории. Карточка и лорбук сохранятся, "
            "старые реплики, сценарий и память не перенесутся.",
            initialvalue=source[:83].rstrip() + " (новая история)",
            parent=self.root,
        )
        if new_name is None:
            return
        if self.pending or self.active != source:
            self.status.config(text="Активная история изменилась. Новая история не создана.")
            return
        try:
            candidate, name = fresh_story_from_card(self.data, source, new_name)
            save(candidate)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Не удалось создать историю", str(exc), parent=self.root)
            return
        self.data = candidate
        self._activate_character(name)
        self.character_query.set("")
        self.refresh()
        self.status.config(text=f"Открыта новая история «{name}». Исходный чат сохранён.")

    def edit(self):
        if not self.active:
            return
        self.edit_field("description", "Карточка персонажа",
                        "Характер, мир, правила RP:")

    def edit_field(self, field, title, prompt):
        if not self.active:
            return
        item = self.data["characters"][self.active]
        current = item.get(field, "")
        value = simpledialog.askstring(title, prompt,
                                       initialvalue=current, parent=self.root)
        if value is not None:
            item[field] = value[:4000]
            save(self.data)
            self.status.config(text="Сохранено локально. Память меняется только вручную.")

    def edit_lorebook(self):
        """Edit per-character conditional facts in a multiline dialog."""
        if not self.active:
            return
        name = self.active
        popup = tk.Toplevel(self.root)
        popup.title("Лорбук • " + name)
        popup.geometry("650x450")
        popup.configure(bg=BG)
        tk.Label(popup, text="Ключ => факт (одна запись на строку). До 40 записей.",
                 bg=BG, fg=FG).pack(anchor="w", padx=14, pady=10)
        editor = tk.Text(popup, wrap="word", bg=PANEL, fg=FG,
                         insertbackground=FG, font=("Segoe UI", 12))
        editor.pack(fill="both", expand=True, padx=14, pady=8)
        editor.insert("1.0", self.data["characters"][name].get("lorebook", ""))
        def apply():
            raw = editor.get("1.0", "end-1c")
            try:
                parse_lorebook(raw)
            except ValueError as exc:
                messagebox.showerror("Лорбук", str(exc), parent=popup)
                return
            if name not in self.data["characters"]:
                messagebox.showerror("Лорбук", "Персонаж больше не существует", parent=popup)
                return
            self.data["characters"][name]["lorebook"] = raw
            save(self.data)
            popup.destroy()
            self.refresh()
        tk.Button(popup, text="Сохранить лорбук", command=apply).pack(pady=10)

    def choose_scenario(self):
        """Offer scene starters without altering messages or pinned memory."""
        if not self.active or self.pending:
            messagebox.showwarning("Сценарии", "Выбери персонажа и дождись ответа ИИ.")
            return
        popup = tk.Toplevel(self.root)
        popup.title("Shadow RP • Сценарии")
        popup.configure(bg=BG)
        popup.geometry("640x480")
        popup.transient(self.root)
        tk.Label(popup, text="ВЫБЕРИ НАЧАЛО ИСТОРИИ", bg=BG, fg=BLUE,
                 font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=20, pady=(18, 6))
        tk.Label(popup, text="История и закреплённая память не изменяются.",
                 bg=BG, fg=FG).pack(anchor="w", padx=20, pady=(0, 14))
        for index, (title, description) in enumerate(SCENARIOS):
            row = tk.Frame(popup, bg=PANEL)
            row.pack(fill="x", padx=18, pady=5)
            tk.Button(row, text=title, width=20,
                      command=lambda i=index: self.apply_scenario(i, popup)).pack(
                          side="left", padx=10, pady=10)
            tk.Label(row, text=description[:115] + "…", bg=PANEL, fg=FG,
                     wraplength=340, justify="left").pack(side="left", padx=6)

    def apply_scenario(self, index, popup):
        if not self.active or self.pending:
            return
        title, description = scenario_by_index(index)
        if not messagebox.askyesno("Заменить сценарий?",
                f"{title}\\n\\n{description}\\n\\nИзменится только сценарий выбранного персонажа.",
                parent=popup):
            return
        self.data["characters"][self.active]["scenario"] = description
        save(self.data)
        popup.destroy()
        self.refresh()
        self.status.config(text=f"Сценарий «{title}» сохранён; память и история на месте")

    def pin_scene(self):
        """Only the player's explicit approval can change long-term memory."""
        card = self.data["characters"].get(self.active)
        messages = card["messages"] if card else []
        self._pin_memory_from_history(self.active, messages, len(messages) - 1, self.root)

    def _pin_memory_from_history(self, name, messages, index, dialog):
        card = self.data["characters"].get(name)
        if self.pending or self.active != name or not card:
            messagebox.showwarning("Память", "Открой нужную историю и дождись ответа ИИ.",
                                   parent=dialog)
            return
        if card["messages"] is not messages:
            messagebox.showwarning("Память", "История изменилась. Найди реплику заново.",
                                   parent=dialog)
            return
        prior = card.get("memory", "")
        try:
            pair = exchange_at(messages, index)
            preview = pin_last_exchange("", pair)
            proposed = pin_last_exchange(prior, pair)
        except ValueError as exc:
            messagebox.showwarning("Память", str(exc), parent=dialog)
            return
        if proposed == prior:
            self.status.config(text="Эта сцена уже закреплена")
            return
        if not messagebox.askyesno(
            "Закрепить выбранную сцену?",
            f"Добавить этот отрывок в память истории «{name}»? "
            "Текст будет передаваться настроенной модели в следующих запросах "
            "и включаться в ручной экспорт.\n\n" + preview,
            parent=dialog,
        ):
            return
        current = self.data["characters"].get(name)
        if (self.pending or self.active != name or current is not card
                or current["messages"] is not messages or current.get("memory", "") != prior):
            messagebox.showwarning("Память", "История изменилась. Подтверди заново.",
                                   parent=dialog)
            return
        candidate = {**self.data, "characters": {
            **self.data["characters"], name: {**current, "memory": proposed},
        }}
        try:
            save(candidate)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Ошибка сохранения", str(exc), parent=dialog)
            return
        self.data = candidate
        self.status.config(text="Выбранная сцена закреплена в памяти этой истории")

    def story_chapters(self):
        """Browse a long RP story in chapters without rewriting any dialogue."""
        if not self.active:
            messagebox.showwarning("Главы", "Сначала выбери персонажа.", parent=self.root)
            return
        name = self.active
        messages = self.data["characters"][name].get("messages", [])
        if not messages:
            messagebox.showinfo("Главы", "История пока пуста.", parent=self.root)
            return
        # Each chapter contains up to twelve turns. The boundaries are
        # deterministic, so old histories work without a storage migration.
        chapter_size = 12
        chapters = [messages[i:i + chapter_size]
                    for i in range(0, len(messages), chapter_size)]
        dialog = tk.Toplevel(self.root)
        dialog.title("Главы истории • " + name)
        dialog.geometry("780x530")
        dialog.minsize(570, 370)
        dialog.configure(bg=BG)
        tk.Label(dialog, text="ХРОНИКА ИСТОРИИ", bg=BG, fg=BLUE,
                 font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=16, pady=(14, 3))
        tk.Label(dialog, text=f"{len(messages)} реплик • {len(chapters)} глав • только просмотр",
                 bg=BG, fg=FG).pack(anchor="w", padx=16, pady=(0, 10))
        body = tk.Frame(dialog, bg=BG)
        body.pack(fill="both", expand=True, padx=14)
        listing = tk.Listbox(body, width=29, bg=PANEL, fg=FG,
                             selectbackground="#23539a", font=("Segoe UI", 11))
        listing.pack(side="left", fill="y", padx=(0, 10))
        preview = scrolledtext.ScrolledText(body, bg=PANEL, fg=FG, wrap="word",
                                            state="disabled", font=("Segoe UI", 11))
        preview.pack(side="left", fill="both", expand=True)
        for index, chapter in enumerate(chapters):
            first = index * chapter_size + 1
            last = first + len(chapter) - 1
            listing.insert("end", f"Глава {index + 1}  •  #{first}–{last}")

        def show_chapter(_=None):
            selected = listing.curselection()
            if not selected:
                return
            chapter_index = selected[0]
            preview.config(state="normal")
            preview.delete("1.0", "end")
            for turn in chapters[chapter_index]:
                speaker = "Ты" if turn.get("role") == "user" else name
                preview.insert("end", f"{speaker}: {turn.get('content', '')}\n\n")
            preview.config(state="disabled")

        def jump():
            selected = listing.curselection()
            if not selected:
                return
            if self._show_history_turn(name, selected[0] * chapter_size):
                dialog.destroy()

        def export_story():
            """Export the selected character's complete chaptered RP transcript."""
            destination = filedialog.asksaveasfilename(
                parent=dialog, title="Экспорт хроники Shadow RP",
                defaultextension=".md", initialfile="shadow-rp-story.md",
                filetypes=[("Markdown", "*.md"), ("Text", "*.txt")])
            if not destination:
                return
            lines = ["# " + name.replace("\n", " "), "",
                     "Хроника ролевой истории", ""]
            for chapter_index, chapter in enumerate(chapters, 1):
                lines.extend([f"## Глава {chapter_index}", ""])
                for turn in chapter:
                    speaker = "Ты" if turn.get("role") == "user" else name
                    content = str(turn.get("content", "")).strip()
                    lines.extend([f"**{speaker}**", "", content, ""])
            try:
                output = Path(destination)
                temporary = output.with_name(output.name + ".tmp")
                temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
                temporary.replace(output)
            except OSError as exc:
                messagebox.showerror("Экспорт хроники", str(exc), parent=dialog)
                return
            self.status.config(text=f"Хроника сохранена: {len(chapters)} глав")
            messagebox.showinfo("Экспорт хроники",
                                f"Сохранено глав: {len(chapters)}", parent=dialog)

        tk.Button(dialog, text="Экспортировать всю историю по главам (.md)",
                  command=export_story).pack(fill="x", padx=14, pady=(6, 0))
        listing.bind("<<ListboxSelect>>", show_chapter)
        listing.bind("<Double-Button-1>", lambda _: jump())
        tk.Button(dialog, text="Перейти к главе в чате", command=jump).pack(
            fill="x", padx=14, pady=12)
        listing.selection_set(0)
        show_chapter()

    def _add_scene_bookmark(self, name, index, parent):
        characters = self.data["characters"]
        try:
            # Confirm the same anchor after the naming dialog: the latest
            # request may have added a reply while the prompt was open.
            anchor = create_bookmark(characters, name, index, "Закладка")
        except ValueError as exc:
            messagebox.showwarning("Закладки сцен", str(exc), parent=parent)
            return
        raw = characters[name]["messages"][index]["content"]
        example = " ".join(raw.split())[:100]
        label = simpledialog.askstring("Новая закладка",
            f"{name} • #{index + 1}\n{example}\n\nНазови эту сцену:",
            parent=parent)
        if label is None:
            return
        try:
            current = self.data["characters"]
            if resolve_bookmark(current, anchor) is None:
                raise ValueError("История изменилась. Выбери реплику заново.")
            mark = create_bookmark(current, name, index, label)
            updated = set_bookmark(self.scene_bookmarks, mark)
            save_bookmarks(DATA, updated)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Закладки сцен", str(exc), parent=parent)
            return
        self.scene_bookmarks = updated
        self.status.config(text=f"Закладка «{mark.label}» сохранена на этом устройстве")

    def show_bookmarks(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("Shadow RP • Закладки сцен")
        dialog.geometry("710x450")
        dialog.minsize(520, 365)
        dialog.configure(bg=BG)
        dialog.transient(self.root)
        tk.Label(dialog, text="ЗАКЛАДКИ СЦЕН", bg=BG, fg=BLUE,
                 font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=16, pady=(14, 5))
        tk.Label(dialog, text="Выбери одну закладку для одной реплики или две с Ctrl, чтобы сохранить отрывок между ними.",
                 bg=BG, fg=FG, wraplength=480, justify="left").pack(anchor="w", padx=16)
        listing = tk.Listbox(dialog, bg=PANEL, fg=FG, selectbackground="#23539a",
                             selectmode=tk.EXTENDED, exportselection=False)
        listing.pack(fill="both", expand=True, padx=16, pady=10)
        caption = tk.Label(dialog, bg=BG, fg=FG)
        caption.pack(anchor="w", padx=16)
        displayed: list[Bookmark] = []

        def populate():
            displayed[:] = self.scene_bookmarks
            listing.delete(0, "end")
            for mark in displayed:
                listing.insert("end", f"{mark.label}   •   {mark.character} #{mark.index + 1}")
            caption.config(text=f"Закладок: {len(displayed)}" if displayed else "Закладок пока нет.")

        def chosen():
            selection = listing.curselection()
            return displayed[selection[0]] if len(selection) == 1 else None

        def jump(_=None):
            mark = chosen()
            if mark is None:
                return "break"
            index = resolve_bookmark(self.data["characters"], mark)
            if index is not None and self._show_history_turn(mark.character, index):
                dialog.destroy()
            else:
                caption.config(text="Этой версии сцены больше нет. История не изменена.")
            return "break"

        def remove():
            mark = chosen()
            if mark is None or mark not in self.scene_bookmarks:
                return
            updated = [item for item in self.scene_bookmarks if item != mark]
            try:
                save_bookmarks(DATA, updated)
            except (OSError, ValueError) as exc:
                messagebox.showerror("Закладки сцен", str(exc), parent=dialog)
                return
            self.scene_bookmarks = updated
            populate()

        def branch_here():
            mark = chosen()
            if mark is None:
                caption.config(text="Для новой ветки выбери одну закладку.")
                return
            if self.pending:
                caption.config(text="Дождись ответа или останови ожидание перед созданием ветки.")
                return
            if (mark not in self.scene_bookmarks or
                    resolve_bookmark(self.data["characters"], mark) is None):
                caption.config(text="Этой версии сцены больше нет. История не изменена.")
                return
            if not messagebox.askyesno(
                "Новая ветка из закладки",
                f"Создать отдельную историю до реплики #{mark.index + 1} включительно?\n"
                "Исходная история не изменится. Закреплённая память новой ветки будет пустой.",
                parent=dialog,
            ):
                return
            # A nested dialog can let the current story change. Recheck the
            # bookmark and build from the latest live data before saving.
            index = resolve_bookmark(self.data["characters"], mark)
            if self.pending or mark not in self.scene_bookmarks or index is None:
                caption.config(text="История изменилась. Выбери актуальную закладку.")
                return
            try:
                candidate, name = branch_from_saved_turn(self.data, mark.character, index)
                save(candidate)
            except (OSError, ValueError) as exc:
                messagebox.showerror("Не удалось создать ветку", str(exc), parent=dialog)
                return
            self.data = candidate
            self._activate_character(name)
            self.character_query.set("")
            self.refresh()
            self.status.config(text=f"Открыта новая ветка «{name}». Исходная история сохранена.")
            dialog.destroy()

        def export_excerpt():
            selected = [displayed[index] for index in listing.curselection()]
            try:
                first, last, content = scene_text(self.data["characters"], selected)
            except ValueError as exc:
                caption.config(text=str(exc))
                return
            destination = filedialog.asksaveasfilename(
                parent=dialog, title=f"Сохранить только реплики #{first}–#{last}",
                defaultextension=".txt", initialfile=f"shadow-rp-{first}-{last}.txt",
                filetypes=[("Текст UTF-8", "*.txt")])
            if not destination:
                return
            try:
                write_scene(Path(destination), DATA.parent, content)
            except FileExistsError:
                caption.config(text="Файл уже существует. Выбери новое имя.")
                return
            except (OSError, ValueError, RuntimeError) as exc:
                caption.config(text=str(exc))
                return
            caption.config(text=f"Сохранены только реплики #{first}–#{last}.")

        tk.Button(dialog, text="Начать новую ветку отсюда",
                  command=branch_here).pack(fill="x", padx=16, pady=(6, 0))
        toolbar = tk.Frame(dialog, bg=BG)
        toolbar.pack(fill="x", padx=16, pady=(6, 12))
        tk.Button(toolbar, text="Перейти к закладке", command=jump).pack(side="left", padx=(0, 8))
        tk.Button(toolbar, text="Убрать закладку", command=remove).pack(side="left", padx=(0, 8))
        tk.Button(toolbar, text="Сохранить отрывок (.txt)",
                  command=export_excerpt).pack(side="left")
        listing.bind("<Return>", jump)
        listing.bind("<Double-Button-1>", jump)
        populate()
        listing.focus_set()

    def global_history_search(self):
        """Find a scene across characters and jump to the exact saved turn."""
        dialog = tk.Toplevel(self.root)
        dialog.title("Shadow RP • Все истории")
        dialog.geometry("790x530")
        dialog.configure(bg=BG)
        tk.Label(dialog, text="ПОИСК ПО ВСЕМ ИСТОРИЯМ", bg=BG, fg=BLUE,
                 font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=16, pady=(16, 4))
        tk.Label(dialog, text="До 150 результатов • role:игрок или role:персонаж перед запросом",
                 bg=BG, fg=FG).pack(anchor="w", padx=16)
        query = tk.StringVar()
        entry = tk.Entry(dialog, textvariable=query, bg=PANEL, fg=FG,
                         insertbackground=FG, font=("Segoe UI", 12))
        entry.pack(fill="x", padx=16, pady=10, ipady=5)
        count = tk.Label(dialog, bg=BG, fg=BLUE)
        count.pack(anchor="w", padx=16)
        listing = tk.Listbox(dialog, bg=PANEL, fg=FG, selectbackground="#23539a",
                             font=("Segoe UI", 11), highlightthickness=0)
        listing.pack(fill="both", expand=True, padx=16, pady=8)
        matches = []
        snapshots = []

        def populate(*_):
            nonlocal matches, snapshots
            snapshots = []
            value = query.get()
            listing.delete(0, "end")
            try:
                _global_search_query(value)
            except ValueError as exc:
                matches = []
                count.config(text=str(exc))
                return
            matches = search_all_stories(self.data["characters"], value)
            for name, index, role, excerpt in matches:
                turn = self.data['characters'][name]['messages'][index]
                snapshots.append((turn, turn.get('role'), turn.get('content')))
                speaker = "Ты" if role == "user" else name
                listing.insert("end", f"{name} • #{index + 1} • {speaker}: {excerpt}")
            count.config(text=f"Найдено: {len(matches)}" +
                         (" (первые 150)" if len(matches) == 150 else ""))

        def current_selection():
            selection = listing.curselection()
            if not selection:
                return None
            row = selection[0]
            if 0 <= row < len(matches):
                name, index, _, _ = matches[row]
                saved, role, content = snapshots[row]
                card = self.data["characters"].get(name, {})
                messages = card.get("messages", [])
                turn = messages[index] if index < len(messages) else None
                if turn is saved and (turn.get("role"), turn.get("content")) == (role, content):
                    return name, index
            populate()
            count.config(text="История изменилась. Выбери реплику заново.")
            return None

        def jump(_=None):
            selected = current_selection()
            if selected:
                if self._show_history_turn(*selected):
                    dialog.destroy()
                else:
                    populate()
            return "break"

        def bookmark():
            selected = current_selection()
            if selected:
                self._add_scene_bookmark(*selected, dialog)

        query.trace_add("write", populate)
        listing.bind("<Double-Button-1>", jump)
        listing.bind("<Return>", jump)
        tk.Button(dialog, text="Перейти к реплике", command=jump).pack(
            fill="x", padx=16, pady=(0, 6))
        tk.Button(dialog, text="Поставить закладку", command=bookmark).pack(
            fill="x", padx=16, pady=(0, 14))
        entry.focus_set()

    def history_tools(self):
        """Search all turns; rewind only after explicit confirmation and backup."""
        if not self.active:
            messagebox.showwarning("История", "Выбери персонажа.")
            return
        name = self.active
        dialog = tk.Toplevel(self.root)
        dialog.title(f"История — {name}")
        dialog.geometry("700x520")
        dialog.configure(bg=BG)
        dialog.transient(self.root)
        tk.Label(dialog, text="Поиск по всей переписке (до 50 совпадений)",
                 bg=BG, fg=FG).pack(anchor="w", padx=12, pady=8)
        query = tk.StringVar()
        field = tk.Entry(dialog, textvariable=query, bg=PANEL, fg=FG,
                         insertbackground=FG)
        field.pack(fill="x", padx=12)
        listing = tk.Listbox(dialog, bg=PANEL, fg=FG, selectbackground="#23539a",
                             font=("Segoe UI", 10))
        listing.pack(fill="both", expand=True, padx=12, pady=8)
        matches = []
        shown_messages = []
        selection_snapshots = []

        def populate(*_):
            nonlocal matches, shown_messages, selection_snapshots
            card = self.data["characters"].get(name)
            shown_messages = card["messages"] if card else []
            matches = search_dialogue(shown_messages, query.get()[:200])
            selection_snapshots = [(shown_messages[index], role, shown_messages[index].get('content'))
                              for index, role, _ in matches]
            listing.delete(0, "end")
            for index, role, preview in matches:
                speaker = "Ты" if role == "user" else name
                listing.insert("end", f"#{index + 1} {speaker}: {preview}")

        def jump(_=None):
            selected = listing.curselection()
            if not selected:
                return "break"
            index, _, _ = matches[selected[0]]
            if self._show_history_turn(name, index):
                dialog.destroy()
            else:
                populate()
            return "break"

        def selected_snapshot(selected):
            row = selected[0]
            current_card = self.data["characters"].get(name, {})
            current_messages = current_card.get("messages", [])
            if row >= len(matches):
                populate()
                return None
            index, role, _ = matches[row]
            original, old_role, old_content = selection_snapshots[row]
            current = current_messages[index] if index < len(current_messages) else None
            if (current is not original or
                    (current.get("role"), current.get("content")) != (old_role, old_content)):
                populate()
                messagebox.showwarning("История", "Реплика изменилась. Выбери её заново.", parent=dialog)
                return None
            return index, role, current_messages

        def signature(messages):
            return tuple((id(turn), turn.get("role"), turn.get("content")) for turn in messages)

        def rewind():
            selected = listing.curselection()
            if not selected or self.pending:
                messagebox.showwarning("История", "Выбери реплику и дождись ответа ИИ.",
                                       parent=dialog)
                return
            snapshot = selected_snapshot(selected)
            if snapshot is None:
                return
            index, role, current_messages = snapshot
            if role != "user":
                messagebox.showwarning("История", "Для отката выбери реплику игрока.",
                                       parent=dialog)
                return
            confirmed_history = signature(current_messages)
            try:
                candidate = rewind_to_user_turn(self.data, name, index)
            except ValueError as exc:
                messagebox.showwarning("История", str(exc), parent=dialog)
                return
            removed = (len(self.data["characters"][name]["messages"]) -
                       len(candidate["characters"][name]["messages"]))
            if not messagebox.askyesno(
                "Откат диалога",
                f"Удалить {removed} последующих реплик персонажа «{name}»?\\n"
                "Перед откатом будет создан отдельный архив "
                "chats-rewind-checkpoint.json. Его можно импортировать обратно.",
                parent=dialog,
            ):
                return
            latest = self.data["characters"].get(name, {}).get("messages", [])
            if self.pending or signature(latest) != confirmed_history:
                populate()
                messagebox.showwarning("История", "История изменилась. Откат не выполнен.", parent=dialog)
                return
            try:
                # A different story may have changed while the dialog was open.
                # Build from current data, not the pre-confirmation candidate.
                candidate = rewind_to_user_turn(self.data, name, index)
                # Do not overwrite the live conversation until the complete
                # pre-rewind archive has been safely written to disk.
                save_data(DATA.with_name("chats-rewind-checkpoint.json"), self.data)
                save(candidate)
            except (OSError, ValueError) as exc:
                messagebox.showerror("Ошибка сохранения", str(exc), parent=dialog)
                return
            self.data = candidate
            self._activate_character(name)
            self.refresh()
            self.status.config(text=f"Откат: удалено {removed} реплик; архив сохранён")
            dialog.destroy()

        def branch():
            selected = listing.curselection()
            if not selected or self.pending:
                messagebox.showwarning("Новая ветка", "Выбери реплику игрока.", parent=dialog)
                return
            snapshot = selected_snapshot(selected)
            if snapshot is None:
                return
            index, role, current_messages = snapshot
            if role != "user":
                messagebox.showwarning("Новая ветка", "Выбери реплику игрока.", parent=dialog)
                return
            confirmed_prefix = signature(current_messages[:index + 1])
            try:
                _, new_name = branch_from_user_turn(self.data, name, index)
            except ValueError as exc:
                messagebox.showwarning("Новая ветка", str(exc), parent=dialog)
                return
            if not messagebox.askyesno(
                "Новая сюжетная ветка",
                f"Создать «{new_name}» из выбранной реплики?\n"
                "Исходный чат останется нетронутым.\n"
                "Закреплённая память новой ветки будет пустой, чтобы события "
                "из будущего исходной истории не попали в другую линию.",
                parent=dialog,
            ):
                return
            latest = self.data["characters"].get(name, {}).get("messages", [])
            if self.pending or signature(latest[:index + 1]) != confirmed_prefix:
                populate()
                messagebox.showwarning("Новая ветка", "История изменилась. Ветка не создана.", parent=dialog)
                return
            try:
                candidate, available_name = branch_from_user_turn(self.data, name, index)
                if available_name != new_name:
                    messagebox.showwarning("Новая ветка", "Имя ветки изменилось. Подтверди создание заново.",
                                           parent=dialog)
                    return
                save(candidate)
            except (OSError, ValueError) as exc:
                messagebox.showerror("Ошибка сохранения", str(exc), parent=dialog)
                return
            self.data = candidate
            self._activate_character(new_name)
            self.character_query.set("")
            self.refresh()
            self.status.config(text=f"Новая ветка «{new_name}» создана; исходный чат сохранён")
            dialog.destroy()

        listing.bind("<Double-Button-1>", jump)
        listing.bind("<Return>", jump)
        tk.Button(dialog, text="Перейти к реплике", command=jump).pack(
            fill="x", padx=12, pady=(0, 6))
        def bookmark():
            selected = listing.curselection()
            if selected:
                self._add_scene_bookmark(name, matches[selected[0]][0], dialog)

        tk.Button(dialog, text="Поставить закладку", command=bookmark).pack(
            fill="x", padx=12, pady=(0, 6))
        def pin_selected():
            selected = listing.curselection()
            if selected:
                self._pin_memory_from_history(name, shown_messages, matches[selected[0]][0], dialog)

        tk.Button(dialog, text="Закрепить выбранную сцену в памяти",
                  command=pin_selected).pack(fill="x", padx=12, pady=(0, 6))
        tk.Button(dialog, text="✦ Создать новую ветку без удаления истории",
                  command=branch).pack(fill="x", padx=12, pady=(0, 6))
        query.trace_add("write", populate)
        tk.Button(dialog, text="Откатить к выбранной реплике игрока",
                  command=rewind).pack(fill="x", padx=12, pady=(0, 12))
        populate()
        field.focus_set()

    def _save_turn(self, name, role, content):
        # Save a candidate first so a rejected write cannot poison live history.
        characters = self.data["characters"]
        card = characters[name]
        messages = [*card["messages"], {"role": role, "content": content}]
        candidate = {**self.data, "characters": {
            **characters, name: {**card, "messages": messages},
        }}
        save(candidate)
        card["messages"] = messages

    def _can_start_reply(self):
        # An abandoned request can still be running at the provider. Allow a
        # retry, but never pile up more than two workers.
        return not self.pending and len(getattr(self, "_reply_workers", ())) < 2

    def _update_wait_buttons(self):
        self.button.config(state="normal" if self._can_start_reply() else "disabled")
        self.stop_reply_button.config(state="normal" if self.pending else "disabled")

    def stop_waiting(self):
        if not self.pending:
            return
        self._active_reply_id = None
        self.pending = 0
        self._update_wait_buttons()
        self.status.config(text=("Ожидание остановлено. История сохранена." if self._can_start_reply()
                                 else "Ожидание остановлено. Старые запросы ещё завершаются."))
        self.refresh()

    def send(self):
        if not self._can_start_reply():
            return
        content = self.entry.get("1.0", "end-1c").strip()
        if not content or not self.active:
            return
        name = self.active
        item = self.data["characters"][name]
        try:
            self._save_turn(name, "user", content)
        except (OSError, ValueError) as exc:
            self.status.config(text="Сообщение не сохранено; текст остался в поле ввода")
            messagebox.showerror("Ошибка сохранения", str(exc))
            return
        self.entry.delete("1.0", "end")
        self.drafts.pop(name, None)
        self._save_drafts()
        self._request_reply(name, item)

    def retry_last(self):
        if not self._can_start_reply() or not self.active:
            return
        name = self.active
        item = self.data["characters"][name]
        if not item["messages"] or item["messages"][-1]["role"] != "user":
            return
        self._request_reply(name, item)

    @staticmethod
    def _has_scene_anchor(item):
        if item is None:
            return False
        return has_continuation_anchor(item["messages"], item.get("greeting", ""))

    def continue_scene(self):
        if not self._can_start_reply() or not self.active:
            return
        name = self.active
        item = self.data["characters"].get(name)
        if self._has_scene_anchor(item):
            self._request_reply(name, item, continue_scene=True)

    def _request_reply(self, name, item, *, continue_scene=False):
        if not self._can_start_reply():
            return
        reply_id = object()
        self._reply_workers.add(reply_id)
        self._active_reply_id = reply_id
        self.pending = 1
        self._update_wait_buttons()
        self.status.config(text="ИИ продолжает сцену…" if continue_scene else "ИИ отвечает…")
        self.refresh()
        endpoint, model, key = self.endpoint.get().strip(), self.model.get().strip(), self.key.get()
        snapshot = [dict(message) for message in item["messages"]]
        expected_context = card_context(item)
        description = item.get("description", "")
        scenario = item.get("scenario", "")
        memory = item.get("memory", "")
        appearance = item.get("appearance", "")
        greeting = item.get("greeting", "")
        protocol = item.get("protocol", "")
        lorebook = item.get("lorebook", "")

        def work():
            try:
                answer = generate(endpoint, key, model, description, snapshot,
                                  scenario, memory, appearance=appearance,
                                  greeting=greeting, protocol=protocol,
                                  lorebook=lorebook,
                                  **({"continue_scene": True} if continue_scene else {}))
                error = None
            except Exception as exc:
                answer, error = None, str(exc)

            def finish():
                self._reply_workers.discard(reply_id)
                if self._active_reply_id is not reply_id:
                    # Do not overwrite a newer reply, touch its buttons, show
                    # an error pop-up, or append this late answer to history.
                    if self._active_reply_id is None:
                        self._update_wait_buttons()
                        self.refresh()
                    return
                current = self.data["characters"].get(name)
                applicable = (current is item and
                              can_apply_reply(snapshot, current.get("messages"),
                                              expected_context, card_context(current),
                                              continue_scene=continue_scene))
                save_error = None
                if answer and applicable:
                    try:
                        self._save_turn(name, "assistant", answer)
                    except (OSError, ValueError) as exc:
                        save_error = exc
                self._active_reply_id = None
                self.pending = 0
                self._update_wait_buttons()
                # The originating story still receives a valid answer, but
                # its completion must not interrupt another visible story.
                if getattr(self, "active", name) != name:
                    self.status.config(text="Готово")
                    self.refresh()
                    return
                self.status.config(text=(
                    "Ответ не сохранён; можно повторить запрос" if save_error else
                    "Запрос устарел — история или карточка изменилась" if not applicable else
                    "Готово" if answer else
                    "Ошибка подключения — сцену можно продолжить повторно" if continue_scene else
                    "Ошибка подключения — сообщение сохранено, можно повторить"))
                self.refresh()
                if save_error:
                    messagebox.showerror("Ошибка сохранения", str(save_error))
                elif error and applicable:
                    messagebox.showerror("ИИ недоступен", error)
            self.root.after(0, finish)
        try:
            threading.Thread(target=work, daemon=True).start()
        except RuntimeError:
            self._reply_workers.discard(reply_id)
            self._active_reply_id = None
            self.pending = 0
            self._update_wait_buttons()
            self.status.config(text=("Не удалось начать продолжение; можно повторить." if continue_scene
                                     else "Не удалось начать запрос. Реплика сохранена; можно повторить."))
            self.refresh()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()

"""Windows-only preview harness; synthetic data and no provider requests."""
import copy
import os
import sys
import tkinter as tk
import traceback
from pathlib import Path
from unittest.mock import patch

import rp_chat
from rp_storage import save_data, save_drafts, remember_last_character

rp_chat.DATA = Path(os.environ.get("APPDATA", Path.home())) / "ShadowRP-Pin-History-Test" / "chats.json"
BUTTON = "Закрепить выбранную сцену в памяти"
FACT = "Старый ключ спрятан у северного маяка"
REPLY = "Я написала это на карте"
DRAFT = "Не отправлять\nЧерновик"
SAFE = "Имя другого героя"
HISTORY = ([{"role": "user", "content": FACT}, {"role": "assistant", "content": REPLY}]
           + [{"role": "user" if i % 2 == 0 else "assistant", "content": f"Недавний ход {i}"}
              for i in range(40)])
DATA = {"characters": {
    "Маяк": {"description": "", "scenario": "", "memory": "Мы открыли порт", "messages": HISTORY},
    "Другой мир": {"description": "", "scenario": "", "memory": SAFE, "messages": []},
}}


def widgets(widget):
    yield widget
    for child in widget.winfo_children():
        yield from widgets(child)


def qa(mode):
    path = rp_chat.DATA
    if "shadowrp-pin-" not in str(path).lower() or not os.environ.get("SHADOW_PIN_CI"):
        raise RuntimeError("Only the isolated preview CI fixture may run this check")
    if mode != "restore":
        assert not path.exists(), path
        save_data(path, DATA)
        remember_last_character(path, "Маяк")
        save_drafts(path, {"Маяк": DRAFT, "Другой мир": "Свой черновик"})
    root = tk.Tk()
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda *exc: errors.append(exc)
    try:
        app = rp_chat.App(root)
        assert app.active == "Маяк"
        assert app.entry.get("1.0", "end-1c") == DRAFT
        if mode == "restore":
            card = app.data["characters"]["Маяк"]
            assert FACT in card["memory"] and REPLY in card["memory"]
            assert app.data["characters"]["Другой мир"]["memory"] == SAFE
            assert app.drafts["Другой мир"] == "Свой черновик"
            assert card["messages"] == HISTORY
            with patch.object(rp_chat, "chat_completion", return_value="Тест") as provider:
                assert rp_chat.generate("http://localhost:55123/v1", "", "test-model", "", HISTORY,
                                        memory=card["memory"]) == "Тест"
                prompt = provider.call_args.args[3]
            assert FACT in prompt[0]["content"]
            assert all(FACT not in item["content"] for item in prompt[1:])
            assert all(DRAFT not in item["content"] and SAFE not in item["content"] for item in prompt)
            print("OLD_SCENE_RESTORED_AND_AVAILABLE_TO_CONFIGURED_MODEL")
            return
        app.history_tools()
        dialog = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        field = next(w for w in widgets(dialog) if isinstance(w, tk.Entry))
        listing = next(w for w in widgets(dialog) if isinstance(w, tk.Listbox))
        field.insert(0, "северного маяка")
        assert listing.size() == 1
        buttons = [w for w in widgets(dialog) if isinstance(w, tk.Button) and w.cget("text") == BUTTON]
        if mode == "baseline":
            assert not buttons, "Baseline already lets the player pin old exchanges"
            print("BASELINE_SEARCH_FOUND_SCENE_BUT_COULD_NOT_PIN")
            return
        assert len(buttons) == 1
        before = path.read_bytes()
        listing.selection_set(0)
        with patch.object(rp_chat.messagebox, "askyesno", return_value=False) as confirm:
            buttons[0].invoke()
        assert confirm.call_count == 1 and path.read_bytes() == before and not errors, errors
        with (patch.object(rp_chat.messagebox, "askyesno", return_value=True),
              patch.object(rp_chat, "save", side_effect=OSError("QA isolated write failure")),
              patch.object(rp_chat.messagebox, "showerror") as write_error):
            buttons[0].invoke()
        assert write_error.call_count == 1 and path.read_bytes() == before
        assert app.data["characters"]["Маяк"]["memory"] == DATA["characters"]["Маяк"]["memory"]
        with patch.object(rp_chat.messagebox, "askyesno", return_value=True) as confirm:
            buttons[0].invoke()
            buttons[0].invoke()
        assert confirm.call_count == 1 and not errors, errors
        assert FACT in confirm.call_args.args[1] and REPLY in confirm.call_args.args[1]
        actual = copy.deepcopy(app.data["characters"])
        memory = actual["Маяк"]["memory"]
        actual["Маяк"]["memory"] = DATA["characters"]["Маяк"]["memory"]
        assert actual == DATA["characters"]
        assert memory.count(FACT) == 1 and REPLY in memory
        assert app.entry.get("1.0", "end-1c") == DRAFT
        print("SELECTED_OLD_SCENE_PINNED_ONCE_HISTORY_AND_DRAFTS_UNCHANGED")
    finally:
        root.destroy()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--qa-pin":
        mode = sys.argv[2]
        if not os.environ.get("SHADOW_PIN_CI"):
            raise SystemExit(2)
        trace = rp_chat.DATA.parent / f"qa-{mode}.log"
        trace.parent.mkdir(parents=True, exist_ok=True)
        try:
            qa(mode)
            trace.write_text("QA_OK:" + mode, encoding="utf-8")
        except Exception:
            trace.write_text(traceback.format_exc(), encoding="utf-8")
            raise SystemExit(1)
    else:
        root = tk.Tk()
        rp_chat.App(root)
        root.mainloop()

"""Isolated Windows preview and executable smoke test; no real profile or provider."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from queue import Queue
import sys
import traceback
import threading

import rp_chat
from rp_storage import load_data

NAME = "Test Guide"
DRAFT = "Unsent player draft\nKeep both lines."
SCENE = [
    {"role": "user", "content": "Where is the bridge?"},
    {"role": "assistant", "content": "A bell rings upstream."},
]
RESULT = "A lantern appears on the opposite bank."


def smoke(mode):
    original = {"characters": {NAME: {"description": "Guide", "messages": SCENE}}}
    if mode == "--smoke-continue":
        assert not rp_chat.DATA.exists()
        rp_chat.save(original)

    root = rp_chat.tk.Tk()
    root.withdraw()
    def propagate_callback_error(_exception_type, exception, tb):
        raise exception.with_traceback(tb)

    root.report_callback_exception = propagate_callback_error
    app = rp_chat.App(root)
    assert app.active == NAME
    expected = [*SCENE, {"role": "assistant", "content": RESULT}]
    if mode == "--smoke-restore":
        assert app.entry.get("1.0", "end-1c") == DRAFT
        assert app.data["characters"][NAME]["messages"] == expected
        assert rp_chat.CONTINUE_SCENE not in rp_chat.DATA.read_text(encoding="utf-8")
        app._close()
        return

    requests = Queue()
    errors = []

    class Fixture(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.put((self.path, payload, self.headers.get("Authorization")))
            body = json.dumps({"choices": [{"finish_reason": "stop", "message": {
                "role": "assistant", "content": RESULT}}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    def fail(title, why):
        errors.append(f"{title}: {why}")
        root.quit()

    def finish_when_ready():
        if app.pending:
            root.after(15, finish_when_ready)
            return
        root.quit()

    with HTTPServer(("127.0.0.1", 0), Fixture) as server:
        fixture_thread = threading.Thread(target=server.serve_forever, daemon=True)
        fixture_thread.start()
        try:
            rp_chat.messagebox.showerror = fail
            app.endpoint.delete(0, "end")
            app.endpoint.insert(0, f"http://127.0.0.1:{server.server_port}/v1")
            app.model.delete(0, "end")
            app.model.insert(0, "ci-fixture")
            app.key.delete(0, "end")
            app.entry.insert("1.0", DRAFT)
            assert str(app.continue_button.cget("state")) == "normal"
            assert str(app.retry_button.cget("state")) == "disabled"
            root.after(0, app.continue_button.invoke)
            root.after(30, finish_when_ready)
            root.after(10000, lambda: fail("Fixture timeout", "Continuation did not complete"))
            root.mainloop()

            assert not errors, errors
            path, payload, authorization = requests.get_nowait()
            assert path == "/v1/chat/completions"
            assert authorization is None and payload["model"] == "ci-fixture"
            assert payload["messages"][1:-1] == SCENE
            assert payload["messages"][-1] == {"role": "user", "content": rp_chat.CONTINUE_SCENE}
            assert DRAFT not in json.dumps(payload, ensure_ascii=False)
            assert requests.empty()
            assert app.entry.get("1.0", "end-1c") == DRAFT
            assert load_data(rp_chat.DATA)[0]["characters"][NAME]["messages"] == expected, (
                f"Continuation did not persist (UI status: {app.status.cget('text')})")
            assert rp_chat.CONTINUE_SCENE not in app.history.get("1.0", "end-1c")
            app._close()
        finally:
            server.shutdown()
            fixture_thread.join(timeout=3)


if __name__ == "__main__":
    rp_chat.DATA = rp_chat.DATA.parent.with_name("ShadowRP-Continue-Scene-Test") / "chats.json"
    if len(sys.argv) > 1 and sys.argv[1] in {"--smoke-continue", "--smoke-restore"}:
        try:
            smoke(sys.argv[1])
        except Exception:
            rp_chat.DATA.parent.mkdir(parents=True, exist_ok=True)
            rp_chat.DATA.with_name("smoke-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            sys.exit(1)
    else:
        root = rp_chat.tk.Tk()
        rp_chat.App(root)
        root.mainloop()

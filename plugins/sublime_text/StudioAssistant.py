import json
import os
import subprocess
import sublime
import sublime_plugin

sessions = {}


class StudioAssistantCommand(sublime_plugin.WindowCommand):
    def run(self):
        window = self.window
        if window.active_panel() == "output.studio_chat":
            window.run_command("hide_panel")
            return
        view = window.active_view()
        path = view.file_name() if view else None
        folders = window.folders()
        repo = os.path.dirname(path) if path else (folders or [os.path.expanduser("~")])[0]
        while not os.path.exists(os.path.join(repo, ".git")):
            parent = os.path.dirname(repo)
            if parent == repo:
                repo = os.path.dirname(path) if path else (folders or [os.path.expanduser("~")])[0]
                break
            repo = parent
        panel = window.find_output_panel("studio_chat") or window.create_output_panel("studio_chat")
        session = sessions.setdefault((window.id(), repo), {"history": "", "busy": False})
        selected = ""
        if view and view.sel():
            region = view.sel()[0]
            selected = view.substr(sublime.Region(region.begin(), min(region.end(), region.begin()+15000)))
        context = (path or "Untitled") + "\n" + selected

        def display(text):
            panel.set_read_only(False)
            panel.run_command("append", {"characters": text + "\n\n", "scroll_to_end": True})
            panel.set_read_only(True)
            window.run_command("show_panel", {"panel": "output.studio_chat"})

        def finish(answer):
            session["busy"] = False
            session["history"] = (session["history"] + "\nCodex: " + answer)[-12000:]
            if panel.is_valid():
                display("Codex  >  " + answer)

        def worker(payload):
            try:
                root = sublime.load_settings("StudioAssistant.sublime-settings").get("root")
                interpreter = "Scripts/python.exe" if os.name == "nt" else "bin/python"
                cmd = [os.path.join(root, ".venv", interpreter),
                       os.path.join(root, "assistant.py"), "--ask"]
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                out, err = proc.communicate(json.dumps(payload).encode("utf-8"))
                answer = (out or err).decode("utf-8", "replace")
            except Exception as exc:
                answer = str(exc)
            sublime.set_timeout(lambda: finish(answer), 0)

        def submit(question):
            if not question.strip() or session["busy"]:
                return
            if question == "/clear":
                session["history"] = ""
                window.destroy_output_panel("studio_chat")
                return
            payload = dict(question=question, repo=repo, context=context, history=session["history"])
            session["busy"] = True
            session["history"] += "\nYou: " + question
            display("You  >  " + question + "\nThinking …")
            sublime.set_timeout_async(lambda: worker(payload), 0)

        if session["busy"]:
            window.run_command("show_panel", {"panel": "output.studio_chat"})
        else:
            window.show_input_panel("Ask Codex" + (" with selection" if selected else ""),
                                    "", submit, None, None)


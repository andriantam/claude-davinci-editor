"""Following a Claude Code chat: reading its file in steps, without touching it. The chats here are made up."""

import base64
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from resolve_tools import cache, chats

CHAT = "11111111-2222-3333-4444-555555555555"
PIXEL = base64.b64encode(b"\xff\xd8 not a real picture").decode()


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.top = Path(self.tmp.name).resolve()
        self.project = self.top / "home" / "work" / "my-editor"
        self.project.mkdir(parents=True)
        for patch in (mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.top / "claude"), cache.CACHE_ENV: str(self.top / "cache")}),
                      mock.patch.object(cache, "find_project_root", return_value=self.project), mock.patch.object(Path, "home", return_value=self.top / "home")):
            patch.start()
            self.addCleanup(patch.stop)
        self.clock, self.count = 1_800_000_000, 0
        self.file = self.chat(self.project.parent)

    def chat(self, started_in, name=CHAT):
        folder = self.top / "claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(started_in))
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{name}.jsonl"

    def row(self, kind, content=None, **more):
        self.clock, self.count = self.clock + 1, self.count + 1
        entry = {"type": kind, "uuid": f"u{self.count}", "timestamp": datetime.fromtimestamp(self.clock, timezone.utc).isoformat().replace("+00:00", "Z"), **more}
        if content is not None:
            entry["message"] = {"role": kind, "content": content, **({"stop_reason": more.pop("stop")} if "stop" in more else {})}
        return json.dumps(entry, separators=(",", ":")) + "\n"

    def add(self, *rows, file=None):
        with (file or self.file).open("a", encoding="utf-8") as out:
            out.write("".join(rows))

    def asks(self, text="Make a reel in my-editor from https://example.com/reel/1, please"):
        return self.row("user", text, origin={"kind": "human"})

    def test_a_chat_is_told_in_order(self):
        self.add(self.asks(), self.row("assistant", [{"type": "thinking", "thinking": "Look first."}]), self.row("assistant", [{"type": "text", "text": "I'll look."}]),
                 self.row("assistant", [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls", "description": "List files"}}]),
                 self.row("user", [{"type": "tool_result", "tool_use_id": "t1", "content": "a.mp4", "is_error": False}]),
                 self.row("assistant", [{"type": "text", "text": "Done."}], stop="end_turn"), json.dumps({"type": "ai-title", "aiTitle": "My reel"}, separators=(",", ":")) + "\n")
        before = self.file.read_bytes()
        got = chats.follow(CHAT)
        self.assertEqual([e["kind"] for e in got["events"]], ["you", "think", "say", "do", "result", "say", "rest"])
        self.assertEqual((got["title"], got["links"]), ("My reel", ["https://example.com/reel/1"]))
        self.assertEqual((got["events"][3]["text"], got["events"][3]["full"], got["events"][4]["step"]), ("List files", "ls", "t1"))
        self.assertEqual(self.file.read_bytes(), before)

    def test_only_what_is_new_comes_next(self):
        self.add(self.asks())
        first = chats.follow(CHAT)
        line = self.row("assistant", [{"type": "text", "text": "Next"}])
        self.add(line[:30])                                     # a line still being written
        half = chats.follow(CHAT, first["marks"])
        self.assertEqual(half["events"], [])
        self.add(line[30:])
        self.assertEqual([e["text"] for e in chats.follow(CHAT, half["marks"])["events"]], ["Next"])

    def test_system_text_is_not_shown_as_the_users(self):
        self.add(self.asks("<system-reminder>private rules</system-reminder>Hello"), self.row("user", "summary", isCompactSummary=True), self.row("user", "injected", isMeta=True),
                 self.row("user", "from a task", origin={"kind": "task-notification"}),
                 self.row("attachment", attachment={"type": "queued_command", "prompt": "Shorter please", "origin": {"kind": "human"}}),
                 self.row("attachment", attachment={"type": "queued_command", "prompt": "from a peer", "origin": {"kind": "peer"}}))
        self.assertEqual([e["text"] for e in chats.follow(CHAT)["events"]], ["Hello", "Shorter please"])

    def test_pictures_and_the_studied_video_can_be_seen(self):
        study = self.top / "cache" / "studies" / "the-reel"
        study.mkdir(parents=True)
        (study / "source.mp4").write_bytes(b"x")
        (study / "sheet.jpg").write_bytes(b"x")
        (study / "older.jpg").write_bytes(b"x")
        os.utime(study / "older.jpg", (1, 1))
        os.utime(study / "sheet.jpg", (self.clock + 50, self.clock + 50))
        self.add(self.asks(), self.row("assistant", [{"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "/gone/a.jpg"}}]),
                 self.row("user", [{"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": PIXEL}}]}]),
                 self.row("assistant", [{"type": "text", "text": "See .cache/studies/the-reel"}]))
        got = chats.follow(CHAT)
        self.assertEqual([(Path(m["path"]).name, m.get("reference", False)) for m in got["media"]], [("source.mp4", True), ("sheet.jpg", False), ("t1-0.jpg", False)])
        shown = Path(next(e for e in got["events"] if e["kind"] == "result")["pictures"][0])
        self.assertEqual(shown.read_bytes(), base64.b64decode(PIXEL))
        self.assertTrue(shown.is_relative_to(self.top / "cache" / "desk" / "_chats" / CHAT))

    def test_a_very_long_chat_keeps_the_request(self):
        self.add(self.asks(), *(self.row("assistant", [{"type": "text", "text": f"Step {n} " + "x" * 300}]) for n in range(40)))
        with mock.patch.object(chats, "TAIL", 3000):
            events = chats.follow(CHAT)["events"]
        self.assertEqual((events[0]["kind"], events[-1]["text"][:7]), ("you", "Step 39"))
        self.assertLess(len(events), 12)

    def test_helpers_and_damaged_lines(self):
        self.add(self.asks(), "{broken \"type\":\"user\"\n", self.row("assistant", "not a list"))
        helper = self.file.with_suffix("") / "subagents" / "agent-1.jsonl"
        helper.parent.mkdir(parents=True)
        self.add(self.row("user", "helper's orders", origin={"kind": "human"}), self.row("assistant", [{"type": "text", "text": "Helping"}]), file=helper)
        self.assertEqual([(e["kind"], e.get("helper")) for e in chats.follow(CHAT)["events"]], [("you", None), ("say", "agent-1")])

    def test_only_chats_about_this_project_are_listed(self):
        self.add(self.asks())
        self.add(self.asks("Something else"), file=self.chat(self.project.parent, "22222222-other-chat"))
        self.add(self.asks("Hi"), file=self.chat(self.project, "33333333-in-project"))
        self.add(self.asks("my-editor"), file=self.chat(self.top / "elsewhere", "44444444-elsewhere"))
        self.assertEqual({c["chat"] for c in chats.listing()}, {CHAT, "33333333-in-project"})
        for wrong in ("44444444-elsewhere", "../../secret", ""):
            with self.assertRaises(ValueError):
                chats.follow(wrong)


if __name__ == "__main__":
    unittest.main()

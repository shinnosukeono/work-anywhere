"""Two-person meetings, explicit consent, isolated invitations and durable dispatch claims."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager, closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from meeting_providers import SpeechStream, make_plan


def normalize(text):
    return re.sub(r"[\s，。！？,.!?]", "", text)


class MeetingStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.streams = {}

    @contextmanager
    def db(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock, closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS meetings (id TEXT PRIMARY KEY, data TEXT NOT NULL)")
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def save(db, room):
        db.execute("INSERT OR REPLACE INTO meetings VALUES (?, ?)",
                   (room["id"], json.dumps(room, ensure_ascii=False)))

    @staticmethod
    def load(db, rid, user=None):
        row = db.execute("SELECT data FROM meetings WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("会议不存在或已过期")
        room = json.loads(row[0])
        if time.time() > room["expires"] or (user is not None and user not in room["members"]):
            raise ValueError("会议不存在或无权访问")
        return room

    def create(self, user, machine, project):
        rid, invitation = secrets.token_urlsafe(18), secrets.token_urlsafe(24)
        now = time.time()
        room = dict(id=rid, host=user, machine=machine, project=project,
                    invite_hash=hashlib.sha256(invitation.encode()).hexdigest(),
                    expires=now + 4 * 3600, members={user: {"active": False}},
                    signals=[], signal_seq=0, transcript=[], plan=None, revision=0,
                    arm=None, dispatch=None, ended=False)
        with self.db() as db:
            db.execute("DELETE FROM meetings WHERE json_extract(data, '$.expires') < ?", (now - 7 * 86400,))
            count = db.execute("SELECT count(*) FROM meetings WHERE json_extract(data,'$.host')=? AND json_extract(data,'$.expires')>?", (user, now)).fetchone()[0]
            if count >= 5:
                raise ValueError("同时最多保留五个会议，请稍后再试")
            self.save(db, room)
        return {"id": rid, "invite": invitation}

    def join(self, rid, user, invitation, consent):
        if consent is not True:
            raise ValueError("加入前请同意会议转写")
        with self.db() as db:
            room = self.load(db, rid)
            if room["ended"]:
                raise ValueError("会议已结束")
            if user not in room["members"]:
                digest = hashlib.sha256(str(invitation).encode()).hexdigest()
                if len(room["members"]) >= 2 or not hmac.compare_digest(digest, room["invite_hash"]):
                    raise ValueError("邀请无效或会议已满")
                room["members"][user] = {"active": False}
                room["invite_hash"] = ""  # Single guest; invitation cannot be reused by another account.
            room["members"][user] = {"active": True, "seen": time.time()}
            self.save(db, room)

    def transcript(self, rid, user, item, text):
        if not isinstance(text, str) or not text.strip():
            return
        with self.db() as db:
            room = self.load(db, rid, user)
            if len(room["transcript"]) >= 3000:
                raise ValueError("会议记录已达到上限")
            if not any(t["id"] == item for t in room["transcript"]):
                room["transcript"].append({"id": item, "speaker": user, "text": text[:4000], "at": time.time()})
                self.save(db, room)

    def snapshot(self, rid, user, after):
        with self.db() as db:
            room = self.load(db, rid, user)
            member = room["members"][user]
            member["seen"] = time.time()
            self.save(db, room)
            stream = self.streams.get((rid, user))
            return {"id": rid, "host": room["host"], "self": user,
                    "members": room["members"], "ended": room["ended"],
                    "signals": [s for s in room["signals"] if s["seq"] > after and s["from"] != user],
                    "cursor": room["signal_seq"], "transcript": room["transcript"],
                    "plan": room["plan"], "revision": room["revision"],
                    "arm": room["arm"], "dispatch": room["dispatch"],
                    "asr_error": stream.error if stream else ""}

    def signal(self, rid, user, payload):
        if payload.get("type") not in ("offer", "answer", "candidate", "ready") or len(json.dumps(payload)) > 20000:
            raise ValueError("无效通话信令")
        with self.db() as db:
            room = self.load(db, rid, user)
            if room["ended"] or not room["members"][user]["active"]:
                raise ValueError("请先加入会议")
            room["signal_seq"] += 1
            room["signals"].append({"seq": room["signal_seq"], "from": user, "payload": payload})
            room["signals"] = room["signals"][-200:]
            self.save(db, room)

    def claim(self, rid, user, revision, spoken_id=None, clicked=False):
        with self.db() as db:
            room = self.load(db, rid, user)
            if user != room["host"] or room["ended"]:
                raise ValueError("仅主持人可以执行当前会议方案")
            if room["dispatch"]:
                return room, False
            if not room["plan"] or revision != room["revision"]:
                raise ValueError("方案已变化，请重新查看并确认")
            if not clicked:
                arm = room["arm"]
                match = next((t for t in room["transcript"] if t["id"] == spoken_id), None)
                if not arm or time.time() > arm["expires"] or not match or match["speaker"] != user or match["at"] < arm["at"] or normalize(match["text"]) != normalize(arm["phrase"]):
                    raise ValueError("尚未收到主持人对当前方案的确认口令")
            room["dispatch"] = {"state": "sending", "at": time.time()}
            room["arm"] = None
            self.save(db, room)  # Commit before network I/O: never blindly retry an uncertain send.
            return room, True


class MeetingMixin:
    meeting_store = MeetingStore(os.environ.get("VOICEIDE_MEETINGS_DB", "/var/lib/voiceide/meetings.sqlite3"))

    def meeting_config(self):
        try:
            return json.loads(Path(os.environ.get("VOICEIDE_MEETINGS_CONFIG", "/etc/voiceide-meetings.json")).read_text())
        except (OSError, ValueError):
            return {}

    def meeting_get(self, path, root):
        if path in ("/meetings", "/assets/meetings.js", "/assets/meeting-audio.js"):
            name = {"/meetings": "meetings.html", "/assets/meetings.js": "meetings.js", "/assets/meeting-audio.js": "meeting-audio.js"}[path]
            self.send_file(root / "apps/mobile" / name, "text/html; charset=utf-8" if name.endswith("html") else "text/javascript; charset=utf-8")
            return True
        if not path.startswith("/api/meetings"):
            return False
        try:
            config = self.meeting_config()
            if path == "/api/meetings/config":
                ice = config.get("ice_servers", [])
                self.send_json(200, {"asr": bool(config.get("asr_key_file")),
                    "agent": bool(config.get("agent_key_file") and config.get("agent_endpoint") and config.get("agent_model")),
                    "ice_servers": ice, "relay": any("turn" in str(s.get("urls", "")) for s in ice)})
            else:
                rid = path.split("/")[-1]
                after = int(parse_qs(urlsplit(self.path).query).get("after", ["0"])[0])
                self.send_json(200, self.meeting_store.snapshot(rid, self.workspace()[0], after))
        except (ValueError, TypeError):
            self.send_json(400, {"error": "会议不存在或请求无效"})
        return True

    def meeting_post(self, path, dispatch):
        if not path.startswith("/api/meetings"):
            return False
        try:
            if self.headers.get("Origin") != self.allowed_origin:
                raise ValueError("请求来源无效")
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ValueError("需要 JSON 请求")
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 40000:
                raise ValueError("请求过大")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("请求无效")
            user = self.workspace()[0]
            store = self.meeting_store
            config = self.meeting_config()
            if path == "/api/meetings":
                project = body.get("project", "")
                if not isinstance(project, str) or not re.fullmatch(r"[0-9a-f-]{36}", project):
                    raise ValueError("请选择执行项目")
                machine, _, error = self.machine_target()
                if error:
                    raise ValueError("所选电脑不可用")
                if machine.get("shared_share"):
                    raise PermissionError("团队共享设备不支持创建会议")
                code, projects = self.bridge_request("/projects")
                if code != 200 or not any(p.get("id") == project for p in projects.get("projects", [])):
                    raise ValueError("项目不可用")
                result = store.create(user, machine["id"], project)
            else:
                match = re.fullmatch(r"/api/meetings/([\w-]{24})/(join|signal|audio|leave|end|plan|arm|execute)", path)
                if not match:
                    raise ValueError("无效会议操作")
                rid, action = match.groups()
                if action == "join":
                    store.join(rid, user, body.get("invite", ""), body.get("consent"))
                    result = {"joined": True}
                else:
                    with store.db() as db:
                        room = store.load(db, rid, user)
                        if room["ended"] and action != "leave":
                            raise ValueError("会议已结束")
                    result = {"ok": True}
                    if action == "signal":
                        store.signal(rid, user, body)
                    elif action == "audio":
                        if not room["members"][user]["active"]:
                            raise ValueError("请先加入会议")
                        audio = base64.b64decode(body.get("audio", ""), validate=True)
                        if not audio or len(audio) > 16000 or len(audio) % 2 or type(body.get("seq")) is not int:
                            raise ValueError("音频格式无效")
                        key = (rid, user)
                        with store.lock:
                            stream = store.streams.get(key)
                            if not stream:
                                stream = SpeechStream(config, lambda item, text: store.transcript(rid, user, item, text))
                                store.streams[key] = stream
                        stream.push(body["seq"], audio)
                    elif action in ("leave", "end"):
                        if action == "end" and user != room["host"]:
                            raise ValueError("只有主持人可以结束会议")
                        with store.db() as db:
                            room = store.load(db, rid, user)
                            people = list(room["members"]) if action == "end" else [user]
                            for person in people:
                                room["members"][person]["active"] = False
                                stream = store.streams.pop((rid, person), None)
                                if stream:
                                    stream.finish()
                            if action == "end":
                                room["ended"] = True
                            room["arm"] = None
                            self.meeting_store.save(db, room)
                    elif action == "plan":
                        if user != room["host"] or room["dispatch"]:
                            raise ValueError("仅主持人在执行前可以生成方案")
                        if not room["transcript"]:
                            raise ValueError("尚无转写记录")
                        if len(json.dumps(room["transcript"]).encode()) > 200000:
                            raise ValueError("会议记录过长，请分段开会")
                        plan = make_plan(config, room["transcript"])
                        with store.db() as db:
                            current = store.load(db, rid, user)
                            if current["dispatch"] or current["ended"] or current["revision"] != room["revision"]:
                                raise ValueError("会议状态已变化，请刷新")
                            current.update(plan=plan, revision=room["revision"] + 1, arm=None)
                            store.save(db, current)
                    elif action == "arm":
                        with store.db() as db:
                            room = store.load(db, rid, user)
                            if user != room["host"] or not room["plan"] or room["dispatch"] or body.get("revision") != room["revision"]:
                                raise ValueError("请先查看当前方案")
                            words = "春夏秋冬山河星月"
                            phrase = "确认执行" + "".join(secrets.choice(words) for _ in range(4))
                            room["arm"] = {"phrase": phrase, "at": time.time(), "expires": time.time() + 60}
                            store.save(db, room)
                    elif action == "execute":
                        room, claimed = store.claim(rid, user, body.get("revision"), body.get("spoken_id"), body.get("confirmed") is True)
                        if claimed:
                            try:
                                code, data = dispatch(room)
                                outcome = {"state": "sent" if 200 <= code < 300 else "uncertain", "result": data if 200 <= code < 300 else None}
                            except Exception:
                                outcome = {"state": "uncertain"}
                            with store.db() as db:
                                room = store.load(db, rid, user)
                                room["dispatch"] = outcome
                                store.save(db, room)
                        result = {"dispatch": room["dispatch"]}
            self.send_json(200, result)
        except (BrokenPipeError, ConnectionError):
            pass  # A closing browser can abort the response after its action was committed.
        except PermissionError as exc:
            self.send_json(403, {"error": str(exc)[:140]})
        except (ValueError, TypeError, KeyError) as exc:
            self.send_json(400, {"error": str(exc)[:140]})
        except Exception:
            self.send_json(503, {"error": "会议服务暂不可用，请检查 API 配置或网络"})
        return True

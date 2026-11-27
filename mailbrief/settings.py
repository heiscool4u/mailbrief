"""환경설정: AI 연결·서명·내 계정. 설정 파일에는 비밀값을 두지 않고 API 키는 macOS 키체인에 둔다.

설정 파일(0600, 저장소 밖)에는 제공자·모델·서명·이메일·표시 이름·답장 발송 스위치만 남는다.
"""

import json
import os
import re
import subprocess
from pathlib import Path

PROVIDERS = {
    # 이름: (화면 표시, 기본 모델, 외부 전송 여부)
    "local": ("로컬 LLM (내 맥)", "local-main", False),
    "anthropic": ("Claude (Anthropic)", "claude-haiku-5-5", True),
    "openai": ("ChatGPT (OpenAI)", "gpt-4o-mini", True),
    "gemini": ("Gemini (Google)", "gemini-2.5-flash", True),
}
REMOTE = tuple(k for k, v in PROVIDERS.items() if v[2])
SIGNATURE_LIMIT = 500
_MODEL = re.compile(r"^[\w.\-:/]{1,80}$")
_EMAIL = re.compile(r"^[^@\s<>]{1,64}@[^@\s<>]{1,190}\.[A-Za-z]{2,}$")
_KEY = re.compile(r"^[A-Za-z0-9_\-.]{16,300}$")
_SERVICE = "mailbrief"
DEFAULTS = {"provider": "local", "models": {}, "signature": "", "email": "", "name": "",
            "remote_consent": False, "send_enabled": False}


def default_path() -> Path:
    env = os.environ.get("MAILBRIEF_SETTINGS")
    if env:
        return Path(env)
    return Path.home() / "Library" / "Application Support" / "mailbrief" / "settings.json"


class Keychain:
    """macOS 키체인(generic password). 키는 명령줄 인자가 아니라 표준입력으로 넘긴다."""

    def get(self, provider: str) -> str | None:
        r = subprocess.run(["security", "find-generic-password", "-s", _SERVICE, "-a", provider,
                            "-w"], capture_output=True, text=True, check=False)
        return r.stdout.strip() or None if r.returncode == 0 else None

    def set(self, provider: str, key: str) -> None:
        if not _KEY.match(key):
            raise ValueError("API 키 형식이 올바르지 않다")
        cmd = f'add-generic-password -U -s {_SERVICE} -a {provider} -w "{key}"\n'
        r = subprocess.run(["security", "-i"], input=cmd, capture_output=True, text=True,
                           check=False)
        if r.returncode != 0 or "error" in r.stderr.lower():
            raise OSError("키체인에 저장하지 못했다")

    def delete(self, provider: str) -> None:
        subprocess.run(["security", "delete-generic-password", "-s", _SERVICE, "-a", provider],
                       capture_output=True, check=False)


class Settings:
    def __init__(self, path: Path, keystore=None):
        self.path = Path(path)
        self.keystore = keystore or Keychain()
        self.data = json.loads(json.dumps(DEFAULTS))
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    raise TypeError
            except (ValueError, TypeError):
                raise ValueError(f"설정 파일을 읽을 수 없다: {self.path}") from None
            self.data.update({k: loaded[k] for k in DEFAULTS if k in loaded})

    def model(self, provider: str | None = None) -> str:
        provider = provider or self.data["provider"]
        return self.data["models"].get(provider) or PROVIDERS[provider][1]

    def public(self) -> dict:
        """화면에 돌려줄 설정. API 키는 있는지와 끝 4자리만 보인다."""
        keys = {}
        for p in REMOTE:
            key = self.keystore.get(p)
            keys[p] = {"set": bool(key), "hint": f"…{key[-4:]}" if key else ""}
        return {**self.data, "models": {p: self.model(p) for p in PROVIDERS}, "keys": keys,
                "providers": {p: v[0] for p, v in PROVIDERS.items()}, "remote": list(REMOTE)}

    def update(self, body: dict) -> None:
        """화면에서 온 값을 검증하고 저장한다. 하나라도 틀리면 아무것도 바꾸지 않는다."""
        new = json.loads(json.dumps(self.data))
        provider = body.get("provider", new["provider"])
        if provider not in PROVIDERS:
            raise ValueError("모르는 AI 제공자")
        if provider in REMOTE and not body.get("remote_consent", new["remote_consent"]):
            raise ValueError("외부 API를 쓰려면 메일 내용이 외부로 전송됨에 동의해야 한다")
        new["provider"] = provider
        new["remote_consent"] = bool(body.get("remote_consent", new["remote_consent"]))
        send_enabled = body.get("send_enabled", new["send_enabled"])
        if not isinstance(send_enabled, bool):
            raise ValueError("답장 발송 설정이 올바르지 않다")
        new["send_enabled"] = send_enabled
        for p, model in (body.get("models") or {}).items():
            if p not in PROVIDERS or not isinstance(model, str) or not _MODEL.match(model):
                raise ValueError("모델 이름이 올바르지 않다")
            new["models"][p] = model
        signature = body.get("signature", new["signature"])
        if not isinstance(signature, str) or len(signature) > SIGNATURE_LIMIT:
            raise ValueError(f"서명은 {SIGNATURE_LIMIT}자 이하")
        new["signature"] = signature.replace("\r\n", "\n").strip()
        email = body.get("email", new["email"])
        if not isinstance(email, str) or (email and not _EMAIL.match(email.strip())):
            raise ValueError("이메일 주소 형식이 올바르지 않다")
        new["email"] = email.strip()
        name = body.get("name", new["name"])
        if not isinstance(name, str) or len(name) > 40:
            raise ValueError("이름은 40자 이하")
        new["name"] = re.sub(r"[<>\r\n]", "", name).strip()
        keys = body.get("api_keys") or {}
        for p, key in keys.items():
            if p not in REMOTE or not isinstance(key, str) or (key and not _KEY.match(key)):
                raise ValueError("API 키 형식이 올바르지 않다")
        for p in body.get("delete_keys") or []:
            if p not in REMOTE:
                raise ValueError("모르는 AI 제공자")
        self.data = new
        self.save()
        for p, key in keys.items():
            if key:
                self.keystore.set(p, key.strip())
        for p in body.get("delete_keys") or []:
            self.keystore.delete(p)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, json.dumps(self.data, ensure_ascii=False, indent=1).encode("utf-8"))
        finally:
            os.close(fd)
        os.replace(tmp, self.path)

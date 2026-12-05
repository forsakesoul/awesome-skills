"""Local google-colab-cli bridge for colab-h3 runners.

Keeps heavy assets (40 GB H3 weights, ComfyUI deps, Chrome/motion-use install)
strictly in Colab + Google Drive, while exchanging only lightweight inputs,
finished outputs, and one-shot short-lived access tokens.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CONFIG_PATH = Path.home() / ".config/colab-h3/config.json"
DEFAULT_CLI_CONFIG = Path.home() / ".config/colab-h3/colab-cli-sessions.json"


def colab_bin():
    found = shutil.which("colab")
    if found:
        return found
    fallback = Path.home() / ".local/bin/colab"
    if fallback.is_file():
        return str(fallback)
    raise RuntimeError("未找到 colab CLI。请先安装：uv tool install google-colab-cli")


def load_h3_config(path=CONFIG_PATH):
    path = Path(path)
    if not path.is_file():
        raise RuntimeError(f"未找到配置文件：{path}")
    return json.loads(path.read_text(encoding="utf-8"))


def drive_cache_id_from_config(cfg=None):
    cfg = cfg if cfg is not None else load_h3_config()
    url = str(cfg.get("drive_cache_url", "")).rstrip("/")
    cache_id = url.split("/")[-1] if url else ""
    if not re.fullmatch(r"[\w-]+", cache_id):
        raise RuntimeError("config.json 中的 drive_cache_url 无效")
    return cache_id


def mint_drive_access_token(cfg=None):
    """Exchange the macOS Keychain refresh token locally for a short-lived access token.

    Never sends refresh_token or client_secret to the remote Colab VM.
    """
    cfg = cfg if cfg is not None else load_h3_config()
    kc = cfg.get("keychain") or {}
    service, account = kc.get("service", ""), kc.get("account", "")
    if not service or not account:
        raise RuntimeError("config.json 缺少 keychain.service / keychain.account")
    res = subprocess.run(
        ["security", "find-generic-password", "-s", service, "-a", account, "-w"],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError("无法读取本机钥匙串中的 Drive 凭据")
    creds = json.loads(res.stdout)
    form = {k: creds[k] for k in ("client_id", "client_secret", "refresh_token")}
    form["grant_type"] = "refresh_token"
    req = Request("https://oauth2.googleapis.com/token", data=urlencode(form).encode())
    with urlopen(req, timeout=25) as resp:
        auth = json.load(resp)
    token = auth.get("access_token", "").strip()
    if not token:
        raise RuntimeError("Google OAuth 未返回有效的 access_token")
    return token


class ColabCLI:
    def __init__(self, config_path=DEFAULT_CLI_CONFIG, auth=None):
        self.binary = colab_bin()
        self.config_path = Path(config_path) if config_path else None
        self.auth = auth

    def base_cmd(self):
        cmd = [self.binary]
        if self.auth:
            cmd.extend(["--auth", self.auth])
        if self.config_path:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            cmd.extend(["--config", str(self.config_path)])
        return cmd

    def run(self, args, *, check=True, capture=False, input_text=None, timeout=None):
        cmd = self.base_cmd() + list(args)
        if capture:
            res = subprocess.run(
                cmd,
                input=input_text,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if check and res.returncode != 0:
                detail = (res.stderr or res.stdout or "").strip()[-1200:]
                raise RuntimeError(f"colab {' '.join(args[:2])} failed ({res.returncode}): {detail}")
            return res
        res = subprocess.run(cmd, input=input_text, text=True, timeout=timeout)
        if check and res.returncode != 0:
            raise RuntimeError(f"colab {' '.join(args[:2])} failed ({res.returncode})")
        return res

    def sessions_text(self):
        return self.run(["sessions"], capture=True).stdout

    def usage_text(self):
        return self.run(["usage"], capture=True, check=False).stdout

    def has_session(self, name):
        out = self.sessions_text()
        for line in out.splitlines():
            parts = line.split()
            if parts and parts[0].strip("[]") == name:
                return True
            cells = [c.strip().strip("[]") for c in line.replace("│", "|").split("|") if c.strip()]
            if cells and cells[0] == name:
                return True
        return False

    def ensure_session(self, name, *, gpu=None, tpu=None, high_mem=False):
        """Reuse an existing live session (warm cache) or allocate a new one."""
        if self.has_session(name):
            return False
        args = ["new", "-s", name]
        if gpu:
            args.extend(["--gpu", gpu])
        if tpu:
            args.extend(["--tpu", tpu])
        if high_mem:
            args.append("--high-mem")
        self.run(args)
        return True

    def upload(self, session, local_path, remote_path):
        self.run(["upload", "-s", session, str(local_path), str(remote_path)])

    def upload_secret(self, session, secret_value, remote_path):
        """Upload a one-shot secret via a 0600 local temp file, avoiding argv/history logs."""
        fd, tmp = tempfile.mkstemp(prefix=".colab-h3-sec-", suffix=".tmp")
        tmp_path = Path(tmp)
        try:
            os.chmod(tmp_path, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(secret_value)
            self.upload(session, tmp_path, remote_path)
        finally:
            try:
                tmp_path.unlink()
            except FileNotFoundError:
                pass

    def download(self, session, remote_path, local_path):
        Path(local_path).parent.mkdir(parents=True, exist_ok=True)
        self.run(["download", "-s", session, str(remote_path), str(local_path)])

    def exec_code(self, session, code, *, idle_timeout=0, timeout=None):
        return self.run(
            ["exec", "-s", session, "--timeout", str(idle_timeout)],
            input_text=code,
            timeout=timeout,
        )

    def exec_file(self, session, script_path, *, idle_timeout=0, timeout=None):
        return self.run(
            ["exec", "-s", session, "--timeout", str(idle_timeout), "-f", str(script_path)],
            timeout=timeout,
        )

    def stop(self, session):
        return self.run(["stop", "-s", session], check=False)

    def url(self, session):
        return self.run(["url", "-s", session], capture=True).stdout.strip()

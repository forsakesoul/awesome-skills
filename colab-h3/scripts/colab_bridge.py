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
import time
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

    def upload(self, session, local_path, remote_path, *, attempts=3):
        # 上传是覆盖写，可安全重试；本机网络抖动时单次上传常因写超时失败。
        for attempt in range(attempts):
            if self.run(["upload", "-s", session, str(local_path), str(remote_path)], check=False).returncode == 0:
                return
            if attempt < attempts - 1:
                time.sleep(10)
        raise RuntimeError(f"colab upload failed ({attempts} 次)：{Path(local_path).name}")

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

    def _short_exec(self, session, code, *, capture=False, limit=120):
        """短 exec：远端连接卡住时 `--timeout 0` 会永远不返回，这里给本机进程设上限，超时按一次失败处理。"""
        try:
            return self.run(["exec", "-s", session, "--timeout", "60"], input_text=code,
                            capture=capture, check=False, timeout=limit)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess([], 124, stdout="", stderr="timeout")

    def run_detached(self, session, code, remote_dir, *, poll_seconds=30, max_poll_failures=10):
        """在运行时后台跑长任务，本机只做短轮询。

        一条 `colab exec` 撑完整个渲染时，本机网络一断任务就随之失败；这里把代码写到远端文件，
        用独立进程组启动，再用短 exec 轮询退出码，轮询本身断线只计数重试，不影响远端任务。
        """
        job, log, rc = f"{remote_dir}/job.py", f"{remote_dir}/job.log", f"{remote_dir}/job.rc"
        fd, tmp = tempfile.mkstemp(prefix=".colab-h3-job-", suffix=".py")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(code)
            self.upload(session, tmp, job)
        finally:
            Path(tmp).unlink(missing_ok=True)
        # 已有 job.pid 时不重复启动：启动请求本身断线后重试也只跑一份。
        launch = (
            "import subprocess, sys\nfrom pathlib import Path\n"
            f"pid = Path({remote_dir!r}) / 'job.pid'\n"
            "if not pid.exists():\n"
            "    p = subprocess.Popen(['bash', '-c', sys.executable + "
            f"{' ' + job + ' > ' + log + ' 2>&1; echo $? > ' + rc!r}], start_new_session=True)\n"
            "    pid.write_text(str(p.pid))\n"
        )
        for attempt in range(3):
            if self._short_exec(session, launch).returncode == 0:
                break
            time.sleep(10)
        else:
            raise RuntimeError("后台任务启动失败（3 次）")
        probe = (
            "from pathlib import Path\n"
            f"rc = Path({rc!r}); log = Path({log!r})\n"
            "tail = log.read_text(errors='replace').splitlines()[-1:] if log.exists() else []\n"
            "print('JOBSTATE=' + (rc.read_text().strip() if rc.exists() else 'running'))\n"
            "print('JOBTAIL=' + (tail[0][-160:] if tail else ''))\n"
        )
        failures, last_tail = 0, None
        while True:
            time.sleep(poll_seconds)
            res = self._short_exec(session, probe, capture=True)
            state = next((l[9:] for l in res.stdout.splitlines() if l.startswith("JOBSTATE=")), None)
            if res.returncode != 0 or state is None:
                failures += 1
                print(f"[colab-h3] 轮询失败 {failures}/{max_poll_failures}，远端任务不受影响")
                if failures >= max_poll_failures:
                    raise RuntimeError("连续轮询失败，远端任务状态未知；会话保留时可稍后用 colab exec 读取 job.rc")
                continue
            failures = 0
            tail = next((l[8:] for l in res.stdout.splitlines() if l.startswith("JOBTAIL=")), "")
            if tail and tail != last_tail:
                print(f"[colab-h3] {tail}")
                last_tail = tail
            if state != "running":
                if state != "0":
                    self.run(["download", "-s", session, log, str(Path(tempfile.gettempdir()) / "colab-h3-job.log")], check=False)
                    raise RuntimeError(f"远端任务失败（退出码 {state}），日志已下载到 {tempfile.gettempdir()}/colab-h3-job.log")
                return

    def exec_file(self, session, script_path, *, idle_timeout=0, timeout=None):
        return self.run(
            ["exec", "-s", session, "--timeout", str(idle_timeout), "-f", str(script_path)],
            timeout=timeout,
        )

    def stop(self, session):
        return self.run(["stop", "-s", session], check=False)

    def url(self, session):
        return self.run(["url", "-s", session], capture=True).stdout.strip()

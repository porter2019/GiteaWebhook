#!/usr/bin/env python3
import hmac
import hashlib
import yaml
import subprocess
import time
import os
import datetime
import requests
import threading
from flask import Flask, request

# ======= 配置加载 =======
CONFIG_PATH = "/data/website/api/applet/webhook/config.yaml"
with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    config = yaml.safe_load(f)

SECRET = str(config.get("server", {}).get("secret", "")).encode()
DEFAULT_SCRIPT = config.get("default_script", "")
BARK_CONF = config.get("bark", {})
BARK_ENABLED = BARK_CONF.get("enable", False)
BARK_URL = BARK_CONF.get("url", "")
BARK_TITLE = BARK_CONF.get("title", "Webhook 通知")
BARK_GROUP = BARK_CONF.get("group", "python")

app = Flask(__name__)
LOG_FILE = "/data/website/api/applet/webhook/logs/webhook.log"

# 全局线程池管理
active_threads = set()

def thread_cleanup():
    """清理已完成的线程"""
    global active_threads
    active_threads = {t for t in active_threads if t.is_alive()}

# ======= 日志函数 =======
def log(message: str):
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    msg = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {message}"
    print(msg)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(msg + "\n")


# ======= Bark 通知 =======
def send_bark(title: str, body: str):
    if not BARK_ENABLED or not BARK_URL:
        return
    try:
        # 不使用daemon线程，确保通知能发送完成
        bark_thread = threading.Thread(
            target=_send_bark_sync,
            args=(title, body)
        )
        bark_thread.start()
        
        # 管理线程引用，避免线程泄漏
        global active_threads
        active_threads.add(bark_thread)
        thread_cleanup()
        
    except Exception as e:
        log(f"⚠️ 创建Bark通知线程失败: {e}")


def _send_bark_sync(title: str, body: str):
    """同步发送Bark通知的内部方法（POST 方式）"""
    try:
        # 构造 POST 请求的 JSON 载荷
        payload = {
            "title": title,
            "body": body,
            "group": BARK_GROUP
        }
        
        # 使用 json 参数会自动将字典转为 JSON 字符串，并设置 Content-Type 为 application/json
        response = requests.post(BARK_URL, json=payload, timeout=15)  # 增加超时时间
        
        if response.status_code == 200:
            log(f"✅ Bark通知已发送: {title}")
        else:
            log(f"⚠️ Bark通知发送失败，状态码: {response.status_code}")
    except Exception as e:
        log(f"⚠️ Bark 通知失败: {e}")


# ======= 执行部署脚本 =======
def execute_script(script_path, repo_name, branch):
    log_name = f"/data/website/api/applet/webhook/logs/{repo_name}-{branch}.log"
    os.makedirs(os.path.dirname(log_name), exist_ok=True)

    start_time = datetime.datetime.now()
    log(f"🚀 开始执行脚本: {script_path} ({repo_name}:{branch})")

    # 发送开始执行的通知
    send_bark(BARK_TITLE, f"{repo_name}:{branch} 开始执行 🚀")

    # 等待 Gitea 写完仓库（防止推送延迟）
    time.sleep(3)

    # 自动检测并修复可疑仓库所有权
    repo_path = None
    try:
        with open(script_path, encoding="utf-8") as f:
            for line in f.read().splitlines():
                if "cd " in line and "/data/git/" in line:
                    repo_path = line.strip().split("cd ")[-1].strip('"\'')
                    break
    except Exception as e:
        log(f"⚠️ 读取脚本文件失败: {e}")
        send_bark(BARK_TITLE, f"{repo_name}:{branch} 读取脚本失败: {e}")
        return

    if repo_path and os.path.exists(repo_path):
        try:
            subprocess.run(
                ["git", "-C", repo_path, "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=True
            )
        except subprocess.CalledProcessError as e:
            if "dubious ownership" in str(e.stderr):
                log(f"⚠️ 修复仓库权限: {repo_path}")
                subprocess.run(["git", "config", "--global", "--add", "safe.directory", repo_path])

    try:
        result = subprocess.run(
            ["/bin/bash", script_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=1800
        )
        duration = (datetime.datetime.now() - start_time).seconds
        success = result.returncode == 0
        status = "✅ 成功" if success else "❌ 失败"

        with open(log_name, "a", encoding="utf-8") as f:
            f.write(
                f"\n\n[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {status} (耗时: {duration}s)\n"
                f"stdout:\n{result.stdout}\n\nstderr:\n{result.stderr}\n"
            )

        log(f"{status}: {repo_name}:{branch} ({script_path}) 用时 {duration}s")
        summary = result.stdout.strip()[-200:] or result.stderr.strip()[-200:]
        send_bark(BARK_TITLE, f"{repo_name}:{branch} {status} ⏱{duration}s\n{summary}")

    except subprocess.TimeoutExpired:
        duration = (datetime.datetime.now() - start_time).seconds
        log(f"⏰ 脚本超时: {script_path} (已运行{duration}s)")
        send_bark(BARK_TITLE, f"{repo_name}:{branch} 执行超时 ⏰ (已运行{duration}s)")
    except Exception as e:
        duration = (datetime.datetime.now() - start_time).seconds
        log(f"⚠️ 执行异常: {e} (已运行{duration}s)")
        send_bark(BARK_TITLE, f"{repo_name}:{branch} 异常: {e} (已运行{duration}s)")


# ======= Webhook 路由 =======
@app.route("/webhook", methods=["POST"])
def webhook():
    signature = request.headers.get("X-Gitea-Signature")
    body = request.get_data()

    # --- 签名验证 ---
    if SECRET and signature:
        mac = hmac.new(SECRET, msg=body, digestmod=hashlib.sha256).hexdigest()
        if not hmac.compare_digest(mac, signature):
            log("❌ 无效签名")
            return "Invalid signature", 403
    else:
        log("⚠️ 未提供签名，跳过验证")

    # --- 解析推送内容 ---
    data = request.get_json(force=True)
    repo_name = data.get("repository", {}).get("name", "")
    ref = data.get("ref", "")
    branch = ref.split("/")[-1] if ref else ""
    author = data.get("head_commit", {}).get("author", {}).get("name", "")
    if author != 'X':
        return "非 X 用户提交的，忽略", 200

    log(f"📦 收到推送: repo={repo_name}, branch={branch}")

    # --- 查找对应脚本 ---
    script_path = (
        config.get("repos", {})
        .get(repo_name, {})
        .get("branches", {})
        .get(branch, DEFAULT_SCRIPT)
    )

    if not script_path or not os.path.exists(script_path):
        log(f"⚠️ 未配置脚本: {repo_name}:{branch}")
        send_bark(BARK_TITLE, f"{repo_name}:{branch} 未配置脚本 ⚠️")
        return f"No script for {repo_name}:{branch}", 404

    # --- 异步执行脚本 ---
    thread = threading.Thread(
        target=execute_script,
        args=(script_path, repo_name, branch)
    )
    thread.start()
    
    # 管理线程引用
    global active_threads
    active_threads.add(thread)
    thread_cleanup()

    # 立即返回响应，不等待脚本执行完成
    return "OK", 200


# ======= 启动服务 =======
if __name__ == "__main__":
    host = config["server"]["host"]
    port = config["server"]["port"]
    log(f"✅ Webhook server started on {host}:{port}")
    app.run(host=host, port=port, threaded=True)
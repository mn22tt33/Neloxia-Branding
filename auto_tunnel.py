"""
auto_tunnel.py - Cloudflare Quick Tunnel (100% Free, Unlimited)
===============================================================
Starts a cloudflared quick tunnel, captures the URL,
updates all config files, commits & pushes to both repos automatically.

Usage: python auto_tunnel.py
"""

import subprocess
import re
import os
import sys
import time
import threading
import shutil

# ─── Config ───────────────────────────────────────────────────
BACKEND_PORT = 8700
QUIZORA_DIR = r"C:\Users\HOSSAM\Desktop\QUIZORA"
DEPLOY_DIR  = r"C:\Users\HOSSAM\Desktop\Qry33-deploy"
CLOUDFLARED = r"C:\Program Files (x86)\cloudflared\cloudflared.exe"

FILES_TO_UPDATE = [
    os.path.join(QUIZORA_DIR, "public", "config.js"),
    os.path.join(QUIZORA_DIR, "public", "index.html"),
    os.path.join(QUIZORA_DIR, "public", "login.html"),
]

CORS_FILE = os.path.join(QUIZORA_DIR, "backend", "server.py")

DEPLOY_FILES = [
    "public/config.js",
    "public/index.html",
    "public/login.html",
]

TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
ANY_TUNNEL_RE = re.compile(r'https://[a-z0-9-]+\.(?:ngrok-free\.dev|ngrok-free\.app|ngrok\.io|trycloudflare\.com)')


def find_current_tunnel(content):
    m = ANY_TUNNEL_RE.search(content)
    return m.group(0) if m else None


def update_files(new_url):
    """Replace old tunnel URL with new one in all frontend files."""
    with open(FILES_TO_UPDATE[0], "r", encoding="utf-8") as f:
        old_url = find_current_tunnel(f.read())

    if old_url == new_url:
        print("   -> Already using this URL, skipping.", flush=True)
        return False

    print(f"   Old: {old_url or 'none'}", flush=True)

    for fp in FILES_TO_UPDATE:
        with open(fp, "r", encoding="utf-8") as f:
            content = f.read()
        if old_url:
            content = content.replace(old_url, new_url)
        else:
            content = ANY_TUNNEL_RE.sub(new_url, content)
        with open(fp, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"   OK {os.path.basename(fp)}", flush=True)

    # Update CORS in server.py
    with open(CORS_FILE, "r", encoding="utf-8") as f:
        content = f.read()
    for m in ANY_TUNNEL_RE.findall(content):
        if m != new_url:
            content = content.replace(f'"{m}"', f'"{new_url}"')
    with open(CORS_FILE, "w", encoding="utf-8") as f:
        f.write(content)
    print("   OK server.py (CORS)", flush=True)
    return True


def sync_and_push(new_url):
    """Copy to deploy repo and git push both."""
    for rel in DEPLOY_FILES:
        src = os.path.join(QUIZORA_DIR, rel)
        dst = os.path.join(DEPLOY_DIR, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)

    slug = new_url.split("//")[1].split(".")[0][:20]
    msg = f"auto: tunnel -> {slug}"

    for repo in [QUIZORA_DIR, DEPLOY_DIR]:
        subprocess.run(["git", "add", "-A"], cwd=repo, capture_output=True, timeout=10)
        r = subprocess.run(["git", "commit", "-m", msg], cwd=repo, capture_output=True, text=True, timeout=10)
        if "nothing to commit" not in r.stdout:
            subprocess.run(["git", "push", "origin", "main"], cwd=repo, capture_output=True, timeout=30)
            print(f"   PUSHED {os.path.basename(repo)}", flush=True)


def apply_tunnel_url(new_url):
    print(f"\n{'='*50}", flush=True)
    print(f"  NEW TUNNEL: {new_url}", flush=True)
    print(f"{'='*50}", flush=True)

    if update_files(new_url):
        sync_and_push(new_url)
        print(f"\n  DONE! Workers will update in ~10s", flush=True)
        print(f"  https://quizora.movb.workers.dev/\n", flush=True)
    else:
        print("  No changes needed.\n", flush=True)


def main():
    print("=" * 50, flush=True)
    print("  QUIZORA Auto-Tunnel (Cloudflare - FREE)", flush=True)
    print("=" * 50, flush=True)

    # Kill existing tunnels
    for name in ["cloudflared", "ngrok"]:
        subprocess.run(["taskkill", "/F", "/IM", f"{name}.exe"],
                       capture_output=True, timeout=5)
    time.sleep(1)

    print(f"\n  Starting cloudflared on port {BACKEND_PORT}...\n", flush=True)

    # Start cloudflared - redirect stderr to a temp file so we can read URL
    log_file = os.path.join(QUIZORA_DIR, "tunnel.log")
    with open(log_file, "w") as lf:
        proc = subprocess.Popen(
            [CLOUDFLARED, "tunnel", "--url", f"http://localhost:{BACKEND_PORT}"],
            stdout=lf,
            stderr=subprocess.STDOUT,
        )

    # Wait for tunnel URL to appear in log
    tunnel_url = None
    for i in range(30):
        time.sleep(1)
        try:
            with open(log_file, "r") as f:
                content = f.read()
            m = TUNNEL_URL_RE.search(content)
            if m:
                tunnel_url = m.group(0)
                break
        except:
            pass
        if i % 5 == 4:
            print(f"  Waiting... ({i+1}s)", flush=True)

    if not tunnel_url:
        print("  FAILED to get tunnel URL!", flush=True)
        proc.terminate()
        sys.exit(1)

    # Apply URL updates in background
    apply_tunnel_url(tunnel_url)

    print(f"  Tunnel PID: {proc.pid}", flush=True)
    print(f"  Press Ctrl+C to stop\n", flush=True)

    # Keep running and tail the log
    try:
        last_pos = 0
        while proc.poll() is None:
            time.sleep(5)
            try:
                with open(log_file, "r") as f:
                    f.seek(last_pos)
                    new_data = f.read()
                    last_pos = f.tell()
                for line in new_data.strip().split("\n"):
                    if line and any(k in line.lower() for k in ["err", "warn", "disconnect", "reconnect"]):
                        print(f"  [cf] {line.strip()}", flush=True)
            except:
                pass
    except KeyboardInterrupt:
        print("\n  Stopping...", flush=True)
        proc.terminate()
        proc.wait(timeout=5)
        print("  Done.", flush=True)


if __name__ == "__main__":
    main()

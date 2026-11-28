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
import signal
import threading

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

# Regex to find tunnel URL in cloudflared output
TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")

# Regex patterns for replacement in source files
TUNNEL_PATTERNS = [
    # Matches any ngrok or trycloudflare tunnel URL in quotes
    re.compile(r'(https://[a-z0-9-]+\.(?:ngrok-free\.dev|ngrok-free\.app|ngrok\.io|trycloudflare\.com))'),
]


def find_current_tunnel(content):
    """Extract the current tunnel URL from file content."""
    for pat in TUNNEL_PATTERNS:
        m = pat.search(content)
        if m:
            return m.group(1)
    return None


def update_file(filepath, old_url, new_url):
    """Replace old tunnel URL with new one in a file."""
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
    if old_url and old_url in content:
        content = content.replace(old_url, new_url)
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"  ✔ Updated: {os.path.basename(filepath)}")
        return True
    elif new_url not in content:
        # Try to find any tunnel URL and replace it
        for pat in TUNNEL_PATTERNS:
            if pat.search(content):
                content = pat.sub(new_url, content)
                with open(filepath, "w", encoding="utf-8") as f:
                    f.write(content)
                print(f"  ✔ Updated (pattern): {os.path.basename(filepath)}")
                return True
    else:
        print(f"  → Already up-to-date: {os.path.basename(filepath)}")
    return False


def update_cors(filepath, new_url):
    """Update CORS_ALLOWED_ORIGINS in server.py."""
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()

    # Find and replace any old tunnel URL in CORS block
    changed = False
    for pat in TUNNEL_PATTERNS:
        matches = pat.findall(content)
        for m in matches:
            if m != new_url and ("ngrok" in m or "trycloudflare" in m):
                content = content.replace(f'"{m}"', f'"{new_url}"')
                changed = True

    if changed:
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"  ✔ Updated CORS: server.py")
    else:
        print(f"  → CORS already up-to-date")
    return changed


def copy_to_deploy():
    """Copy updated files to the deploy repo."""
    import shutil
    for rel_path in DEPLOY_FILES:
        src = os.path.join(QUIZORA_DIR, rel_path)
        dst = os.path.join(DEPLOY_DIR, rel_path)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    print("  ✔ Files copied to deploy repo")


def git_push(repo_dir, msg):
    """Add, commit, and push changes."""
    try:
        subprocess.run(["git", "add", "-A"], cwd=repo_dir, capture_output=True, timeout=10)
        result = subprocess.run(
            ["git", "commit", "-m", msg],
            cwd=repo_dir, capture_output=True, text=True, timeout=10
        )
        if "nothing to commit" in result.stdout:
            print(f"  → No changes: {os.path.basename(repo_dir)}")
            return
        subprocess.run(
            ["git", "push", "origin", "main"],
            cwd=repo_dir, capture_output=True, timeout=30
        )
        print(f"  ✔ Pushed: {os.path.basename(repo_dir)}")
    except Exception as e:
        print(f"  ✗ Git error ({os.path.basename(repo_dir)}): {e}")


def apply_tunnel_url(new_url):
    """Update all files with the new tunnel URL and push."""
    print(f"\n{'='*50}")
    print(f"🔗 New tunnel: {new_url}")
    print(f"{'='*50}")

    # 1. Find current URL from config.js
    with open(FILES_TO_UPDATE[0], "r", encoding="utf-8") as f:
        old_url = find_current_tunnel(f.read())
    print(f"   Old URL: {old_url or 'none'}")

    if old_url == new_url:
        print("   ✔ Already using this URL, skipping.")
        return

    # 2. Update frontend files
    print("\n📝 Updating files...")
    for fp in FILES_TO_UPDATE:
        update_file(fp, old_url, new_url)

    # 3. Update CORS
    update_cors(CORS_FILE, new_url)

    # 4. Copy to deploy repo
    print("\n📦 Syncing to deploy repo...")
    copy_to_deploy()

    # 5. Git push both repos
    print("\n🚀 Pushing to GitHub...")
    commit_msg = f"auto: tunnel URL → {new_url.split('//')[1].split('.')[0]}"
    git_push(QUIZORA_DIR, commit_msg)
    git_push(DEPLOY_DIR, commit_msg)

    print(f"\n✅ Done! Site will update on Cloudflare Workers in ~10s")
    print(f"   https://quizora.movb.workers.dev/")


def start_tunnel():
    """Start cloudflared quick tunnel and capture URL."""
    print("🚀 Starting cloudflared tunnel...")
    print(f"   Port: {BACKEND_PORT}")
    print(f"   Cloudflared: {CLOUDFLARED}\n")

    proc = subprocess.Popen(
        [CLOUDFLARED, "tunnel", "--url", f"http://localhost:{BACKEND_PORT}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    tunnel_url = None
    url_applied = False

    def read_output():
        nonlocal tunnel_url, url_applied
        for line in proc.stdout:
            line = line.strip()
            if line:
                # Check for tunnel URL
                m = TUNNEL_URL_RE.search(line)
                if m and not url_applied:
                    tunnel_url = m.group(0)
                    url_applied = True
                    # Apply in a separate thread to not block output reading
                    threading.Thread(target=apply_tunnel_url, args=(tunnel_url,), daemon=True).start()

                # Print cloudflared output (filtered)
                if any(k in line.lower() for k in ["err", "warn", "url", "connect", "register"]):
                    print(f"  [cf] {line}")

    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()

    # Wait for tunnel URL (max 30s)
    for i in range(30):
        if url_applied:
            break
        time.sleep(1)
        if i % 5 == 4:
            print(f"  ⏳ Waiting for tunnel URL... ({i+1}s)")

    if not url_applied:
        print("  ✗ Failed to get tunnel URL after 30s!")
        proc.terminate()
        return None, None

    return proc, tunnel_url


def main():
    print("=" * 50)
    print("  QUIZORA Auto-Tunnel (Cloudflare - 100% Free)")
    print("=" * 50)

    # Kill any existing cloudflared/ngrok
    for proc_name in ["cloudflared", "ngrok"]:
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", f"{proc_name}.exe"],
                capture_output=True, timeout=5
            )
        except:
            pass

    time.sleep(1)

    proc, url = start_tunnel()
    if not proc:
        sys.exit(1)

    print(f"\n{'='*50}")
    print(f"  ✅ Tunnel active: {url}")
    print(f"  Press Ctrl+C to stop")
    print(f"{'='*50}\n")

    try:
        proc.wait()
    except KeyboardInterrupt:
        print("\n⏹ Stopping tunnel...")
        proc.terminate()
        proc.wait(timeout=5)
        print("Done.")


if __name__ == "__main__":
    main()

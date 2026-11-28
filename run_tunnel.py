import subprocess, sys, time, os

TOKEN = "eyJhIjoiNGVmZTRjODg2YzhiYThiNmYxMDkzOWU0ZTJhNmEzMjkiLCJ0IjoiMmM1M2UyZjYtZTVjMS00ODZiLTg3MmEtNWYzOGE1MmFiOWY5IiwicyI6Ik1qUXdaV0UxWmpBdE16YzBOaTAwTm1NNUxXSTBaV1F0WlRWaU9XUmpPV0pqWXpRMCJ9"
CF_EXE = r"C:\Program Files (x86)\cloudflared\cloudflared.exe"
if not os.path.exists(CF_EXE):
    CF_EXE = "cloudflared"

log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tunnel.log")

while True:
    try:
        with open(log_path, "a", encoding="utf-8") as log_file:
            log_file.write(f"\n--- Cloudflare Tunnel started with HTTP/2 at {time.ctime()} ---\n")
            proc = subprocess.Popen(
                [CF_EXE, "tunnel", "run", "--protocol", "http2", "--token", TOKEN],
                stdout=log_file,
                stderr=subprocess.STDOUT
            )
            proc.wait()
    except Exception as e:
        try:
            with open(log_path, "a", encoding="utf-8") as log_file:
                log_file.write(f"Error: {e}\n")
        except:
            pass
    time.sleep(2)

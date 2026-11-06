"""python -m imedrecon.app [--port 8765] [--workdir artifacts/app] [--no-demo] [--demo-mode auto|real|replay]

Starts the local review application (http://127.0.0.1:PORT) with the demonstration case preloaded."""
import argparse
import os
import sys
import threading
import webbrowser

from .server import App, serve


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m imedrecon.app")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--workdir", default="artifacts/app")
    ap.add_argument("--no-demo", action="store_true", help="start with an empty case instead of the preloaded demonstration")
    ap.add_argument("--demo-mode", default="auto", choices=("auto", "real", "replay"), help="real = OCR/ASR engines on synthetic files; replay = recognised text only; auto = real when available")
    ap.add_argument("--whisper-model", default="small")
    ap.add_argument("--open", action="store_true", help="open the browser")
    a = ap.parse_args(argv)
    os.makedirs(a.workdir, exist_ok=True)
    app = App(a.workdir, demo_mode=a.demo_mode, whisper_model=a.whisper_model)
    httpd = serve(app, "127.0.0.1", a.port)
    url = "http://127.0.0.1:%d/" % a.port
    if not a.no_demo:
        app.start_demo()
    print("ClinixMR review application (research prototype, not for clinical use)")
    print("  %s%s" % (url, "   - demonstration case loading in the background (real engines take about 30-60 s)" if not a.no_demo else ""))
    print("  Ctrl+C to stop")
    if a.open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

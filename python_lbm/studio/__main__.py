"""Launch via python -m python_lbm.studio."""
import argparse
import json
import webbrowser
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from .engine import DEFAULTS
from .server import Runs, create_server


def existing_url(runs, port):
    client = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        client.request("GET", "/api/instance")
        response = client.getresponse()
        if response.status == 200 and json.loads(response.read(4096)) == {
            "app": "python-lbm.studio", "root": str(runs.root),
            "watch": str(runs.watch) if runs.watch else None,
        }:
            return f"http://127.0.0.1:{port}/"
    except (OSError, ValueError, HTTPException):
        pass
    finally:
        client.close()
    return None


def main(argv=None, default_open=False):
    parser = argparse.ArgumentParser(description="python-lbm 模拟控制台")
    parser.add_argument("--root", type=Path, default=Path("studio-runs"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--watch", type=Path, help="只读监视外部 integration 目录")
    parser.add_argument("--example", action="store_true", help="首次启动时生成示例")
    parser.add_argument("--open", dest="open", action="store_true", default=default_open, help="打开浏览器")
    parser.add_argument("--no-open", dest="open", action="store_false", help="启动但不自动打开浏览器")
    args = parser.parse_args(argv)
    runs = Runs(args.root, args.watch.resolve() if args.watch else None)
    try:
        instance = create_server(runs, args.port)
    except OSError:
        url = existing_url(runs, args.port) if args.open else None
        if not url:
            raise
        webbrowser.open(url)
        return
    with instance as server:
        if args.example and not runs.ids():
            runs.launch(DEFAULTS, example=True)
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"python-lbm   {url}   |   Ctrl+C 关闭控制台", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

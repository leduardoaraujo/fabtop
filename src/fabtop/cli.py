"""Command line entry point: wires collectors (real or demo) to the live screen."""

from __future__ import annotations

import argparse
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from rich.console import Console
from rich.live import Live

from fabtop import __version__
from fabtop.model import State, short_err
from fabtop.ui import render


def loop(name: str, every: float, fn, state: State, stop: threading.Event) -> None:
    """Call fn every `every` seconds until stopped; errors go to the header instead of crashing."""
    from fabtop.fabric import RateLimited

    while not stop.is_set():
        wait = every
        try:
            fn()
        except RateLimited as e:
            state.put(name, None, f"rate limited, retry in {e.retry_after:.0f}s")
            wait = max(every, e.retry_after)
        except Exception as e:  # noqa: BLE001 - keep the screen alive, show the error
            state.put(name, None, short_err(e))
        stop.wait(wait)


def key_pressed() -> str | None:
    if sys.platform == "win32":
        import msvcrt

        if msvcrt.kbhit():
            return msvcrt.getwch()
        return None
    import select

    if select.select([sys.stdin], [], [], 0)[0]:
        return sys.stdin.read(1)
    return None


def build_tasks(args: argparse.Namespace, state: State, console: Console) -> dict:
    if args.demo:
        from fabtop.demo import Demo

        return Demo(state, seed=args.seed).tasks()

    from fabtop import collectors
    from fabtop.fabric import Auth, Fabric

    auth = Auth()
    fab = Fabric(auth)
    with console.status("Reading capacities and workspaces…"):
        state.user = auth.user()
        collectors.discover(fab, state, args.workspace)
    return collectors.tasks(auth, fab, state)


def snapshot(args: argparse.Namespace, state: State, tasks: dict, console: Console) -> None:
    """--once: run every collector one time in parallel and print one frame."""
    def timed(item):
        name, (_, fn) = item
        t0 = time.time()
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            state.put(name, None, short_err(e))
        return name, time.time() - t0

    with console.status("Collecting…"), ThreadPoolExecutor(4) as pool:
        took = list(pool.map(timed, [kv for kv in tasks.items() if kv[0] != "items"]))
    console.print(render(state, console), height=console.size.height)
    if args.svg:
        console.save_svg(args.svg, title=f"fabtop {__version__}")
        print(f"SVG saved to {args.svg}")
    elif not args.demo:
        console.print("[dim]collect time: " + "  ".join(f"{n} {s:.1f}s" for n, s in took) + "[/]")


def live(state: State, tasks: dict, console: Console) -> None:
    stop = threading.Event()
    for name, (every, fn) in tasks.items():
        first_wait = every if name == "items" else 0
        threading.Thread(target=lambda n=name, e=every, f=fn, w=first_wait: (stop.wait(w), loop(n, e, f, state, stop)),
                         daemon=True).start()
    try:
        with Live(render(state, console), console=console, screen=True, refresh_per_second=4) as screen:
            while True:
                k = (key_pressed() or "").lower()
                if k == "q":
                    break
                if k == "l":
                    state.hist_mode = "slow" if state.hist_mode == "recent" else "recent"
                if k == "g":
                    state.show_graphs = not state.show_graphs
                screen.update(render(state, console))
                time.sleep(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="fabtop", description="btop-style live view of a Microsoft Fabric capacity.")
    ap.add_argument("-w", "--workspace", action="append", default=[],
                    help="only workspaces whose name contains this text (repeatable)")
    ap.add_argument("--once", action="store_true", help="collect once, print one frame and exit")
    ap.add_argument("--demo", action="store_true", help="synthetic data, no Fabric access needed")
    ap.add_argument("--seed", type=int, default=7, help="random seed for --demo")
    ap.add_argument("--svg", metavar="PATH", help="with --once: also save the frame as an SVG image")
    ap.add_argument("--size", metavar="WxH", help="with --once: render at this terminal size, e.g. 200x50")
    ap.add_argument("--version", action="version", version=f"fabtop {__version__}")
    args = ap.parse_args(argv)

    # Braille and block characters crash on non-UTF-8 output (e.g. cmd.exe with cp1252, redirected)
    if (sys.stdout.encoding or "").lower().replace("-", "") != "utf8" and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    console_kwargs = {}
    if args.size:
        w, h = (int(x) for x in args.size.lower().split("x"))
        console_kwargs = {"width": w, "height": h}
    console = Console(record=bool(args.svg), **console_kwargs)

    state = State()
    tasks = build_tasks(args, state, console)
    if not args.demo and not state.workspaces:
        console.print("[red]No workspace found on a Fabric (F SKU) capacity.[/]")
        return
    if args.once or args.svg:
        snapshot(args, state, tasks, console)
    else:
        live(state, tasks, console)


if __name__ == "__main__":
    main()

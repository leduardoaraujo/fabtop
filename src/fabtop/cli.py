"""Command line entry point: sign-in and profile commands, and the live screen."""

from __future__ import annotations

import argparse
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from rich.console import Console
from rich.live import Live

from fabtop import __version__, keys, svg
from fabtop.app import App, Session
from fabtop.config import STYLES, Config, Profile
from fabtop.model import short_err

DEMO_TENANTS = ["Contoso", "Fabrikam", "Northwind", "Tailspin", "Woodgrove"]  # Microsoft's fictional companies


def run_login(console: Console, device_code: bool, tenant: str | None, account: str | None = None) -> bool:
    from fabtop.fabric import login

    try:
        user = login(device_code=device_code, tenant=tenant, account=account, default=account is None)
    except Exception as e:  # noqa: BLE001 - show why sign-in failed, without a traceback
        console.print(f"[red]Sign-in failed:[/] {short_err(e)}")
        if not device_code:
            console.print("Without a browser on this machine, use: [bold]fabtop login --device-code[/]")
        return False
    console.print(f"Signed in as [bold]{user}[/].")
    return True


def account_command(argv: list[str]) -> None:
    """fabtop login / fabtop logout."""
    ap = argparse.ArgumentParser(prog=f"fabtop {argv[0]}")
    if argv[0] == "login":
        ap.description = ("Sign in to Microsoft. fabtop remembers the account, so this is needed only once. "
                          "Sign in once per account to watch several.")
        ap.add_argument("--account", metavar="EMAIL",
                        help="another account, for a profile; the default account stays as it is")
        ap.add_argument("--device-code", action="store_true",
                        help="sign in with a code on another device (no browser on this machine, SSH)")
        ap.add_argument("--tenant", help="directory (tenant) ID or domain, e.g. for a guest account")
    else:
        ap.description = "Forget a saved account."
        ap.add_argument("--account", metavar="EMAIL", help="the account to forget (default: the default account)")
    args = ap.parse_args(argv[1:])
    console = Console()
    if argv[0] == "login":
        sys.exit(0 if run_login(console, args.device_code, args.tenant, args.account) else 1)

    from fabtop.fabric import logout

    console.print("Signed out." if logout(args.account) else "No saved login. (An az login is left as it is.)")


def profile_command(argv: list[str]) -> None:
    """fabtop profile list / add / remove."""
    ap = argparse.ArgumentParser(prog="fabtop profile",
                                 description="Fabrics to watch at the same time: other accounts or capacities.")
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="show the profiles and the signed-in accounts")
    add = sub.add_parser("add", help="add or replace a profile")
    add.add_argument("name")
    add.add_argument("--account", metavar="EMAIL", help="account to use (sign in first: fabtop login --account EMAIL)")
    add.add_argument("--tenant", help="directory (tenant) ID or domain")
    add.add_argument("-c", "--capacity", action="append", default=[], help="capacity name contains (repeatable)")
    add.add_argument("-w", "--workspace", action="append", default=[], help="workspace name contains (repeatable)")
    rm = sub.add_parser("remove", help="remove a profile")
    rm.add_argument("name")
    args = ap.parse_args(argv)

    from fabtop.fabric import accounts

    cfg = Config.load()
    console = Console(highlight=False)
    if args.action == "list":
        if not cfg.profiles:
            console.print("No profiles: fabtop watches the default account. Add one with [bold]fabtop profile add[/].")
        for p in cfg.profiles:
            console.print(f"[bold]{p.name}[/]  {p.describe()}")
        saved = accounts()
        console.print("\nSigned-in accounts: " + (", ".join(saved) if saved else "none (fabtop login)"))
        return
    if args.action == "remove":
        before = len(cfg.profiles)
        cfg.profiles = [p for p in cfg.profiles if p.name.lower() != args.name.lower()]
        cfg.save()
        console.print("Removed." if len(cfg.profiles) < before else f"No profile named {args.name}.")
        return
    profile = Profile(args.name, args.account, args.tenant, args.capacity, args.workspace)
    cfg.profiles = [p for p in cfg.profiles if p.name.lower() != args.name.lower()] + [profile]
    cfg.save()
    console.print(f"Saved [bold]{profile.name}[/]: {profile.describe()}")
    if args.account and args.account.lower() not in [a.lower() for a in accounts()]:
        console.print(f"Now sign in to that account: [bold]fabtop login --account {args.account}[/]")


def build_sessions(args: argparse.Namespace, cfg: Config, console: Console) -> list[Session] | None:
    if args.demo:
        names = DEMO_TENANTS[:max(1, min(args.demo, len(DEMO_TENANTS)))]
        return [Session(name, cfg, demo_seed=args.seed + i) for i, name in enumerate(names)]

    profiles = cfg.profiles
    if args.profile:
        wanted = [cfg.profile(n) for n in args.profile]
        missing = [n for n, p in zip(args.profile, wanted, strict=True) if p is None]
        if missing:
            console.print(f"[red]No profile named {', '.join(missing)}.[/] See: fabtop profile list")
            return None
        profiles = wanted
    if profiles:
        return [Session(p.name, cfg, profile=p) for p in profiles]

    # no profiles: the default account, signing in now if needed
    from fabtop.fabric import NotSignedIn, sign_in

    try:
        auth = sign_in()
    except NotSignedIn:
        console.print("Not signed in to Microsoft yet. Opening the browser to sign in…")
        if not run_login(console, device_code=False, tenant=None):
            return None
        auth = sign_in()
    return [Session("default", cfg, workspaces=args.workspace, auth=auth)]


def snapshot(args: argparse.Namespace, app: App, console: Console) -> None:
    """--once: connect, run every collector one time in parallel and print one frame."""
    def collect(session: Session) -> list[tuple[str, float]]:
        if not session.connect():
            return []
        took = []
        for name, (_, fn) in session.tasks.items():
            if name == "items":
                continue
            t0 = time.time()
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                session.state.put(name, None, short_err(e))
            took.append((name, time.time() - t0))
        return took

    with console.status("Collecting…"), ThreadPoolExecutor(4) as pool:
        took = list(pool.map(collect, app.sessions))
    if args.svg:
        light = app.cfg.theme == "light"
        image = svg.export(console, app.render(console), console.size.width, console.size.height,
                           bg="#ffffff" if light else "#0f1117", fg="#262626" if light else "#c9d1d9",
                           title=f"fabtop {__version__}")
        with open(args.svg, "w", encoding="utf-8") as f:
            f.write(image)
        print(f"SVG saved to {args.svg}")
        return
    console.print(app.render(console), height=console.size.height)
    if not args.demo:
        times = "  ".join(f"{n} {s:.1f}s" for found in took for n, s in found)
        console.print(f"[dim]collect time: {times}[/]")


def live(app: App, console: Console) -> None:
    stop = threading.Event()
    for s in app.sessions:
        s.start(stop)
    try:
        with keys.Terminal() as terminal, Live(app.render(console), console=console, screen=True,
                                               auto_refresh=False) as screen:
            last = 0.0
            while True:
                terminal.mouse(app.cfg.mouse)  # the menu can turn it on or off
                events = terminal.read()
                for event in events:
                    keep = app.click(event, console) if isinstance(event, keys.Mouse) else app.handle(event)
                    if not keep:
                        return
                app.tick()
                if events or time.monotonic() - last >= 0.25:
                    screen.update(app.render(console), refresh=True)
                    last = time.monotonic()
                time.sleep(0.03)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("login", "logout"):
        account_command(argv)
        return
    if argv and argv[0] == "profile":
        profile_command(argv[1:])
        return

    ap = argparse.ArgumentParser(
        prog="fabtop", description="btop-style live view of a Microsoft Fabric capacity.",
        epilog="Commands: fabtop login | logout | profile (list, add, remove). "
               "Press m in the screen for the settings menu.")
    ap.add_argument("-w", "--workspace", action="append", default=[],
                    help="only workspaces whose name contains this text (repeatable)")
    ap.add_argument("-p", "--profile", action="append", default=[],
                    help="only this profile (repeatable); default: every profile")
    ap.add_argument("--once", action="store_true", help="collect once, print one frame and exit")
    ap.add_argument("--demo", type=int, nargs="?", const=1, default=0, metavar="N",
                    help="synthetic data, no Fabric access needed; N fake fabrics (default 1)")
    ap.add_argument("--seed", type=int, default=7, help="random seed for --demo")
    ap.add_argument("--theme", help="color theme for this run (saved themes: menu, key m)")
    ap.add_argument("--style", choices=STYLES, help="classic or minimal look for this run (saved: menu, key m)")
    ap.add_argument("--svg", metavar="PATH", help="with --once: also save the frame as an SVG image")
    ap.add_argument("--size", metavar="WxH", help="with --once: render at this terminal size, e.g. 200x50")
    ap.add_argument("--version", action="store_true", help="show the version and exit")
    args = ap.parse_args(argv)
    if args.version:
        from fabtop.logo import logo

        console = Console(highlight=False)
        console.print(logo())
        console.print(f"fabtop {__version__}")
        return

    # Braille and block characters crash on non-UTF-8 output (e.g. cmd.exe with cp1252, redirected)
    if (sys.stdout.encoding or "").lower().replace("-", "") != "utf8" and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    console_kwargs = {}
    if args.size:
        w, h = (int(x) for x in args.size.lower().split("x"))
        console_kwargs = {"width": w, "height": h}
    console = Console(**console_kwargs)

    cfg = Config.load()
    save = cfg.save
    if args.demo or args.theme or args.style:
        save = lambda: None  # noqa: E731 - a demo or a one-off look must not overwrite the saved settings
    if args.theme:
        cfg.theme = args.theme
    if args.style:
        cfg.style = args.style
    sessions = build_sessions(args, cfg, console)
    if not sessions:
        sys.exit(1)
    app = App(sessions, cfg, save)
    if args.once or args.svg:
        snapshot(args, app, console)
    else:
        live(app, console)


if __name__ == "__main__":
    main()

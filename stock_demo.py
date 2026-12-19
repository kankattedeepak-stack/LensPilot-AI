"""Run an isolated, simulated loss of local stock from a VS Code terminal."""
from __future__ import annotations

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import time
import webbrowser

from eyewear.simulate import DEMO_TIME
from eyewear.store import Store
from server import StoreServer

ROOT = Path(__file__).resolve().parent


def publish(stock: Path, routes: Path, quantity: int, stamp: int) -> None:
    """Publish complete file snapshots only inside the private demo directory."""
    files = {
        stock: ("product_id,node,qty,asof\n"
                f"NEW-A,BLR-LOCAL,{quantity},{stamp}\n"
                f"NEW-A,WH-FRESH,3,{stamp}\n"),
        routes: ("node,city,days,fee_paise,asof\n"
                 f"BLR-LOCAL,bengaluru,1,4900,{stamp}\n"
                 f"WH-FRESH,bengaluru,4,0,{stamp}\n"),
    }
    for path, content in files.items():
        draft = path.with_suffix(".tmp")
        draft.write_text(content, encoding="ascii")
        draft.replace(path)


def session(server: StoreServer, stock: Path, routes: Path, previous: int, launch: bool):
    url = f"http://127.0.0.1:{server.server_port}/"
    print("SIMULATION ONLY. Temporary stock and delivery files. No real orders.")
    print("Open", url, flush=True)
    print("1. In chat, type the following request.")
    print("Gunmetal aviator eyeglasses to Bengaluru within 2 days up to Rs 849")
    print("2. Select Use my lenses, Use saved fit, then Choose #1.")
    print("3. Before adding the quoted pair, return to this terminal and press Enter.")
    print("4. Click Add to cart in the browser. Review the five-day alternative.")
    print("5. Approve the change only if acceptable, then add the fresh quote.")
    print("The files expire after five minutes. Use r to refresh, then request a new quote.")
    if launch:
        webbrowser.open(url)

    quantity = 1
    store = server.store
    while True:
        action = input("Enter or 0 = sell local unit, 1 = restore, r = refresh, q = quit > ").strip().lower()
        if action == "q":
            return
        if action not in {"", "0", "1", "r"}:
            print("Use Enter, 0, 1, r or q.")
            continue
        if action != "r":
            quantity = int(action == "1")
        # Add a second per publication even when two changes are entered
        # immediately. Never publish a timestamp ahead of the store clock.
        stamp = max(previous+1, int(store.now().timestamp())-2)
        while stamp > int(store.now().timestamp()):
            time.sleep(0.05)
        with store.lock:
            publish(stock, routes, quantity, stamp)
        previous = stamp
        print(f"Simulated CSV published. BLR-LOCAL quantity {quantity}. WH-FRESH quantity 3.")
        print("The next store request reads the update. Existing holds stay in place.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open", action="store_true", help="Open the local demo in your default browser.")
    parser.add_argument("--port", type=int, default=8001, help="Local port, default 8001.")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Use a port between 0 and 65535.")
    try:
        with TemporaryDirectory(prefix="eyewear-demo-") as tmp:
            stock, routes = Path(tmp)/"stock.csv", Path(tmp)/"routes.csv"
            first = int(DEMO_TIME.timestamp())-5
            publish(stock, routes, 1, first)
            store = Store(catalog=ROOT/"examples"/"fresh_catalog.csv", stock_path=stock,
                          routes_path=routes, base_time=DEMO_TIME)
            with StoreServer(args.port, store=store) as server:
                worker = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
                worker.start()
                try:
                    session(server, stock, routes, first, args.open)
                finally:
                    server.shutdown()
                    worker.join()
    except (KeyboardInterrupt, EOFError):
        print("\nDemo stopped.")
    except (OSError, ValueError) as error:
        parser.error(f"Cannot launch or update this simulation ({error}). Check the dataset and --port.")


if __name__ == "__main__":
    main()

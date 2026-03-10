import json
import os

BASE_DIR = os.path.dirname(__file__)
BOOK_FILE = os.path.join(BASE_DIR, "paper_book.json")


def main():
    if not os.path.exists(BOOK_FILE):
        print("No paper book yet.")
        return
    b = json.load(open(BOOK_FILE, "r", encoding="utf-8"))
    closed = [t for t in b.get("trades", []) if t.get("status", "").startswith("closed_")]
    wins = [t for t in closed if t.get("pnl", 0) > 0]
    cap0 = b.get("capital_start", 100000.0)
    pnl = b.get("realized_pnl", 0.0)
    cap = cap0 + pnl
    wr = (len(wins) / len(closed) * 100.0) if closed else 0.0
    print(f"capital_start={cap0}")
    print(f"capital_now={cap}")
    print(f"realized_pnl={pnl}")
    print(f"closed={len(closed)} win_rate={wr:.1f}%")


if __name__ == '__main__':
    main()

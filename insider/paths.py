from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SEC_RAW = DATA / "sec_raw"
PRICES = DATA / "prices"
DERIVED = DATA / "derived"
RESULTS = ROOT / "results"
ALPACA_KEY = Path("D:/nt_logs/alpaca_key.txt")
SEC_UA = "InsiderResearch research@example.org"

for p in (DATA, SEC_RAW, PRICES, DERIVED, RESULTS):
    p.mkdir(parents=True, exist_ok=True)

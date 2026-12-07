"""Blackjack Basic Strategy Berater - Schritt 1 (nur Strategie, noch keine Einsatzplanung).

Regeln (Standard): mehrere Decks, Dealer bleibt bei Soft 17 stehen, Blackjack zahlt 3:2.
Einstellbar in der Seitenleiste: Double nach Split (DAS), Surrender.
"""
import re

# ---------------------------------------------------------------- Eingabe

CARD_PATTERN = r"(?:10|[2-9]|[akqjt]|[AKQJT])"
PLAYER_RE = re.compile(r"(?:%s[\s,;+]*)+" % CARD_PATTERN)
SPLIT_RE = re.compile(r"\s*(?:vs\.?|gegen|/)\s*", re.I)
FIND_RE = re.compile(r"10|[2-9]|[akqjtAKQJT]")


def card_value(tok):
    t = tok.upper()
    if t == "A":
        return 11
    if t in ("K", "Q", "J", "T", "10"):
        return 10
    return int(t)


def parse_input(text):
    """'A7 vs 6' -> ([11, 7], 6). Wirft ValueError bei ungueltiger Eingabe."""
    s = text.strip()
    parts = SPLIT_RE.split(s, maxsplit=1)
    if len(parts) != 2:
        raise ValueError("Bitte im Format 'A7 vs 6' eingeben.")
    left, right = parts[0].strip(), parts[1].strip()
    if not PLAYER_RE.fullmatch(left):
        raise ValueError("Deine Karten konnte ich nicht lesen (erlaubt: 2-10, J, Q, K, A).")
    if not re.fullmatch(CARD_PATTERN, right):
        raise ValueError("Die Dealer-Karte muss genau eine Karte sein (z. B. 6, 10, A).")
    cards = [card_value(t) for t in FIND_RE.findall(left)]
    if len(cards) < 2:
        raise ValueError("Bitte mindestens 2 eigene Karten eingeben.")
    return cards, card_value(right)


# ---------------------------------------------------------------- Strategie

def hand_value(cards):
    total = sum(cards)
    aces = cards.count(11)
    while total > 21 and aces:
        total -= 10
        aces -= 1
    return total, aces > 0  # (Summe, ist_soft)


def should_split(v, d, das):
    if v in (11, 8):
        return True
    if v in (10, 5):
        return False
    if v == 9:
        return d in (2, 3, 4, 5, 6, 8, 9)
    if v == 7:
        return 2 <= d <= 7
    if v == 6:
        return (2 <= d <= 6) if das else (3 <= d <= 6)
    if v == 4:
        return das and d in (5, 6)
    if v in (2, 3):
        return (2 <= d <= 7) if das else (4 <= d <= 7)
    return False


def hard_advice(t, d, surrender):
    """Gibt (aktion, fallback) zurueck."""
    if t >= 17:
        return "STAND", None
    if t >= 13:
        if surrender and ((t == 16 and d in (9, 10, 11)) or (t == 15 and d == 10)):
            return "SURRENDER", "HIT"
        return ("STAND", None) if d <= 6 else ("HIT", None)
    if t == 12:
        return ("STAND", None) if 4 <= d <= 6 else ("HIT", None)
    if t == 11:
        return ("DOUBLE", "HIT") if d <= 10 else ("HIT", None)
    if t == 10:
        return ("DOUBLE", "HIT") if d <= 9 else ("HIT", None)
    if t == 9:
        return ("DOUBLE", "HIT") if 3 <= d <= 6 else ("HIT", None)
    return "HIT", None


def soft_advice(t, d):
    """t = Soft-Summe (13 = A+2 ... 21)."""
    if t >= 19:
        return "STAND", None
    if t == 18:  # A7
        if 3 <= d <= 6:
            return "DOUBLE", "STAND"
        if d in (2, 7, 8):
            return "STAND", None
        return "HIT", None
    if t == 17:  # A6
        return ("DOUBLE", "HIT") if 3 <= d <= 6 else ("HIT", None)
    if t in (15, 16):  # A4, A5
        return ("DOUBLE", "HIT") if 4 <= d <= 6 else ("HIT", None)
    return ("DOUBLE", "HIT") if 5 <= d <= 6 else ("HIT", None)  # A2, A3


def advise(cards, dealer, das=True, surrender=False):
    """Hauptfunktion. Gibt dict mit action, fallback, info zurueck."""
    total, soft = hand_value(cards)
    two = len(cards) == 2

    if total > 21:
        return {"action": "BUST", "fallback": None, "info": f"{total} - ueberkauft."}
    if two and total == 21:
        return {"action": "BLACKJACK", "fallback": None,
                "info": "Blackjack! Auszahlung 3:2. Insurance: Nein."}
    if total == 21:
        return {"action": "STAND", "fallback": None, "info": "21 - stehen bleiben."}

    if two and cards[0] == cards[1] and should_split(cards[0], dealer, das):
        return {"action": "SPLIT", "fallback": None,
                "info": "Paar teilen laut Basic Strategy."}

    if soft:
        action, fb = soft_advice(total, dealer)
        kind = f"Soft {total}"
    else:
        action, fb = hard_advice(total, dealer, surrender and two)
        kind = f"Hard {total}"

    # Double nur mit den ersten zwei Karten
    if action == "DOUBLE" and not two:
        action, fb = fb, None
    if action == "SURRENDER" and not two:
        action, fb = fb, None

    return {"action": action, "fallback": fb, "info": kind}


# ---------------------------------------------------------------- Oberflaeche

LABELS = {
    "HIT": ("HIT - Karte nehmen", "#d9534f"),
    "STAND": ("STAND - stehen bleiben", "#2e8b57"),
    "DOUBLE": ("DOUBLE - verdoppeln", "#e08a00"),
    "SPLIT": ("SPLIT - teilen", "#1f77b4"),
    "SURRENDER": ("SURRENDER - aufgeben", "#7a7a7a"),
    "BLACKJACK": ("BLACKJACK!", "#2e8b57"),
    "BUST": ("BUST - ueberkauft", "#7a7a7a"),
}
FALLBACK_TEXT = {"HIT": "Hit", "STAND": "Stand"}


def main():
    import streamlit as st

    st.set_page_config(page_title="Blackjack Basic Strategy", page_icon="🃏")
    st.title("🃏 Blackjack Basic Strategy")
    st.caption("Eingabe: deine Karten, dann 'vs', dann die Dealer-Karte. "
               "Beispiele: A7 vs 6  |  10 6 vs 9  |  88 vs A  |  A,2,4 vs 5")

    with st.sidebar:
        st.header("Tisch-Regeln")
        st.write("Fest: Dealer bleibt bei Soft 17 stehen, Blackjack 3:2, mehrere Decks.")
        das = st.checkbox("Double nach Split erlaubt (DAS)", value=True)
        surrender = st.checkbox("Surrender erlaubt", value=False)

    text = st.text_input("Hand", placeholder="A7 vs 6")
    if not text.strip():
        st.info("Gib deine Hand ein und druecke Enter.")
        return

    try:
        cards, dealer = parse_input(text)
    except ValueError as e:
        st.error(str(e))
        return

    result = advise(cards, dealer, das=das, surrender=surrender)
    label, color = LABELS[result["action"]]
    total, soft = hand_value(cards)
    shown = "A" if dealer == 11 else str(dealer)

    st.markdown(
        f"<div style='background:{color};color:white;padding:24px;border-radius:12px;"
        f"text-align:center;font-size:2rem;font-weight:700'>{label}</div>",
        unsafe_allow_html=True,
    )
    if result["fallback"]:
        st.write(f"Falls das nicht erlaubt ist: **{FALLBACK_TEXT.get(result['fallback'], result['fallback'])}**")
    st.write(f"Deine Hand: **{total}**{' (soft)' if soft else ''}  |  Dealer: **{shown}**  |  {result['info']}")
    st.caption("Insurance und Side Bets: immer Nein.")


if __name__ == "__main__":
    main()

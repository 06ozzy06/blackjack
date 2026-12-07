"""Blackjack Berater: Basic Strategy per Klick + Einsatzplanung (Labouchere-Boxen).

Regeln (fest): mehrere Decks, Dealer bleibt bei Soft 17 stehen, Blackjack zahlt 3:2.
Einstellbar in der Seitenleiste: Double nach Split (DAS), Surrender, Startbetrag, Start-Boxen, Limits.
Spielstand: wird automatisch in der Adresszeile gespeichert (Seite neu laden ist ok) und kann als Datei gesichert werden.
"""
import base64
import hmac
import json
import re
import zlib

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
    """Gibt (aktion, fallback) zurück."""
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


def advise(cards, dealer, das=True, surrender=False, no_peek_ten=False):
    """Hauptfunktion. Gibt dict mit action, fallback, info zurück.

    no_peek_ten=True: Der Dealer prüft bei einer 10 NICHT auf Blackjack (bei Ass schon). Dann verlierst du
    Double/Split-Einsätze an ein spätes Dealer-Blackjack: 11 gegen 10 wird gehittet, 8-8 gegen 10 nicht geteilt.
    """
    total, soft = hand_value(cards)
    two = len(cards) == 2

    if total > 21:
        return {"action": "BUST", "fallback": None, "info": f"{total} - überkauft."}
    if two and total == 21:
        return {"action": "BLACKJACK", "fallback": None,
                "info": "Blackjack! Auszahlung 3:2. Insurance: Nein."}
    if total == 21:
        return {"action": "STAND", "fallback": None, "info": "21 - stehen bleiben."}

    skip_split = no_peek_ten and dealer == 10 and cards[0] == 8
    if two and cards[0] == cards[1] and not skip_split and should_split(cards[0], dealer, das):
        return {"action": "SPLIT", "fallback": None,
                "info": "Paar teilen laut Basic Strategy."}

    if soft:
        action, fb = soft_advice(total, dealer)
        kind = f"Soft {total}"
    else:
        action, fb = hard_advice(total, dealer, surrender and two)
        kind = f"Hard {total}"

    # Dealer prueft bei 10 nicht auf Blackjack: kein Double auf 11, kein Split von 8-8
    if no_peek_ten and dealer == 10:
        if not soft and total == 11:
            action, fb = "HIT", None
            kind += " - kein Double, weil der Dealer bei 10 nicht auf Blackjack prüft"
        elif two and cards[0] == cards[1] == 8:
            kind += " - kein Split, weil der Dealer bei 10 nicht auf Blackjack prüft"

    # Double/Surrender nur mit den ersten zwei Karten
    if action == "DOUBLE" and not two:
        action, fb = fb, None
    if action == "SURRENDER" and not two:
        action, fb = fb, None

    return {"action": action, "fallback": fb, "info": kind}


# ---------------------------------------------------------------- Einsatz (Labouchere-Boxen)
#
# Grundidee: Die Summe aller Boxen ist der Gewinn, den du noch holen willst.
# Einsatz = erste + letzte Box. Nach jeder Hand wird der Nettogewinn/-verlust (net) so verbucht:
#   net >= Einsatz   -> Hand gewonnen: erste und letzte Box streichen, Mehrgewinn (net - Einsatz) von den
#                       restlichen Boxen abziehen
#   0 < net < Einsatz-> Teilgewinn: net von den vorderen Boxen abziehen
#   net == 0         -> nichts aendert sich
#   net < 0          -> Verlust: neue Box in Hoehe des Verlusts hinten anhaengen

DECISIONS = {
    "normal": "Normal (Hit/Stand)",
    "double": "Double",
    "split": "Split",
    "surrender": "Surrender",
}
OUTCOMES = {"win": "Gewonnen", "loss": "Verloren", "push": "Push"}
UNIT = {"win": 1.0, "loss": -1.0, "push": 0.0, "blackjack": 1.5}


def fmt(x):
    """100 -> '100,-'   12.5 -> '12,50'"""
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x))},-"
    return f"{x:.2f}".replace(".", ",")


def parse_boxes(text):
    """'10,10' oder '10 10' -> [10.0, 10.0]. Wirft ValueError bei ungueltiger Eingabe."""
    parts = [p for p in re.split(r"[\s,;]+", text.strip()) if p]
    if not parts:
        raise ValueError("Bitte mindestens eine Box eintragen, z. B. 10,10")
    try:
        boxes = [float(p) for p in parts]
    except ValueError:
        raise ValueError("Start-Boxen nur als Zahlen eingeben, z. B. 10,10")
    if any(b <= 0 for b in boxes):
        raise ValueError("Die Boxen müssen größer als 0 sein.")
    return boxes


def next_bet(boxes):
    """Einsatz = erste + letzte Box (bei nur einer Box: diese Box)."""
    if not boxes:
        return 0
    if len(boxes) == 1:
        return boxes[0]
    return boxes[0] + boxes[-1]


def stake_for(bet, decision):
    """Gesamter Einsatz dieser Hand: Double und Split setzen doppelt so viel Geld ein."""
    return bet * 2 if decision in ("double", "split") else bet


def compute_net(bet, decision, results):
    """Nettoergebnis einer Hand in Geld. results: Liste von 'win'/'loss'/'push'/'blackjack'."""
    if decision == "surrender":
        return -bet / 2
    if decision == "split":
        return bet * sum(UNIT[r] for r in results)
    mult = 2 if decision == "double" else 1
    return bet * mult * UNIT[results[0]]


def new_state(start_balance, boxes):
    return {
        "dealer": None,
        "player": [],
        "boxes": list(boxes),
        "start_boxes": list(boxes),
        "start_balance": start_balance,
        "balance": start_balance,
        "cycle_start": start_balance,
        "history": [],
        "log": [],
        "rounds": [],
        "msg": "",
        "decision": "normal",
        "split1": "win",
        "split2": "win",
    }


def default_decision(state, das=True, surrender=False, no_peek_ten=False):
    """Vorbelegung der Entscheidung = Empfehlung der Basic Strategy."""
    if not state["dealer"] or len(state["player"]) < 2:
        return "normal"
    action = advise(state["player"], state["dealer"], das=das, surrender=surrender,
                    no_peek_ten=no_peek_ten)["action"]
    return {"DOUBLE": "double", "SPLIT": "split", "SURRENDER": "surrender"}.get(action, "normal")


def apply_surplus(boxes, amount):
    """Zieht einen Gewinn von den vorderen Boxen ab (Rest geht auf die naechste Box). Leere Liste = Ziel erreicht."""
    boxes = list(boxes)
    while amount > 1e-9 and boxes:
        if boxes[0] > amount + 1e-9:
            boxes[0] -= amount
            amount = 0
        else:
            amount -= boxes[0]
            boxes.pop(0)
    return boxes


def play_round(state, results=None):
    """Bucht eine Hand mit der gewaehlten Entscheidung (state['decision'])."""
    bet = next_bet(state["boxes"])
    if bet <= 0:
        return
    decision = state.get("decision", "normal")
    if results is None:
        if decision == "split":
            results = [state.get("split1", "win"), state.get("split2", "win")]
        else:
            results = []
    if decision not in ("surrender", "split") and not results:
        return

    state["history"].append({
        "boxes": list(state["boxes"]),
        "balance": state["balance"],
        "cycle_start": state["cycle_start"],
        "log_len": len(state["log"]),
        "dealer": state["dealer"],
        "player": list(state["player"]),
        "msg": state["msg"],
        "decision": decision,
    })

    net = compute_net(bet, decision, results)
    state["balance"] += net

    boxes = list(state["boxes"])
    if net >= bet - 1e-9:  # Hand gewonnen: erste und letzte Box streichen, Mehrgewinn verrechnen
        boxes = boxes[1:-1] if len(boxes) >= 2 else []
        surplus = net - bet
        boxes = apply_surplus(boxes, surplus)
        msg = f"Hand gewonnen: +{fmt(net)}. Erste und letzte Box gestrichen."
        if surplus > 1e-9:
            msg += f" Mehrgewinn {fmt(surplus)} auf die restlichen Boxen angerechnet."
    elif net < -1e-9:  # Verlust
        boxes.append(-net)
        msg = f"Verlust {fmt(-net)}: neue Box mit {fmt(-net)} dazu."
    elif net > 1e-9:  # Teilgewinn: auf die erste(n) Box(en) anrechnen
        boxes = apply_surplus(boxes, net)
        msg = f"Teilgewinn +{fmt(net)}: von den ersten Boxen abgezogen."
    else:
        msg = "Ausgang ±0: Boxen unverändert."

    if not boxes:  # alle Boxen gewonnen -> Durchgang beendet
        profit = state["balance"] - state["cycle_start"]
        target = sum(state["start_boxes"])
        extra = f" (davon {fmt(profit - target)} über dem Ziel)" if profit - target > 1e-9 else ""
        msg = (f"Alle Boxen gewonnen! {fmt(profit)} Gewinn in diesem Durchgang{extra} - "
               f"neuer Startbetrag: {fmt(state['balance'])}")
        boxes = list(state["start_boxes"])
        state["cycle_start"] = state["balance"]
    state["boxes"] = boxes

    if decision == "surrender":
        what = "Surrender"
    elif decision == "split":
        what = "Split (" + " / ".join(OUTCOMES.get(r, r) for r in results) + ")"
    else:
        word = "Blackjack 3:2" if results[0] == "blackjack" else OUTCOMES[results[0]]
        what = word + (" (Double)" if decision == "double" else "")
    state["log"].append(f"{what} | Einsatz {fmt(stake_for(bet, decision))} | Netto {fmt(net)} | "
                        f"Kontostand {fmt(state['balance'])}")
    tag = {"surrender": "Su", "split": "S", "double": "D"}.get(decision, "")
    if decision == "normal" and results[0] == "blackjack":
        tag = "BJ"
    nr = state["rounds"][-1]["n"] + 1 if state["rounds"] else 1
    state["rounds"] = (state["rounds"] + [{"n": nr, "net": round(net, 2), "tag": tag}])[-30:]
    state["msg"] = msg
    state["dealer"] = None
    state["player"] = []
    state["decision"] = "normal"


def auto_blackjack(state):
    """Zeigt der Dealer keine 10 und kein Ass, kann er kein Blackjack haben: dein Blackjack gewinnt sofort (3:2)."""
    if (len(state["player"]) == 2 and hand_value(state["player"])[0] == 21
            and state["dealer"] and state["dealer"] not in (10, 11)):
        state["decision"] = "normal"
        play_round(state, ["blackjack"])
        state["msg"] = "BLACKJACK - automatisch als Gewinn (3:2) gebucht. " + state["msg"]
        return True
    return False


def add_player_card(state, v, das=True, surrender=False, no_peek_ten=False):
    """Karte zur Spielerhand hinzufuegen. Bust (ueber 21) wird sofort als Verloren gebucht,
    Blackjack gegen eine Dealer-Karte ohne 10/Ass sofort als Gewinn."""
    state["player"] = state["player"] + [v]
    total, _ = hand_value(state["player"])
    if total > 21 and state.get("decision", "normal") in ("normal", "double"):
        play_round(state, ["loss"])
        state["msg"] = "BUST - automatisch als Verloren gebucht. " + state["msg"]
        return True
    if auto_blackjack(state):
        return True
    # Double: Die dritte Karte ist die Double-Karte, die Entscheidung bleibt auf Double stehen
    if not (state.get("decision") == "double" and len(state["player"]) == 3):
        state["decision"] = default_decision(state, das=das, surrender=surrender, no_peek_ten=no_peek_ten)
    return False


def set_dealer_card(state, v, das=True, surrender=False, no_peek_ten=False):
    """Dealer-Karte setzen (falls dein Blackjack schon dasteht, wird es gleich gebucht)."""
    state["dealer"] = v
    if auto_blackjack(state):
        return True
    state["decision"] = default_decision(state, das=das, surrender=surrender, no_peek_ten=no_peek_ten)
    return False


def undo_round(state):
    if not state["history"]:
        return
    snap = state["history"].pop()
    state["boxes"] = snap["boxes"]
    state["balance"] = snap["balance"]
    state["cycle_start"] = snap["cycle_start"]
    state["log"] = state["log"][:snap["log_len"]]
    state["rounds"] = state["rounds"][:-1]
    state["dealer"] = snap["dealer"]
    state["player"] = snap["player"]
    state["decision"] = snap["decision"]
    state["msg"] = "Letzte Runde rückgängig gemacht."


def warnings_for(state, stake, bet, limit, stop_loss):
    """stake = Geld, das in dieser Hand im Spiel ist; bet = Einsatz pro Hand (Tischlimit)."""
    w = []
    if stake > state["balance"]:
        w.append("Der Einsatz dieser Hand ist größer als dein Kontostand!")
    if limit and bet > limit:
        w.append(f"Der Einsatz liegt über dem Tischlimit ({fmt(limit)})!")
    if stop_loss and state["balance"] <= state["start_balance"] - stop_loss:
        w.append(f"Verlustlimit erreicht (Startbetrag minus {fmt(stop_loss)}). Zeit für eine Pause!")
    return w


# ---------------------------------------------------------------- Speichern / Laden

SAVE_VERSION = 1
MAX_SAVE_CHARS = 20000
TAGS = ("", "BJ", "D", "S", "Su")


def snapshot(state):
    """Alles, was nach einem Neuladen wieder da sein soll (kompakt, ohne Rückgängig-Verlauf)."""
    return {
        "v": SAVE_VERSION,
        "boxes": [round(float(x), 2) for x in state["boxes"]],
        "start_boxes": [round(float(x), 2) for x in state["start_boxes"]],
        "start_balance": round(float(state["start_balance"]), 2),
        "balance": round(float(state["balance"]), 2),
        "cycle_start": round(float(state["cycle_start"]), 2),
        "dealer": state["dealer"],
        "player": list(state["player"]),
        "decision": state["decision"],
        "rounds": [{"n": int(r["n"]), "net": round(float(r["net"]), 2), "tag": r["tag"]}
                   for r in state["rounds"][-30:]],
        "log": [str(x) for x in state["log"][-15:]],
    }


def _num(x, lo=-1e9, hi=1e9):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise ValueError("Zahl erwartet")
    x = float(x)
    if not (lo <= x <= hi):  # schliesst auch NaN und unendlich aus
        raise ValueError("Zahl ausserhalb des erlaubten Bereichs")
    return x


def _card(x):
    if isinstance(x, bool) or not isinstance(x, int) or not 2 <= x <= 11:
        raise ValueError("Ungueltige Karte")
    return x


def clean_snapshot(data):
    """Prueft einen gespeicherten Stand streng (er kommt aus der Adresszeile oder einer Datei = nicht vertrauenswuerdig)."""
    if not isinstance(data, dict):
        raise ValueError("Kein gueltiger Spielstand")
    out = {}
    for key in ("boxes", "start_boxes"):
        lst = data.get(key)
        if not isinstance(lst, list) or not 1 <= len(lst) <= 60:
            raise ValueError("Boxen ungueltig")
        out[key] = [_num(x, 0.01, 1e7) for x in lst]
    out["start_balance"] = _num(data.get("start_balance"), 0.01, 1e9)
    out["balance"] = _num(data.get("balance"))
    out["cycle_start"] = _num(data.get("cycle_start"))
    dealer = data.get("dealer")
    out["dealer"] = None if dealer is None else _card(dealer)
    player = data.get("player")
    if not isinstance(player, list) or len(player) > 12:
        raise ValueError("Spielerkarten ungueltig")
    out["player"] = [_card(c) for c in player]
    if data.get("decision") not in DECISIONS:
        raise ValueError("Entscheidung ungueltig")
    out["decision"] = data["decision"]
    rounds = data.get("rounds")
    if not isinstance(rounds, list) or len(rounds) > 30:
        raise ValueError("Runden ungueltig")
    clean_rounds = []
    for r in rounds:
        if not isinstance(r, dict) or r.get("tag") not in TAGS:
            raise ValueError("Runde ungueltig")
        n = r.get("n")
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 1000000:
            raise ValueError("Rundennummer ungueltig")
        clean_rounds.append({"n": n, "net": _num(r.get("net")), "tag": r["tag"]})
    out["rounds"] = clean_rounds
    log = data.get("log")
    if not isinstance(log, list) or len(log) > 30 or any(not isinstance(x, str) or len(x) > 200 for x in log):
        raise ValueError("Verlauf ungueltig")
    out["log"] = list(log)
    return out


def encode_state(state):
    raw = json.dumps(snapshot(state), separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode("ascii").rstrip("=")


def decode_state(text):
    """Text aus der Adresszeile -> geprueftes Dict. Wirft ValueError bei allem, was nicht passt."""
    if not isinstance(text, str) or not text or len(text) > MAX_SAVE_CHARS:
        raise ValueError("Kein Spielstand")
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        dec = zlib.decompressobj()
        data = dec.decompress(raw, 200000)
        if dec.unconsumed_tail:
            raise ValueError("Spielstand zu gross")
        return clean_snapshot(json.loads(data.decode("utf-8")))
    except ValueError:
        raise
    except Exception as e:
        raise ValueError("Spielstand nicht lesbar") from e


def restore_state(state, data):
    """Uebernimmt einen geprueften Stand (clean_snapshot) in den laufenden Zustand."""
    for key in ("boxes", "start_boxes", "start_balance", "balance", "cycle_start", "dealer",
                "player", "decision", "rounds", "log"):
        state[key] = data[key]
    state["history"] = []


# ---------------------------------------------------------------- Runden-Leiste

STRIP_SLOTS = 10


def short_money(x):
    sign = "+" if x > 1e-9 else "-" if x < -1e-9 else "±"
    return sign + fmt(abs(x)).replace(",-", "")


def rounds_strip_html(rounds, slots=STRIP_SLOTS):
    """Kleine Boxen: gewonnen = gruen, verloren = rot, +-0 = grau. Zeigt die letzten `slots` Runden."""
    shown = rounds[-slots:]
    cells = []
    for r in shown:
        cls = "win" if r["net"] > 1e-9 else "loss" if r["net"] < -1e-9 else "push"
        tag = f"<span class='t'>{r['tag']}</span>" if r["tag"] else ""
        cells.append(f"<div class='bj-r {cls}'><span class='n'>R{r['n']}</span>"
                     f"<span class='v'>{short_money(r['net'])}</span>{tag}</div>")
    next_n = (shown[-1]["n"] if shown else 0) + 1
    for i in range(slots - len(shown)):
        cls = "empty now" if i == 0 else "empty"
        cells.append(f"<div class='bj-r {cls}'><span class='n'>R{next_n + i}</span></div>")
    return "<div class='bj-rounds'>" + "".join(cells) + "</div>"


# ---------------------------------------------------------------- Oberflaeche

LABELS = {
    "HIT": ("HIT - Karte nehmen", "#d9534f"),
    "STAND": ("STAND - stehen bleiben", "#2e8b57"),
    "DOUBLE": ("DOUBLE - verdoppeln", "#e08a00"),
    "SPLIT": ("SPLIT - teilen", "#1f77b4"),
    "SURRENDER": ("SURRENDER - aufgeben", "#7a7a7a"),
    "BLACKJACK": ("BLACKJACK!", "#2e8b57"),
    "BUST": ("BUST - überkauft", "#7a7a7a"),
}
FALLBACK_TEXT = {"HIT": "Hit", "STAND": "Stand"}
CARD_CHOICES = [("A", 11)] + [(str(v), v) for v in range(2, 11)]
DEFAULT_START = 100
DEFAULT_BOXES = [10.0, 10.0]

CSS = """
<style>
.bj-row{display:flex;gap:8px;flex-wrap:wrap;min-height:92px;align-items:flex-end;margin:6px 0 10px 0}
.bj-card{width:56px;height:84px;border-radius:8px;background:#15607f;color:#fff;display:flex;
  align-items:center;justify-content:center;font-size:1.5rem;font-weight:700;border:2px solid #0b3a4d}
.bj-card.empty{background:#e9eef1;color:#9aa7ae;border:2px dashed #b8c4ca}
.bj-card.back{background:#8a9aa3;border:2px solid #5d6b73}
.bj-box{min-width:52px;height:60px;padding:0 6px;border-radius:8px;background:#15607f;color:#fff;display:flex;
  align-items:center;justify-content:center;font-size:1.2rem;font-weight:700;border:2px solid #0b3a4d}
.bj-title{font-weight:700;font-size:1.1rem;text-align:center;margin-bottom:2px}
.bj-rounds{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;margin:4px 0 10px 0}
.bj-r{height:52px;border-radius:7px;display:flex;flex-direction:column;align-items:center;
  justify-content:center;color:#fff;font-size:.72rem;line-height:1.2;position:relative;border:2px solid transparent}
.bj-r .n{opacity:.85;font-weight:600}
.bj-r .v{font-weight:700;font-size:.8rem}
.bj-r .t{position:absolute;top:-8px;right:-4px;background:#222;color:#fff;border-radius:6px;padding:0 4px;font-size:.6rem}
.bj-r.win{background:#2e8b57}
.bj-r.loss{background:#d9534f}
.bj-r.push{background:#8a9aa3}
.bj-r.empty{background:#e9eef1;color:#9aa7ae;border:2px dashed #b8c4ca}
.bj-r.now{border-color:#e08a00;color:#b36b00}
</style>
"""


def card_label(v):
    return "A" if v == 11 else str(v)


def check_password(st):
    """Passwortschutz. Das Passwort steht in den Streamlit-Secrets (APP_PASSWORD), nicht im Code."""
    if st.session_state.get("auth_ok"):
        return True
    try:
        expected = str(st.secrets["APP_PASSWORD"])
    except Exception:
        expected = ""
    if not expected:
        st.error("Kein Passwort eingerichtet (Secret APP_PASSWORD fehlt). Zugriff gesperrt.")
        return False
    entered = st.text_input("Passwort", type="password")
    if entered:
        if hmac.compare_digest(entered.encode(), expected.encode()):
            st.session_state["auth_ok"] = True
            st.rerun()
        else:
            st.error("Falsches Passwort.")
    return False


def main():
    import streamlit as st

    st.set_page_config(page_title="Blackjack Berater", page_icon="🃏", layout="wide")
    if not check_password(st):
        return

    ss = st.session_state
    if "boxes" not in ss:
        for k, v in new_state(DEFAULT_START, DEFAULT_BOXES).items():
            ss[k] = v
        saved = st.query_params.get("s")
        if saved:
            try:
                restore_state(ss, decode_state(saved))
                ss["msg"] = "Spielstand wiederhergestellt."
            except ValueError:
                pass

    def btn_row():
        """Horizontale, umbrechende Zeile für Buttons (fällt bei alten Versionen auf normal zurück)."""
        try:
            return st.container(horizontal=True)
        except TypeError:
            return st.container()

    def sync_decision():
        ss["decision"] = default_decision(ss, das=ss.get("cfg_das", True),
                                          surrender=ss.get("cfg_surr", False),
                                          no_peek_ten=ss.get("cfg_nopeek10", True))

    def do_reset():
        try:
            boxes = parse_boxes(ss["cfg_boxes"])
        except ValueError as e:
            ss["msg"] = str(e)
            return
        for k, v in new_state(float(ss["cfg_start"]), boxes).items():
            ss[k] = v
        ss["msg"] = "Neu gestartet."

    def load_file():
        f = ss.get("upl")
        if f is None:
            return
        try:
            restore_state(ss, clean_snapshot(json.loads(f.getvalue().decode("utf-8"))))
            ss["msg"] = "Spielstand aus Datei geladen."
        except Exception:
            ss["msg"] = "Die Datei konnte nicht gelesen werden."

    def set_dealer(v):
        set_dealer_card(ss, v, das=ss.get("cfg_das", True), surrender=ss.get("cfg_surr", False),
                        no_peek_ten=ss.get("cfg_nopeek10", True))

    def add_card(v):
        add_player_card(ss, v, das=ss.get("cfg_das", True), surrender=ss.get("cfg_surr", False),
                        no_peek_ten=ss.get("cfg_nopeek10", True))

    def del_card():
        ss["player"] = ss["player"][:-1]
        sync_decision()

    def new_hand():
        ss["dealer"] = None
        ss["player"] = []
        ss["decision"] = "normal"

    # ---- Seitenleiste
    with st.sidebar:
        st.header("Einstellungen")
        st.caption("Fest: Dealer bleibt bei Soft 17 stehen, Blackjack 3:2, mehrere Decks.")
        das = st.checkbox("Double nach Split erlaubt (DAS)", value=True, key="cfg_das")
        surrender = st.checkbox("Surrender erlaubt", value=False, key="cfg_surr")
        no_peek = st.checkbox("Dealer prüft bei 10 nicht auf Blackjack (bei Ass schon)", value=True,
                              key="cfg_nopeek10")
        st.divider()
        st.number_input("Startbetrag", min_value=1, value=DEFAULT_START, step=10, key="cfg_start")
        st.text_input("Start-Boxen", value="10,10", key="cfg_boxes")
        limit = st.number_input("Tischlimit (Einsatz pro Hand)", min_value=0, value=500, step=50)
        stop_loss = st.number_input("Verlustlimit (ab Startbetrag)", min_value=0, value=50, step=10)
        round_limit = st.number_input("Rundenlimit pro Sitzung (0 = aus)", min_value=0, value=0, step=5)
        st.button("Neu starten (Einstellungen übernehmen)", on_click=do_reset)
        st.divider()
        st.subheader("Spielstand")
        st.caption("Der Stand wird automatisch in der Adresszeile gespeichert. Seite neu laden ist ok, "
                   "nur die Adresse nicht ohne den Anhang öffnen. Für ein anderes Gerät: als Datei sichern.")
        st.download_button("Spielstand als Datei sichern", data=json.dumps(snapshot(ss), indent=1),
                           file_name="blackjack_spielstand.json", mime="application/json")
        st.file_uploader("Spielstand aus Datei laden", type=["json"], key="upl", on_change=load_file)

    st.markdown(CSS, unsafe_allow_html=True)
    c_dealer, c_player, c_bet = st.columns(3)

    # ---- Dealer
    with c_dealer:
        st.markdown("<div class='bj-title'>DEALER</div>", unsafe_allow_html=True)
        first = (f"<div class='bj-card'>{card_label(ss['dealer'])}</div>" if ss["dealer"]
                 else "<div class='bj-card empty'>?</div>")
        st.markdown(f"<div class='bj-row'>{first}<div class='bj-card back'></div></div>",
                    unsafe_allow_html=True)
        st.caption("Offene Dealer-Karte wählen:")
        with btn_row():
            for lab, v in CARD_CHOICES:
                st.button(lab, key=f"d{v}", on_click=set_dealer, args=(v,),
                          type="primary" if ss["dealer"] == v else "secondary")

    # ---- Spieler + Empfehlung
    with c_player:
        st.markdown("<div class='bj-title'>SPIELER</div>", unsafe_allow_html=True)
        if ss["player"]:
            cards_html = "".join(f"<div class='bj-card'>{card_label(v)}</div>" for v in ss["player"])
        else:
            cards_html = "<div class='bj-card empty'>?</div><div class='bj-card empty'>?</div>"
        st.markdown(f"<div class='bj-row'>{cards_html}</div>", unsafe_allow_html=True)

        if not ss["dealer"]:
            st.info("Wähle die Dealer-Karte.")
        elif len(ss["player"]) < 2:
            st.info("Wähle deine Karten (mindestens 2).")
        else:
            result = advise(ss["player"], ss["dealer"], das=das, surrender=surrender, no_peek_ten=no_peek)
            label, color = LABELS[result["action"]]
            total, soft = hand_value(ss["player"])
            st.markdown(
                f"<div style='background:{color};color:white;padding:18px;border-radius:12px;"
                f"text-align:center;font-size:1.7rem;font-weight:700'>{label}</div>",
                unsafe_allow_html=True,
            )
            if result["fallback"]:
                st.write(f"Falls das nicht erlaubt ist: **{FALLBACK_TEXT.get(result['fallback'], result['fallback'])}**")
            st.write(f"Deine Hand: **{total}**{' (soft)' if soft else ''}  |  {result['info']}")
            st.caption("Insurance und Side Bets: immer Nein.")

        st.caption("Deine Karten antippen (10 = auch Bube, Dame, König). Bust wird automatisch als Verloren gebucht, Blackjack automatisch als Gewinn, wenn der Dealer keine 10 oder kein Ass zeigt:")
        with btn_row():
            for lab, v in CARD_CHOICES:
                st.button(lab, key=f"p{v}", on_click=add_card, args=(v,))
        with btn_row():
            st.button("Letzte Karte löschen", key="del_card", on_click=del_card)
            st.button("Neue Hand", key="new_hand", on_click=new_hand)

    # ---- Einsatz
    with c_bet:
        st.markdown("<div class='bj-title'>EINSATZ</div>", unsafe_allow_html=True)
        bet = next_bet(ss["boxes"])
        stake = stake_for(bet, ss["decision"])
        # Wie im Casino: Sobald die Hand laeuft (Karten gewaehlt), liegt der Einsatz auf dem Tisch
        in_play = stake if (ss["dealer"] or ss["player"]) else 0
        diff = ss["balance"] - ss["start_balance"]
        st.write(f"Start: **{fmt(ss['start_balance'])}**  |  Kasse: **{fmt(ss['balance'] - in_play)}**  |  "
                 f"Im Spiel: **{fmt(in_play)}**")
        st.caption(f"Kontostand inkl. Einsatz: {fmt(ss['balance'])} "
                   f"({'+' if diff >= 0 else ''}{fmt(diff)} seit Start)")
        st.markdown(rounds_strip_html(ss["rounds"]), unsafe_allow_html=True)
        boxes_html = "".join(f"<div class='bj-box'>{fmt(b).replace(',-', '')}</div>" for b in ss["boxes"])
        st.markdown(f"<div class='bj-row'>{boxes_html}</div>", unsafe_allow_html=True)
        st.markdown(f"<div style='font-size:1.3rem;font-weight:700'>Einsatz laut Boxen: {fmt(bet)}</div>",
                    unsafe_allow_html=True)

        st.radio("Meine Entscheidung (vorbelegt mit der Empfehlung)", list(DECISIONS),
                 format_func=lambda k: DECISIONS[k], key="decision", horizontal=True)
        decision = ss["decision"]
        stake = stake_for(bet, decision)
        if decision == "double":
            st.write(f"Einsatz dieser Hand: **{fmt(stake)}** (Double)")
        elif decision == "split":
            st.write(f"Einsatz dieser Hand: **{fmt(stake)}** (2 Hände à {fmt(bet)})")
        elif decision == "surrender":
            st.write(f"Verlust beim Aufgeben: **{fmt(bet / 2)}** (halber Einsatz)")

        if decision == "split":
            c1, c2 = st.columns(2)
            c1.radio("Hand 1", list(OUTCOMES), format_func=lambda k: OUTCOMES[k], key="split1")
            c2.radio("Hand 2", list(OUTCOMES), format_func=lambda k: OUTCOMES[k], key="split2")
            st.button("Split-Ergebnis buchen", key="r_split", on_click=play_round, args=(ss,))
        elif decision == "surrender":
            st.button("Aufgegeben - buchen", key="r_surr", on_click=play_round, args=(ss,))
        else:
            with btn_row():
                st.button("✅ Gewonnen", key="r_win", on_click=play_round, args=(ss, ["win"]))
                st.button("❌ Verloren", key="r_loss", on_click=play_round, args=(ss, ["loss"]))
                st.button("➖ Push", key="r_push", on_click=play_round, args=(ss, ["push"]))
                if decision == "normal":
                    st.button("🂡 Blackjack 3:2", key="r_bj", on_click=play_round, args=(ss, ["blackjack"]))
        st.button("↩ Rückgängig", key="r_undo", on_click=undo_round, args=(ss,))
        st.caption("Gewinn ab Einsatzhöhe streicht erste und letzte Box, ein Mehrgewinn wird von den "
                   "restlichen Boxen abgezogen. Verlust fügt eine neue Box in Höhe des Verlusts dazu.")

        if ss["msg"]:
            st.success(ss["msg"])
        for w in warnings_for(ss, stake, bet, limit, stop_loss):
            st.warning(w)
        played = ss["rounds"][-1]["n"] if ss["rounds"] else 0
        if round_limit and played >= round_limit:
            st.warning(f"Rundenlimit erreicht ({played} von {round_limit}). Zeit für eine Pause!")
        if ss["log"]:
            with st.expander("Verlauf (letzte 10 Runden)"):
                for line in reversed(ss["log"][-10:]):
                    st.text(line)

    # ---- Automatisch speichern (Adresszeile)
    encoded = encode_state(ss)
    if st.query_params.get("s") != encoded:
        st.query_params["s"] = encoded


if __name__ == "__main__":
    main()

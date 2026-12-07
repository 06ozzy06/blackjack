"""Blackjack Berater: Basic Strategy per Klick + Einsatzplanung (Labouchere-Boxen).

Regeln (fest): mehrere Decks, Dealer bleibt bei Soft 17 stehen, Blackjack zahlt 3:2.
Einstellbar in der Seitenleiste: Double nach Split (DAS), Surrender, Startbetrag, Start-Boxen, Limits.
"""
import hmac
import re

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


def advise(cards, dealer, das=True, surrender=False):
    """Hauptfunktion. Gibt dict mit action, fallback, info zurück."""
    total, soft = hand_value(cards)
    two = len(cards) == 2

    if total > 21:
        return {"action": "BUST", "fallback": None, "info": f"{total} - überkauft."}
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

    # Double/Surrender nur mit den ersten zwei Karten
    if action == "DOUBLE" and not two:
        action, fb = fb, None
    if action == "SURRENDER" and not two:
        action, fb = fb, None

    return {"action": action, "fallback": fb, "info": kind}


# ---------------------------------------------------------------- Einsatz (Labouchere-Boxen)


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
        "msg": "",
    }


def apply_round(state, result):
    """result: 'win' | 'loss' | 'push' | 'blackjack'. Double-Haken: state['double_flag']."""
    bet = next_bet(state["boxes"])
    if bet <= 0:
        return
    double = bool(state.get("double_flag", False)) and result in ("win", "loss")

    state["history"].append({
        "boxes": list(state["boxes"]),
        "balance": state["balance"],
        "cycle_start": state["cycle_start"],
        "log_len": len(state["log"]),
        "dealer": state["dealer"],
        "player": list(state["player"]),
        "msg": state["msg"],
    })

    mult = 2 if double else 1
    msg = ""
    if result == "push":
        label = "Push"
        msg = "Push: Einsatz zurück, Boxen unverändert."
    elif result in ("win", "blackjack"):
        gain = bet * (1.5 if result == "blackjack" else mult)
        state["balance"] += gain
        boxes = state["boxes"]
        state["boxes"] = boxes[1:-1] if len(boxes) >= 2 else []
        label = "Blackjack 3:2" if result == "blackjack" else ("Gewonnen (Double)" if double else "Gewonnen")
        msg = f"Gewinn {fmt(gain)}"
        if not state["boxes"]:
            profit = state["balance"] - state["cycle_start"]
            msg = (f"Alle Boxen gewonnen! {fmt(profit)} Gewinn in diesem Durchgang - "
                   f"neuer Startbetrag: {fmt(state['balance'])}")
            state["boxes"] = list(state["start_boxes"])
            state["cycle_start"] = state["balance"]
    else:  # loss
        lost = bet * mult
        state["balance"] -= lost
        state["boxes"] = state["boxes"] + [lost]
        label = "Verloren (Double)" if double else "Verloren"
        msg = f"Verlust {fmt(lost)}: neue Box {fmt(lost)} dazu."

    state["log"].append(f"{label} | Einsatz {fmt(bet)} | Kontostand {fmt(state['balance'])}")
    state["msg"] = msg
    state["dealer"] = None
    state["player"] = []
    state["double_flag"] = False


def undo_round(state):
    if not state["history"]:
        return
    snap = state["history"].pop()
    state["boxes"] = snap["boxes"]
    state["balance"] = snap["balance"]
    state["cycle_start"] = snap["cycle_start"]
    state["log"] = state["log"][:snap["log_len"]]
    state["dealer"] = snap["dealer"]
    state["player"] = snap["player"]
    state["msg"] = "Letzte Runde rückgängig gemacht."
    state["double_flag"] = False


def warnings_for(state, limit, stop_loss):
    w = []
    bet = next_bet(state["boxes"])
    if bet > state["balance"]:
        w.append("Der nächste Einsatz ist größer als dein Kontostand!")
    if limit and bet > limit:
        w.append(f"Der nächste Einsatz liegt über dem Tischlimit ({fmt(limit)})!")
    if stop_loss and state["balance"] <= state["start_balance"] - stop_loss:
        w.append(f"Verlustlimit erreicht (Startbetrag minus {fmt(stop_loss)}). Zeit für eine Pause!")
    return w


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
.bj-box.next{border-color:#e08a00;box-shadow:0 0 0 2px #e08a00}
.bj-title{font-weight:700;font-size:1.1rem;text-align:center;margin-bottom:2px}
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

    def btn_row():
        """Horizontale, umbrechende Zeile für Buttons (faellt bei alten Versionen auf normal zurück)."""
        try:
            return st.container(horizontal=True)
        except TypeError:
            return st.container()

    def do_reset():
        try:
            boxes = parse_boxes(ss["cfg_boxes"])
        except ValueError as e:
            ss["msg"] = str(e)
            return
        for k, v in new_state(float(ss["cfg_start"]), boxes).items():
            ss[k] = v
        ss["double_flag"] = False
        ss["msg"] = "Neu gestartet."

    def set_dealer(v):
        ss["dealer"] = v

    def add_card(v):
        ss["player"] = ss["player"] + [v]

    def del_card():
        ss["player"] = ss["player"][:-1]

    def new_hand():
        ss["dealer"] = None
        ss["player"] = []

    # ---- Seitenleiste
    with st.sidebar:
        st.header("Einstellungen")
        st.caption("Fest: Dealer bleibt bei Soft 17 stehen, Blackjack 3:2, mehrere Decks.")
        das = st.checkbox("Double nach Split erlaubt (DAS)", value=True)
        surrender = st.checkbox("Surrender erlaubt", value=False)
        st.divider()
        st.number_input("Startbetrag", min_value=1, value=DEFAULT_START, step=10, key="cfg_start")
        st.text_input("Start-Boxen", value="10,10", key="cfg_boxes")
        limit = st.number_input("Tischlimit (Einsatz)", min_value=0, value=500, step=50)
        stop_loss = st.number_input("Verlustlimit (ab Startbetrag)", min_value=0, value=50, step=10)
        st.button("Neu starten (Einstellungen übernehmen)", on_click=do_reset)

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
            result = advise(ss["player"], ss["dealer"], das=das, surrender=surrender)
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

        st.caption("Deine Karten antippen (10 = auch Bube, Dame, König):")
        with btn_row():
            for lab, v in CARD_CHOICES:
                st.button(lab, key=f"p{v}", on_click=add_card, args=(v,))
        with btn_row():
            st.button("Letzte Karte löschen", key="del_card", on_click=del_card)
            st.button("Neue Hand", key="new_hand", on_click=new_hand)

    # ---- Einsatz
    with c_bet:
        st.markdown("<div class='bj-title'>EINSATZ</div>", unsafe_allow_html=True)
        st.write(f"Start: **{fmt(ss['start_balance'])}**  |  Kontostand: **{fmt(ss['balance'])}**  "
                 f"({'+' if ss['balance'] >= ss['start_balance'] else ''}"
                 f"{fmt(ss['balance'] - ss['start_balance'])})")
        boxes_html = "".join(f"<div class='bj-box'>{fmt(b).replace(',-', '')}</div>" for b in ss["boxes"])
        st.markdown(f"<div class='bj-row'>{boxes_html}</div>", unsafe_allow_html=True)
        bet = next_bet(ss["boxes"])
        st.markdown(f"<div style='font-size:1.4rem;font-weight:700'>Nächster Einsatz: {fmt(bet)}</div>",
                    unsafe_allow_html=True)
        st.caption("Einsatz = erste + letzte Box. Gewonnen streicht beide, Verloren fügt eine neue Box dazu.")

        st.checkbox("Double gespielt (Einsatz x2)", key="double_flag")
        with btn_row():
            st.button("✅ Gewonnen", key="r_win", on_click=apply_round, args=(ss, "win"))
            st.button("❌ Verloren", key="r_loss", on_click=apply_round, args=(ss, "loss"))
        with btn_row():
            st.button("➖ Push", key="r_push", on_click=apply_round, args=(ss, "push"))
            st.button("🂡 Blackjack 3:2", key="r_bj", on_click=apply_round, args=(ss, "blackjack"))
            st.button("↩ Rückgängig", key="r_undo", on_click=undo_round, args=(ss,))

        if ss["msg"]:
            st.success(ss["msg"])
        for w in warnings_for(ss, limit, stop_loss):
            st.warning(w)
        if ss["log"]:
            with st.expander("Verlauf (letzte 10 Runden)"):
                for line in reversed(ss["log"][-10:]):
                    st.write(line)


if __name__ == "__main__":
    main()

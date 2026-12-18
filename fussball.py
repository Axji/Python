"""Fussball von oben in Pixeloptik: 5 gegen 5, du steuerst einen Spieler, alle anderen steuert der Computer.

Aufruf:
    python fussball.py

Das Feld ist hochkant: Du spielst nach oben, die Kamera scrollt mit dem Ball und zeigt etwa das halbe Feld.

Steuerung (Tastatur und Gamepad, ein angeschlossenes Gamepad wird automatisch erkannt):
    Pfeile oder WASD / Stick oder Steuerkreuz   laufen
    X, J oder Leertaste / Knopf B oder X         schiessen: der Ball fliegt sofort in Richtung des Sticks los
                                                 (ohne Stick in Laufrichtung), du läufst normal weiter
    C oder K / Knopf A oder Y                    passen (gleiche Richtung, langsamer als ein Schuss)
    Kurve: Schiess- oder Passtaste nach dem Schuss gedrückt halten und den Stick seitlich bewegen
    Torwart: Hat dein Torwart den Ball, steuerst du ihn. Schuss halten lädt den Abschlag auf (länger = weiter), der
             Stick wählt die Richtung, beim Loslassen fliegt ein hoher Ball, den erst nach der Landung jemand
             fangen kann. Pass spielt flach. Nach 6 Sekunden schlägt er selbst ab.
    P                                            Pause
    Enter                                        neues Spiel (im Menü und nach dem Abpfiff)
    Esc                                          beenden

Wer den Ball hat, läuft etwas langsamer. Der Ball bleibt automatisch am Fuss. Läufst du in einen Gegner mit Ball,
versuchst du ihm den Ball abzunehmen (klappt nicht immer, und umgekehrt). Hat der Torwart den Ball, kann man ihm den
Ball nicht abnehmen, und die Gegner müssen Abstand halten (ein Kreis um den Torwart zeigt die Zone). Gesteuert wird immer der Blaue, der dem Ball am
nächsten ist (die Markierung über dem Kopf zeigt ihn); bei einem Pass wechselt die Steuerung zum Empfänger. Hat dein
Torwart den Ball, steuerst du ihn, sonst nie.

Regeln: nur Tore. Der Ball prallt an den Linien ab, nach einem Tor gibt es Anstoss für den, der es kassiert hat. Ein Spiel
dauert drei Minuten. Der Spielablauf (Match) ist von der Anzeige (FussballApp) getrennt und lässt sich ohne Fenster testen.
"""
import math
import random
import sys
from dataclasses import dataclass, field, replace

import pygame
from pygame import Vector2

# ---------------------------------------------------------------- Feld und Spielwerte (Pixel der kleinen Zeichenfläche)
W, H = 288, 304                       # Zeichenfläche (hochkant), wird für das Fenster vergrössert
HUD_H = 24                            # Leiste oben mit Zeit und Spielstand
VIEW_H = H - HUD_H                    # so viel von der Feldlänge sieht man auf einmal
# Spiellogik: Das Feld liegt waagrecht (Länge in x, Breite in y). Gezeichnet wird es um 90° gedreht: Blau greift nach oben an,
# und die Kamera scrollt mit dem Ball der Länge nach durch das Feld.
PITCH = pygame.Rect(20, 24, 560, 240)  # Länge 560 (doppelt so lang wie vorher), Breite 240
GOAL_W = 52                           # Breite des Tors
BOX_DEPTH, BOX_HALF = 48, 56          # Strafraum: Tiefe und halbe Breite (der Torwart bleibt darin)
GOAL_DEPTH = 10                       # Tiefe des Netzes hinter der Linie
GOAL_TOP = PITCH.centery - GOAL_W // 2
GOAL_BOTTOM = PITCH.centery + GOAL_W // 2
PLAYER_R = 4
BALL_R = 2

STEP = 1 / 60                         # feste Schrittweite der Spielphysik in Sekunden
MATCH_SECONDS = 180
KICKOFF_PAUSE = 1.2                   # Sekunden Stillstand vor dem Anstoss
GOAL_PAUSE = 2.5                      # Sekunden Jubel nach einem Tor

SPEED_FREE = 70.0                     # Lauftempo ohne Ball (Pixel pro Sekunde)
SPEED_BALL = 58.0                     # mit Ball etwas langsamer
AI_FACTOR = 0.95                      # Computerspieler sind etwas langsamer als du
ACCEL = 420.0
CARRY_DIST = 6.0                      # Abstand des Balls vor dem Spieler
PICKUP_R = 6.5
KEEPER_REACH = 9.0
CLAIM_MAX_SPEED = 200.0               # schnellere Bälle kann ein Feldspieler nicht annehmen
KEEPER_CATCH_SPEED = 190.0
SHOOT_SPEED = 240.0
PASS_SPEED = 160.0
CHARGE_MAX = 1.0                      # so lange lädt der Abschlag deines Torwarts auf (Sekunden Schuss halten)
KEEPER_MIN_RANGE = 60.0               # Flugweite des Torwart-Abschlags bei kurzem Drücken
KEEPER_MAX_RANGE = 300.0              # Flugweite bei vollem Aufladen
KEEPER_HOLD_MAX = 6.0                 # dein Torwart schlägt nach so vielen Sekunden selbst ab
LANDING_DAMP = 0.4                    # ein hoher Ball verliert beim Aufkommen so viel Tempo
CROSSBAR = 14.0                       # höher als das fliegt ein Ball über das Tor
BALL_FRICTION = 0.9                   # Abbremsen des rollenden Balls pro Sekunde (exponentiell)
CURVE_RATE = 1.5                      # Drehung der Flugrichtung in rad/s bei vollem seitlichem Ausschlag
CURVE_TIME = 1.0                      # so lange nach dem Schuss lässt sich der Ball noch krümmen
KICK_COOLDOWN = 0.35                  # nach dem Schuss kann der Schütze den Ball kurz nicht wieder annehmen
KEEPER_SPACE = 45.0                   # so weit müssen die Gegner vom Torwart weg bleiben, solange er den Ball hat
KEEPER_PUSH = 140.0                   # so schnell (Pixel pro Sekunde) werden sie aus dieser Zone geschoben
TACKLE_R = 6.5
TACKLE_COOLDOWN = 0.8
TACKLE_CHANCE = 0.5                   # deine Chance, einem Computerspieler den Ball abzunehmen
AI_TACKLE_CHANCE = 0.4                # Chance eines Computerspielers gegen dich
AI_TACKLE_COOLDOWN = 1.3              # so lange braucht ein Computerspieler nach einem Versuch
PROTECT_TIME = 0.6                    # nach einer Ballannahme darf dir der Ball kurz nicht abgenommen werden
PRESS_DIST = 16.0                     # so nah geht der erste Verteidiger an den Ballführer heran, ohne zu grätschen
COMMIT_CHANCE = 0.55                  # Chance pro Entscheidung, dass er zum Zweikampf ansetzt
COMMIT_TIME = 0.7                     # so lange läuft er dann direkt auf den Ball zu
REACTION = (0.2, 0.4)                 # so lange (Sekunden) behalten Computerspieler ihr Laufziel, danach wird neu entschieden
AI_PASS_ERROR = 10.0                  # Fehler (Grad) bei Pässen des Computers
AI_SHOOT_ERROR = 8.0                  # Fehler (Grad) bei Schüssen des Computers
SHOT_BLOCK_R = 3.5                    # so dicht muss ein Schuss an einem Feldspieler vorbeifliegen, damit er ihn berühren kann
SHOT_BLOCK_CHANCE = 0.6               # Chance, dass er ihn dann abfälscht (nur einmal pro Schuss und Spieler)
AI_TOUCH_ERROR = 0.5                  # Ballverlust pro Sekunde, wenn ein Computerspieler am Ball bedrängt wird
SHOOT_RANGE = 150.0                   # aus dieser Entfernung schiessen Computerspieler aufs Tor
INPUT_BUFFER = 0.15                   # ein kurz vor der Ballannahme gedrückter Schuss/Pass zählt noch
DEADZONE = 0.25

BLUE, RED = 0, 1
HUMAN_TEAM = BLUE
# Aufstellung: (Anteil der Feldlänge von der eigenen Torlinie, Anteil der Feldbreite). Index 0 ist der Torwart.
FORMATION = [(0.03, 0.5), (0.20, 0.5), (0.42, 0.22), (0.42, 0.78), (0.62, 0.5)]  # (Anteil der Feldlänge, Anteil der Breite)
KICKOFF_FRONT_X = 0.47                # der vorderste Spieler steht beim Anstoss an der Mittellinie

# Farben
GRASS_DARK, GRASS_LIGHT, OUTSIDE = (53, 131, 53), (58, 138, 58), (31, 90, 42)
LINE = (232, 240, 224)
HUD_BG = (20, 48, 28)
MARGIN_X = (W - PITCH.h) // 2         # linker Rand neben dem Feld auf der Zeichenfläche
VIEW_CY = HUD_H + VIEW_H / 2          # Bildmitte (senkrecht) des Spielfeld-Ausschnitts
TEAM_COLORS = {BLUE: (42, 91, 215), RED: (214, 69, 61)}
KEEPER_COLORS = {BLUE: (245, 208, 32), RED: (255, 138, 28)}
SKIN = (242, 201, 160)


# ---------------------------------------------------------------- Hilfsfunktionen


def clamp(x, low, high):
    return max(low, min(high, x))


def attack_dir(team):
    """+1: das Team greift nach rechts an (Blau), -1: nach links (Rot)."""
    return 1 if team == BLUE else -1


def own_goal_x(team):
    return PITCH.left if attack_dir(team) == 1 else PITCH.right


def opp_goal_x(team):
    return PITCH.right if attack_dir(team) == 1 else PITCH.left


def approach(current, target, max_delta):
    """Bewegt einen Vektor höchstens max_delta in Richtung Ziel (weiche Beschleunigung)."""
    delta = target - current
    length = delta.length()
    if length <= max_delta:
        return Vector2(target)
    return current + delta * (max_delta / length)


def point_segment_distance(p, a, b):
    """Abstand des Punkts p von der Strecke a-b (für die Frage, ob eine Passlinie frei ist)."""
    ab = b - a
    length_sq = ab.length_squared()
    if length_sq == 0:
        return (p - a).length()
    t = clamp((p - a).dot(ab) / length_sq, 0.0, 1.0)
    return (p - (a + ab * t)).length()


@dataclass
class Controls:
    """Eingabe eines Schritts: Richtung (Länge höchstens 1), frisch gedrückte und gehaltene Knöpfe."""
    move: Vector2 = field(default_factory=Vector2)
    shoot_pressed: bool = False
    pass_pressed: bool = False
    shoot_held: bool = False
    pass_held: bool = False


class Player:
    def __init__(self, team, index):
        self.team = team
        self.index = index
        self.keeper = index == 0
        self.pos = Vector2()
        self.vel = Vector2()
        self.facing = Vector2(attack_dir(team), 0)
        self.no_pickup = 0.0              # bis dahin kann dieser Spieler den Ball nicht annehmen
        self.tackle_cd = 0.0
        self.think = 0.0                  # Zeit bis zur nächsten Entscheidung (Computerspieler mit Ball)
        self.hold = 0.0                   # wie lange der Torwart den Ball schon hält
        self.aim_error = 0.0              # Ungenauigkeit des Torwarts beim Einschätzen eines Schusses
        self.speed_factor = 1.0
        self.plan = None                  # Laufziel des Computerspielers (wird mit Reaktionszeit erneuert)
        self.plan_t = 0.0
        self.commit = 0.0                 # > 0: er geht gerade direkt in den Zweikampf
        self.protect = 0.0                # > 0: kann den Ball nicht abgenommen bekommen


class Ball:
    def __init__(self):
        self.pos = Vector2(PITCH.center)
        self.vel = Vector2()
        self.last_kicker = None
        self.block_cd = 0.0               # nach einer Abwehr kurz keine weitere
        self.curve_button = None          # 'shoot' oder 'pass', solange der Ball noch gekrümmt werden kann
        self.curve_time = 0.0
        self.z = 0.0                      # Höhe über dem Boden (hoher Ball des Torwarts)
        self.vz = 0.0
        self.g = 0.0                      # Fallbeschleunigung dieses Flugs
        self.prev = Vector2(self.pos)     # Ballposition im Schritt davor (ein schneller Schuss springt mehrere Pixel)
        self.tested = set()               # Spieler, die diesen Schuss schon einmal abfälschen konnten

    @property
    def airborne(self):
        return self.z > 0

    @property
    def speed(self):
        return self.vel.length()


class Match:
    """Spielablauf ohne Fenster: Spieler, Ball, Tore und Zeit. Zustände: kickoff, play, goal, over."""

    def __init__(self, rng=None, seconds=MATCH_SECONDS):
        self.rng = rng or random.Random()
        self.players = [Player(team, i) for team in (BLUE, RED) for i in range(5)]
        for p in self.players:
            p.speed_factor = self.rng.uniform(0.93, 1.05)
        self.ball = Ball()
        self.carrier = None               # Spieler, der den Ball am Fuss hat
        self.controlled = None            # Spieler, den du gerade steuerst
        self.score = [0, 0]
        self.time_left = float(seconds)
        self.state = 'kickoff'
        self.timer = 0.0
        self.last_scorer = None
        self.pending = None               # vorgemerkter Schuss/Pass: [Art, Restzeit]
        self.switch_cd = 0.0
        self.charge = 0.0                 # so lange hältst du den Schuss mit deinem Torwart schon
        self.charging = False
        self.aim = Vector2(1, 0)          # Richtung des Torwart-Abschlags
        self.chasers = {BLUE: [], RED: []}
        self.reset_positions(kickoff_team=HUMAN_TEAM)

    # ---------------------------------------------------------------- Aufstellung

    def players_of(self, team, field_only=False):
        return [p for p in self.players if p.team == team and not (field_only and p.keeper)]

    def home_position(self, p, kickoff=False):
        """Grundposition des Spielers; sie schiebt sich mit dem Ball Richtung Gegner (nicht beim Torwart)."""
        d = attack_dir(p.team)
        fx, fy = FORMATION[p.index]
        if kickoff and p.index == 4:
            fx = KICKOFF_FRONT_X
        along = fx * PITCH.w
        if not kickoff and not p.keeper:
            progress = (self.ball.pos.x - own_goal_x(p.team)) * d - PITCH.w / 2  # > 0: Ball in der gegnerischen Hälfte
            along = clamp(along + 0.45 * progress, 30, PITCH.w - 40)
        y = PITCH.top + fy * PITCH.h
        if not kickoff and not p.keeper:
            y += 0.3 * (self.ball.pos.y - y)  # die Mannschaft schiebt zur Ballseite
        return Vector2(own_goal_x(p.team) + d * along, y)

    def reset_positions(self, kickoff_team):
        """Alle auf die Anstosspositionen, der Ball liegt beim vordersten Spieler von kickoff_team."""
        for p in self.players:
            p.pos = self.home_position(p, kickoff=True)
            p.vel = Vector2()
            p.facing = Vector2(attack_dir(p.team), 0)
            p.no_pickup = p.tackle_cd = p.hold = p.commit = p.protect = 0.0
            p.plan = None
            p.think = self.rng.uniform(0.1, 0.4)
        front = self.players_of(kickoff_team)[4]
        front.pos = Vector2(PITCH.centerx - attack_dir(kickoff_team) * 4, PITCH.centery)
        self.ball = Ball()
        self.carrier = front
        self.ball.pos = front.pos + front.facing * CARRY_DIST
        self.ball.last_kicker = front
        self.pending = None
        self.charging = False
        self.charge = 0.0
        self.state = 'kickoff'
        self.timer = KICKOFF_PAUSE
        if kickoff_team == HUMAN_TEAM:
            self.controlled = front
        else:
            self.controlled = min(self.players_of(HUMAN_TEAM, True), key=lambda p: (p.pos - self.ball.pos).length())

    # ---------------------------------------------------------------- ein Schritt

    def update(self, dt, controls=None):
        controls = controls or Controls()
        if self.state == 'over':
            return
        for p in self.players:
            p.no_pickup = max(0.0, p.no_pickup - dt)
            p.tackle_cd = max(0.0, p.tackle_cd - dt)
            p.protect = max(0.0, p.protect - dt)
        self.ball.block_cd = max(0.0, self.ball.block_cd - dt)

        if self.state == 'kickoff':
            self.timer -= dt
            self.update_ball(dt, controls)
            if self.timer <= 0:
                self.state = 'play'
            return
        if self.state == 'goal':
            self.timer -= dt
            self.update_ball(dt, Controls())
            if self.timer <= 0:
                self.reset_positions(kickoff_team=1 - self.last_scorer)
            return

        self.time_left -= dt
        self.update_chasers()
        self.update_controlled(dt)
        self.handle_human_kick(dt, controls)
        for p in self.players:
            self.move_player(p, dt, controls)
        self.separate_players()
        self.keep_distance_from_keeper(dt)
        self.update_ball(dt, controls)
        self.resolve_possession()
        self.check_goal()
        if self.time_left <= 0 and self.state == 'play':
            self.time_left = 0.0
            self.state = 'over'

    # ---------------------------------------------------------------- Steuerung des eigenen Spielers

    def update_controlled(self, dt):
        """Wählt, welchen Blauen du steuerst: den Ballführer, sonst den, der dem Ball am nächsten ist."""
        self.switch_cd = max(0.0, self.switch_cd - dt)
        team = self.players_of(HUMAN_TEAM, field_only=True)
        c = self.carrier
        if c is not None and c.team == HUMAN_TEAM:  # auch dein Torwart, solange er den Ball hat
            self.controlled = c
            return
        ball = self.ball
        if ball.curve_button and ball.curve_time > 0 and self.controlled in team:
            return  # wer gerade eine Kurve spielt, bleibt in deiner Hand
        ref = c.pos if c is not None else ball.pos + ball.vel * 0.35
        best = min(team, key=lambda p: (p.pos - ref).length())
        cur = self.controlled
        if cur not in team:
            self.controlled = best
        elif best is not cur and self.switch_cd <= 0 and (best.pos - ref).length() < (cur.pos - ref).length() - 8:
            self.controlled = best
            self.switch_cd = 0.3

    def handle_human_kick(self, dt, controls):
        """Schuss oder Pass des gesteuerten Spielers. Ein kurz vor der Ballannahme gedrückter Knopf wird vorgemerkt."""
        keeper = self.controlled
        if keeper is not None and keeper.keeper and self.carrier is keeper:
            self.handle_keeper_input(keeper, dt, controls)
            return
        self.charging = False
        if controls.shoot_pressed:
            self.pending = ['shoot', INPUT_BUFFER]
        elif controls.pass_pressed:
            self.pending = ['pass', INPUT_BUFFER]
        if self.pending is None:
            return
        p = self.controlled
        if p is not None and self.carrier is p:
            kind = self.pending[0]
            self.kick(p, self.aim_direction(p, controls), SHOOT_SPEED if kind == 'shoot' else PASS_SPEED, button=kind)
            self.pending = None
            return
        self.pending[1] -= dt
        if self.pending[1] <= 0:
            self.pending = None

    def aim_direction(self, p, controls):
        """Schuss- und Passrichtung: der Stick, ohne Stick die Blickrichtung."""
        if controls.move.length() > 0.3:
            return controls.move.normalize()
        return Vector2(p.facing)

    def handle_keeper_input(self, k, dt, controls):
        """Dein Torwart mit Ball: Schuss halten lädt den hohen Abschlag auf, Loslassen schlägt ihn, Pass spielt flach."""
        self.pending = None
        k.hold += dt
        self.aim = self.aim_direction(k, controls)
        if controls.shoot_pressed:
            self.charging, self.charge = True, 0.0
        if self.charging:
            if controls.shoot_held:
                self.charge = min(CHARGE_MAX, self.charge + dt)
            else:
                self.charging = False
                self.lob(k, self.aim, self.charge_range())
                return
        if controls.pass_pressed:
            self.charging = False
            self.kick(k, self.aim, PASS_SPEED, button='pass')
        elif k.hold > KEEPER_HOLD_MAX:
            self.charging = False
            self.keeper_distribute(k)

    def charge_range(self):
        """Flugweite des Abschlags je nach Haltedauer."""
        return KEEPER_MIN_RANGE + (KEEPER_MAX_RANGE - KEEPER_MIN_RANGE) * self.charge / CHARGE_MAX

    def aim_target(self):
        """Wo der aufgeladene Abschlag landen würde (für die Anzeige), sonst None."""
        k = self.carrier
        if not self.charging or k is None or not k.keeper:
            return None
        start = k.pos + self.aim * CARRY_DIST
        return self.clamp_to_pitch(start + self.aim * self.charge_range(), BALL_R)

    def release_ball(self, p, d):
        """Der Ball verlässt den Spieler: Zustand von Ball und Spieler zurücksetzen."""
        ball = self.ball
        ball.last_kicker = p
        ball.block_cd = 0.0
        ball.curve_button = None
        ball.curve_time = CURVE_TIME
        ball.z = ball.vz = ball.g = 0.0
        ball.tested = set()
        self.carrier = None
        p.no_pickup = KICK_COOLDOWN
        p.facing = d
        p.hold = 0.0
        for k in self.players:
            if k.keeper:
                k.aim_error = self.rng.uniform(-9, 9)  # der Torwart schätzt jeden Schuss etwas anders ein

    def kick(self, p, direction, speed, button=None):
        """Der Spieler tritt den Ball in die Richtung. button merkt, welcher Knopf die Kurve steuern darf."""
        d = Vector2(direction) if Vector2(direction).length() > 0 else Vector2(p.facing)
        d = d.normalize()
        self.release_ball(p, d)
        ball = self.ball
        ball.pos = self.clamp_to_pitch(p.pos + d * CARRY_DIST, BALL_R)
        ball.vel = d * speed
        ball.curve_button = button if p is self.controlled else None

    def lob(self, p, direction, distance):
        """Hoher Abschlag (Torwart): Der Ball fliegt in einem Bogen und landet nach distance Pixeln. Solange er fliegt,
        kann ihn niemand annehmen. Das Ziel bleibt im Feld, am Boden rollt der Ball danach noch etwas weiter."""
        d = Vector2(direction) if Vector2(direction).length() > 0 else Vector2(p.facing)
        d = d.normalize()
        self.release_ball(p, d)
        ball = self.ball
        start = self.clamp_to_pitch(p.pos + d * CARRY_DIST, BALL_R)
        target = self.clamp_to_pitch(start + d * distance, BALL_R)
        dist = (target - start).length()
        flight = 0.55 + dist / 500          # Flugzeit in Sekunden
        peak = 8 + dist * 0.1               # höchster Punkt in Pixeln
        ball.pos = start
        ball.vel = (target - start) / flight  # in der Luft gibt es keine Reibung
        ball.z = 0.01
        ball.vz = 4 * peak / flight
        ball.g = 8 * peak / flight ** 2

    # ---------------------------------------------------------------- Bewegung

    def move_player(self, p, dt, controls):
        if p is self.controlled:
            wish = Vector2(controls.move)
            if wish.length() > 1:
                wish.scale_to_length(1)
            speed = SPEED_BALL if self.carrier is p else SPEED_FREE
            desired = wish * speed
            if wish.length() > 0.2:
                p.facing = wish.normalize()
        else:
            desired = self.ai_velocity(p, dt)
            if desired.length() > 5:
                p.facing = desired.normalize()
        p.vel = approach(p.vel, desired, ACCEL * dt)
        p.pos += p.vel * dt
        p.pos = self.clamp_player(p)

    def clamp_to_pitch(self, pos, margin):
        return Vector2(clamp(pos.x, PITCH.left + margin, PITCH.right - margin),
                       clamp(pos.y, PITCH.top + margin, PITCH.bottom - margin))

    def clamp_player(self, p):
        return self.clamp_player_pos(p.pos, p)

    def clamp_player_pos(self, position, p):
        pos = self.clamp_to_pitch(position, PLAYER_R)
        if p.keeper:  # der Torwart bleibt in seinem Strafraum
            d = attack_dir(p.team)
            goal_x = own_goal_x(p.team)
            low, high = sorted((goal_x + d * PLAYER_R, goal_x + d * BOX_DEPTH))
            pos.x = clamp(pos.x, low, high)
            pos.y = clamp(pos.y, PITCH.centery - BOX_HALF, PITCH.centery + BOX_HALF)
        return pos

    def separate_players(self):
        """Spieler schieben sich leicht auseinander, damit sie nicht aufeinander stehen."""
        n = len(self.players)
        for i in range(n):
            for j in range(i + 1, n):
                a, b = self.players[i], self.players[j]
                delta = b.pos - a.pos
                dist = delta.length()
                if 0 < dist < 6:
                    push = delta / dist * ((6 - dist) / 2)
                    a.pos -= push
                    b.pos += push

    def keep_distance_from_keeper(self, dt):
        """Hat ein Torwart den Ball, werden die Gegner (auch du) aus einer Zone um ihn herausgeschoben."""
        keeper = self.carrier
        if keeper is None or not keeper.keeper:
            return
        for p in self.players:
            if p.team == keeper.team:
                continue
            away = p.pos - keeper.pos
            dist = away.length()
            if dist >= KEEPER_SPACE:
                continue
            push = min(KEEPER_SPACE - dist, KEEPER_PUSH * dt)
            radial = away / dist if dist > 0 else Vector2(attack_dir(keeper.team), 0)
            # Gerade weg vom Torwart; geht das nicht (Spieler steht am Spielfeldrand), seitlich oder zur Feldmitte hin
            for direction in (radial, Vector2(0, 1 if away.y >= 0 else -1), Vector2(attack_dir(keeper.team), 0)):
                moved = self.clamp_player_pos(p.pos + direction * push, p)
                if (moved - keeper.pos).length() > dist + 1e-6:
                    p.pos = moved
                    break

    # ---------------------------------------------------------------- Ball

    def update_ball(self, dt, controls):
        ball = self.ball
        ball.prev = Vector2(ball.pos)
        if self.carrier is not None:
            c = self.carrier
            ball.pos = self.clamp_to_pitch(c.pos + c.facing * CARRY_DIST, BALL_R)
            ball.vel = Vector2()
            return
        if ball.airborne:  # hoher Ball: Flug nach Wurfparabel ohne Reibung, beim Aufkommen verliert er Tempo
            ball.vz -= ball.g * dt
            ball.z += ball.vz * dt
            ball.pos += ball.vel * dt
            if ball.z <= 0:
                ball.z = ball.vz = 0.0
                ball.vel *= LANDING_DAMP
            self.bounce_ball()
            return
        if ball.curve_button and ball.curve_time > 0 and ball.speed > 20:
            held = controls.shoot_held if ball.curve_button == 'shoot' else controls.pass_held
            if held:
                direction = ball.vel / ball.speed
                lateral = controls.move.dot(Vector2(-direction.y, direction.x))  # >0: nach links der Flugrichtung
                ball.vel = ball.vel.rotate_rad(CURVE_RATE * lateral * dt)
                ball.curve_time -= dt
            else:
                ball.curve_button = None
        elif ball.curve_button:
            ball.curve_button = None
        ball.pos += ball.vel * dt
        ball.vel *= math.exp(-BALL_FRICTION * dt)
        if ball.speed < 4:
            ball.vel = Vector2()
        self.bounce_ball()

    def bounce_ball(self):
        """Der Ball prallt an Seiten- und Torlinien ab, nur durch die Toröffnung kommt er hinaus (ins Netz)."""
        ball, r = self.ball, BALL_R
        if ball.pos.y < PITCH.top + r:
            ball.pos.y, ball.vel.y = PITCH.top + r, abs(ball.vel.y) * 0.7
        elif ball.pos.y > PITCH.bottom - r:
            ball.pos.y, ball.vel.y = PITCH.bottom - r, -abs(ball.vel.y) * 0.7
        in_mouth = GOAL_TOP <= ball.pos.y <= GOAL_BOTTOM and ball.z <= CROSSBAR
        if ball.pos.x < PITCH.left + r and not in_mouth and ball.pos.x >= PITCH.left - 1:
            ball.pos.x, ball.vel.x = PITCH.left + r, abs(ball.vel.x) * 0.7
        elif ball.pos.x > PITCH.right - r and not in_mouth and ball.pos.x <= PITCH.right + 1:
            ball.pos.x, ball.vel.x = PITCH.right - r, -abs(ball.vel.x) * 0.7
        # im Netz: Seitennetz und Rückwand
        if ball.pos.x < PITCH.left - 1 or ball.pos.x > PITCH.right + 1:
            ball.pos.y = clamp(ball.pos.y, GOAL_TOP + r, GOAL_BOTTOM - r)
            ball.pos.x = clamp(ball.pos.x, PITCH.left - GOAL_DEPTH + r, PITCH.right + GOAL_DEPTH - r)
            ball.vel *= 0.9

    def resolve_possession(self):
        ball = self.ball
        if self.carrier is None:
            if ball.airborne:
                return  # ein hoher Ball kann erst nach der Landung angenommen oder abgewehrt werden
            for p in sorted(self.players, key=lambda q: (q.pos - ball.pos).length()):
                if p.no_pickup > 0:
                    continue
                dist = (p.pos - ball.pos).length()
                if p.keeper:
                    if dist > KEEPER_REACH:
                        continue
                    if ball.speed <= KEEPER_CATCH_SPEED:
                        self.claim(p)
                        return
                    if ball.block_cd <= 0 and (ball.last_kicker is None or ball.last_kicker.team != p.team):
                        self.keeper_parry(p)
                        return
                elif ball.speed <= CLAIM_MAX_SPEED:  # Pässe und langsame Bälle nimmt ein Feldspieler leicht an
                    if dist <= PICKUP_R:
                        self.claim(p)
                        return
                elif (ball.block_cd <= 0 and p not in ball.tested and p is not ball.last_kicker
                      and (ball.last_kicker is None or ball.last_kicker.team != p.team)
                      and point_segment_distance(p.pos, ball.prev, ball.pos) <= SHOT_BLOCK_R):
                    # Ein harter Schuss ist schwer zu stoppen: Er muss fast genau im Weg liegen, und auch dann klappt es nur manchmal.
                    ball.tested.add(p)
                    if self.rng.random() < SHOT_BLOCK_CHANCE:
                        ball.vel = ball.vel.rotate(self.rng.uniform(-70, 70)) * 0.35  # Schuss wird abgefälscht
                        ball.block_cd = 0.3
                        ball.last_kicker = p
                        p.no_pickup = 0.25  # der Ball rollt weg, er bleibt nicht sofort am Fuss
                        return
        else:
            c = self.carrier
            if c.keeper:
                return  # den Torwart kann man nicht anlaufen
            for o in self.players:
                if o.team == c.team or o.keeper or o.tackle_cd > 0:
                    continue
                ai = o is not self.controlled
                if ai and (o.commit <= 0 or c.protect > 0):
                    continue  # Computerspieler grätschen nur, wenn sie dazu ansetzen, und nicht gegen einen frisch angenommenen Ball
                if (o.pos - c.pos).length() <= TACKLE_R:
                    o.tackle_cd = AI_TACKLE_COOLDOWN if ai else TACKLE_COOLDOWN
                    o.commit = 0.0
                    if self.rng.random() < (AI_TACKLE_CHANCE if ai else TACKLE_CHANCE):
                        c.no_pickup = 0.6
                        self.claim(o)
                        return

    def claim(self, p):
        self.carrier = p
        self.ball.vel = Vector2()
        self.ball.curve_button = None
        self.ball.last_kicker = p
        p.hold = 0.0
        if p.team == HUMAN_TEAM:
            p.protect = PROTECT_TIME

    def keeper_parry(self, keeper):
        """Der Torwart wehrt einen harten Schuss ab (meistens) oder greift daneben."""
        ball = self.ball
        ball.block_cd = 0.4
        if self.rng.random() < 0.7:
            away = Vector2(attack_dir(keeper.team), 0).rotate(self.rng.uniform(-45, 45))
            ball.vel = away * max(70.0, ball.speed * 0.45)
            ball.last_kicker = keeper
            keeper.no_pickup = 0.3

    def check_goal(self):
        ball = self.ball
        if self.carrier is not None or not GOAL_TOP <= ball.pos.y <= GOAL_BOTTOM or ball.z > CROSSBAR:
            return
        scorer = RED if ball.pos.x < PITCH.left - 1 else BLUE if ball.pos.x > PITCH.right + 1 else None
        if scorer is not None:
            self.score[scorer] += 1
            self.last_scorer = scorer
            self.state = 'goal'
            self.timer = GOAL_PAUSE

    # ---------------------------------------------------------------- Computerspieler

    def update_chasers(self):
        """Pro Team die zwei Feldspieler, die auf den Ball gehen (ohne den, den du steuerst)."""
        ball_ref = self.carrier.pos if self.carrier is not None else self.ball.pos + self.ball.vel * 0.25
        for team in (BLUE, RED):
            candidates = [p for p in self.players_of(team, field_only=True) if p is not self.controlled]
            candidates.sort(key=lambda p: (p.pos - ball_ref).length())
            self.chasers[team] = candidates[:2]

    def ai_velocity(self, p, dt):
        carrier = self.carrier
        base = AI_FACTOR * (SPEED_BALL if carrier is p else SPEED_FREE) * p.speed_factor
        if p.keeper:
            return self.keeper_velocity(p, dt, base * 1.1)
        if carrier is p:
            return self.carrier_velocity(p, dt, base)
        p.plan_t -= dt
        p.commit = max(0.0, p.commit - dt)
        if p.plan is None or p.plan_t <= 0:  # Reaktionszeit: das Ziel wird nur alle paar Zehntelsekunden neu bestimmt
            p.plan_t = self.rng.uniform(*REACTION)
            self.ai_decide(p)
        live = p.commit > 0 or (carrier is None and p in self.chasers[p.team])  # Zweikampf und freier Ball: sofort reagieren
        target = self.ai_target(p) if live else p.plan
        to = target - p.pos
        dist = to.length()
        if dist < 2:
            return Vector2()
        return to.normalize() * base * min(1.0, dist / 10)  # vor dem Ziel abbremsen

    def ai_decide(self, p):
        """Neues Laufziel mit kleiner Ungenauigkeit; der erste Verteidiger entscheidet, ob er zum Zweikampf ansetzt."""
        carrier = self.carrier
        if (carrier is not None and carrier.team != p.team and self.chasers[p.team][:1] == [p]
                and p.commit <= 0 and p.tackle_cd <= 0 and (carrier.pos - p.pos).length() < 40
                and self.rng.random() < COMMIT_CHANCE):
            p.commit = COMMIT_TIME
        noise = Vector2(self.rng.uniform(-5, 5), self.rng.uniform(-5, 5))
        p.plan = self.clamp_to_pitch(self.ai_target(p) + noise, 8)

    def ai_target(self, p):
        """Wo der Spieler hin will: anbieten, wenn das eigene Team den Ball hat, sonst pressen, absichern oder Raum decken."""
        carrier, ball = self.carrier, self.ball
        home = self.home_position(p)
        goal = Vector2(own_goal_x(p.team), PITCH.centery)
        if carrier is not None and carrier.team == p.team:
            target = self.support_target(p, carrier, home)
        elif carrier is None:  # freier Ball: die zwei Nächsten gehen hin, die anderen halten ihre Position
            target = ball.pos + ball.vel * 0.25 if p in self.chasers[p.team] else home
        else:
            chasers = self.chasers[p.team]
            behind = goal - carrier.pos
            behind = behind.normalize() if behind.length() else Vector2(attack_dir(p.team), 0)
            if chasers and p is chasers[0]:  # erster Verteidiger: auf Abstand zwischen Ball und Tor, nur manchmal ein Zweikampf
                target = carrier.pos + carrier.vel * 0.2 if p.commit > 0 else carrier.pos + behind * PRESS_DIST
            elif len(chasers) > 1 and p is chasers[1]:  # zweiter: sichert dahinter ab
                target = carrier.pos + behind * (PRESS_DIST + 18) + Vector2(0, (PITCH.centery - carrier.pos.y) * 0.2)
            else:
                target = home
        return self.clamp_to_pitch(target, 8)

    def support_target(self, p, carrier, home):
        """Laufwege bei eigenem Ballbesitz: Stürmer läuft in die Tiefe, Aussen bleiben breit und vor dem Ball,
        der Mittelfeldspieler bietet sich dahinter an, Abwehrspieler schieben nach."""
        d = attack_dir(p.team)
        c = carrier.pos
        if p.index == 4:      # Stürmer: vor den Ball, zur anderen Seite als der Ballführer
            target = Vector2(c.x + d * 60, PITCH.centery + (PITCH.centery - c.y) * 0.6)
        elif p.index in (2, 3):  # Aussen: breit und etwas vor dem Ball
            lane = PITCH.top + (0.14 if p.index == 2 else 0.86) * PITCH.h
            target = Vector2(c.x + d * 36, lane)
        elif p.index == 1:    # Mittelfeld: hinter dem Ball anbieten, ein Stück zur Mitte versetzt
            target = Vector2(c.x - d * 40, c.y + (PITCH.centery - c.y) * 0.5 + (18 if c.y < PITCH.centery else -18))
        else:
            target = home + Vector2(d * 30, 0)
        for t in self.players_of(p.team, field_only=True):  # nicht aufeinander stehen
            if t is p:
                continue
            away = target - t.pos
            if 0 < away.length() < 24:
                target += away.normalize() * (24 - away.length())
        if (target - c).length() < 28:  # nicht direkt auf den Ballführer
            away = target - c
            target = c + (away.normalize() if away.length() else Vector2(d, 0)) * 28
        return target

    def carrier_velocity(self, p, dt, speed):
        """Ballführender Computerspieler: aufs Tor schiessen, passen oder dribbeln."""
        d = attack_dir(p.team)
        goal = Vector2(opp_goal_x(p.team), PITCH.centery)
        to_goal = goal - p.pos
        opponents = [o for o in self.players if o.team != p.team]
        p.think -= dt
        if p.think <= 0:
            p.think = self.rng.uniform(0.25, 0.5)
            if to_goal.length() < SHOOT_RANGE:
                self.ai_shoot(p, goal)
                return Vector2()
            pressed = any(not o.keeper and (o.pos - p.pos).length() < 16 for o in opponents)
            if (pressed or self.rng.random() < 0.12) and self.ai_pass(p, opponents):
                return Vector2()
        if any(not o.keeper and (o.pos - p.pos).length() < 14 for o in opponents) and self.rng.random() < AI_TOUCH_ERROR * dt:
            self.kick(p, Vector2(p.facing), 70)  # schlechte Ballmitnahme unter Druck: der Ball springt weg
            return Vector2()
        direction = to_goal.normalize() if to_goal.length() else Vector2(d, 0)
        for o in opponents:  # Gegnern ausweichen
            away = p.pos - o.pos
            dist = away.length()
            if 0 < dist < 22:
                direction += away.normalize() * ((22 - dist) / 22 * 1.4)
        if p.pos.y < PITCH.top + 14:
            direction.y += 0.6
        elif p.pos.y > PITCH.bottom - 14:
            direction.y -= 0.6
        return direction.normalize() * speed if direction.length() else Vector2()

    def ai_shoot(self, p, goal):
        """Schuss in die Torecke, die vom gegnerischen Torwart weiter weg ist."""
        keeper = next(k for k in self.players if k.keeper and k.team != p.team)
        corner_y = GOAL_TOP + 7 if keeper.pos.y > PITCH.centery else GOAL_BOTTOM - 7
        aim = Vector2(goal.x, corner_y + self.rng.uniform(-4, 4))
        self.kick(p, (aim - p.pos).rotate(self.rng.uniform(-AI_SHOOT_ERROR, AI_SHOOT_ERROR)), SHOOT_SPEED)

    def ai_pass(self, p, opponents):
        """Pass zum besten freien Mitspieler. Gibt False zurück, wenn keiner in Frage kommt."""
        d = attack_dir(p.team)
        best, best_score = None, 5.0
        for t in self.players_of(p.team, field_only=True):
            if t is p:
                continue
            dist = (t.pos - p.pos).length()
            if not 25 <= dist <= 140:
                continue
            if any(not o.keeper and point_segment_distance(o.pos, p.pos, t.pos) < 9 for o in opponents):
                continue  # Passlinie nicht frei
            score = (t.pos.x - p.pos.x) * d - dist * 0.2
            if score > best_score:
                best, best_score = t, score
        if best is None:
            return False
        aim = best.pos + best.vel * 0.4
        direction = (aim - p.pos).rotate(self.rng.uniform(-AI_PASS_ERROR, AI_PASS_ERROR))  # Pässe sind nicht perfekt
        self.kick(p, direction, clamp((aim - p.pos).length() * BALL_FRICTION * 1.15 + 30, 90, 190))
        return True

    def keeper_velocity(self, k, dt, speed):
        d = attack_dir(k.team)
        goal_x = own_goal_x(k.team)
        home_x = goal_x + d * 7
        ball = self.ball
        if self.carrier is k:  # Ball gehalten: kurz warten, dann abwerfen
            k.hold += dt
            if k.hold > 1.0:
                self.keeper_distribute(k)
            return Vector2()
        target_y = ball.pos.y
        if self.carrier is None and ball.vel.x * d < -20:  # der Ball fliegt aufs eigene Tor: Auftreffpunkt schätzen
            t = (home_x - ball.pos.x) / ball.vel.x
            target_y = ball.pos.y + ball.vel.y * t + k.aim_error
        target = Vector2(home_x, clamp(target_y, GOAL_TOP - 2, GOAL_BOTTOM + 2))
        if self.carrier is None and ball.speed < 90 and abs(ball.pos.x - goal_x) < 60 and abs(ball.pos.y - PITCH.centery) < 45:
            target = Vector2(ball.pos)  # langsamer Ball im Strafraum: herauslaufen
        to = target - k.pos
        dist = to.length()
        if dist < 1.5:
            return Vector2()
        return to.normalize() * speed * min(1.0, dist / 6)

    def keeper_distribute(self, k):
        """Der Torwart schlägt den Ball hoch zu einem freien Mitspieler, sonst weit nach vorne."""
        opponents = [o for o in self.players if o.team != k.team and not o.keeper]
        free = [t for t in self.players_of(k.team, field_only=True)
                if (t.pos - k.pos).length() > 40
                and all((o.pos - t.pos).length() > 20 and point_segment_distance(o.pos, k.pos, t.pos) > 10 for o in opponents)]
        if free:
            target = self.rng.choice(free)
            aim = target.pos + target.vel * 0.4
            self.lob(k, aim - k.pos, (aim - k.pos).length())
        else:  # niemand frei: weit nach vorne in die Mitte schlagen
            aim = Vector2(k.pos.x + attack_dir(k.team) * 150, PITCH.centery + self.rng.uniform(-40, 40))
            self.lob(k, aim - k.pos, (aim - k.pos).length())

    # ---------------------------------------------------------------- Anzeige-Hilfen

    def clock_text(self):
        seconds = int(math.ceil(self.time_left))
        return f'{seconds // 60}:{seconds % 60:02d}'

    def result_text(self):
        blue, red = self.score
        if blue == red:
            return f'Unentschieden {blue}:{red}'
        return f'{"Blau" if blue > red else "Rot"} gewinnt {max(blue, red)}:{min(blue, red)}'


# ---------------------------------------------------------------- Eingabe

SHOOT_KEYS = (pygame.K_x, pygame.K_j, pygame.K_SPACE)
PASS_KEYS = (pygame.K_c, pygame.K_k)
SHOOT_BUTTONS = (1, 2)                # B oder X auf einem Xbox-Gamepad
PASS_BUTTONS = (0, 3)                 # A oder Y


class Input:
    """Liest Tastatur und Gamepad. Frisch gedrückte Knöpfe gelten für genau einen Aufruf von read()."""

    def __init__(self):
        self.joysticks = {}
        self.shoot_pressed = False
        self.pass_pressed = False
        self.any_pressed = False          # für das Menü: irgendein Gamepad-Knopf
        pygame.joystick.init()
        for index in range(pygame.joystick.get_count()):
            self.add_joystick(index)

    def add_joystick(self, index):
        try:
            joystick = pygame.joystick.Joystick(index)
            self.joysticks[joystick.get_instance_id()] = joystick
        except pygame.error:
            pass

    def handle_event(self, event):
        if event.type == pygame.KEYDOWN:
            if event.key in SHOOT_KEYS:
                self.shoot_pressed = True
            elif event.key in PASS_KEYS:
                self.pass_pressed = True
        elif event.type == pygame.JOYBUTTONDOWN:
            self.any_pressed = True
            if event.button in SHOOT_BUTTONS:
                self.shoot_pressed = True
            elif event.button in PASS_BUTTONS:
                self.pass_pressed = True
        elif event.type == pygame.JOYDEVICEADDED:
            self.add_joystick(event.device_index)
        elif event.type == pygame.JOYDEVICEREMOVED:
            self.joysticks.pop(event.instance_id, None)

    def read(self):
        keys = pygame.key.get_pressed()
        move = Vector2(int(bool(keys[pygame.K_RIGHT] or keys[pygame.K_d])) - int(bool(keys[pygame.K_LEFT] or keys[pygame.K_a])),
                       int(bool(keys[pygame.K_DOWN] or keys[pygame.K_s])) - int(bool(keys[pygame.K_UP] or keys[pygame.K_w])))
        shoot_held = any(keys[k] for k in SHOOT_KEYS)
        pass_held = any(keys[k] for k in PASS_KEYS)
        for joystick in self.joysticks.values():
            try:
                stick = Vector2(joystick.get_axis(0), joystick.get_axis(1)) if joystick.get_numaxes() >= 2 else Vector2()
                if joystick.get_numhats() > 0:
                    hat = joystick.get_hat(0)
                    if hat != (0, 0):
                        stick = Vector2(hat[0], -hat[1])
                if stick.length() > DEADZONE and move.length() == 0:
                    move = stick
                shoot_held = shoot_held or any(joystick.get_button(b) for b in SHOOT_BUTTONS if b < joystick.get_numbuttons())
                pass_held = pass_held or any(joystick.get_button(b) for b in PASS_BUTTONS if b < joystick.get_numbuttons())
            except pygame.error:
                continue
        if move.length() > 1:
            move.scale_to_length(1)
        move = Vector2(-move.y, move.x)  # das Feld ist um 90° gedreht: Stick nach oben = in Angriffsrichtung (+x)
        controls = Controls(move, self.shoot_pressed, self.pass_pressed, shoot_held, pass_held)
        self.shoot_pressed = self.pass_pressed = False
        return controls


# ---------------------------------------------------------------- Anzeige


def choose_scale():
    """Ganzzahlige Vergrösserung, bei der das Fenster auf den Bildschirm passt."""
    try:
        width, height = pygame.display.get_desktop_sizes()[0]
    except (pygame.error, IndexError):
        width, height = 1280, 720
    return max(1, min(int(width * 0.92) // W, int(height * 0.88) // H, 6))


class FussballApp:
    """Fenster, Eingabe und Zeichnen. Modi: menu, play (auch nach dem Abpfiff, solange das Ergebnis steht)."""

    def __init__(self, scale=None, seed=None):
        pygame.init()
        pygame.display.set_caption('Fussball')
        self.scale = scale or choose_scale()
        self.window = pygame.display.set_mode((W * self.scale, H * self.scale))
        self.canvas = pygame.Surface((W, H))
        self.clock = pygame.time.Clock()
        self.font_big = pygame.font.Font(None, 14 * self.scale)
        self.font = pygame.font.Font(None, 9 * self.scale)
        self.font_small = pygame.font.Font(None, 6 * self.scale)
        self.input = Input()
        self.seed = seed
        self.mode = 'menu'
        self.paused = False
        self.match = None
        self.running = True
        self.accumulator = 0.0
        self.time = 0.0
        self.cam_x = float(PITCH.centerx)  # Feldposition (Längsrichtung), die in der Bildmitte liegt

    def new_match(self):
        self.match = Match(random.Random(self.seed))
        self.mode = 'play'
        self.paused = False
        self.accumulator = 0.0
        self.cam_x = float(PITCH.centerx)

    # ---------------------------------------------------------------- Ablauf

    def handle_event(self, event):
        self.input.handle_event(event)
        if event.type == pygame.QUIT:
            self.running = False
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                self.running = False
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                if self.mode == 'menu' or self.match.state == 'over':
                    self.new_match()
            elif event.key == pygame.K_p and self.mode == 'play':
                self.paused = not self.paused
        elif event.type == pygame.JOYBUTTONDOWN:
            if self.mode == 'menu' or self.match.state == 'over':
                self.new_match()

    def step(self, dt):
        """Spielzeit um dt Sekunden voranbringen (in festen Schritten)."""
        self.time += dt
        if self.mode != 'play' or self.paused:
            self.input.read()  # frisch gedrückte Knöpfe verwerfen
            return
        controls = self.input.read()
        self.accumulator += min(dt, 0.05)
        while self.accumulator >= STEP:
            self.match.update(STEP, controls)
            controls = replace(controls, shoot_pressed=False, pass_pressed=False)
            self.accumulator -= STEP
        self.update_camera(dt)

    def update_camera(self, dt):
        """Die Kamera folgt dem Ball (etwas voraus in seiner Flugrichtung) und bleibt im Feld samt Toren."""
        match = self.match
        lead = match.ball.vel.x * 0.3
        if match.carrier is not None:
            lead += match.carrier.vel.x * 0.5
        target = match.ball.pos.x + clamp(lead, -60, 60)
        low = PITCH.left - GOAL_DEPTH - 8 + VIEW_H / 2
        high = PITCH.right + GOAL_DEPTH + 8 - VIEW_H / 2
        rate = 12 if match.state == 'kickoff' else 5  # nach einem Tor springt die Kamera schnell zur Mitte
        self.cam_x += (clamp(target, low, high) - self.cam_x) * min(1.0, rate * dt)

    def run(self):
        while self.running:
            dt = self.clock.tick(60) / 1000
            for event in pygame.event.get():
                self.handle_event(event)
            self.step(dt)
            self.draw()
        pygame.quit()

    # ---------------------------------------------------------------- Zeichnen

    # Das Feld ist um 90° gedreht: Spielfeld-y läuft nach rechts, Spielfeld-x nach oben (Blau greift nach oben an).

    def sx(self, y):
        return MARGIN_X + (y - PITCH.top)

    def sy(self, x):
        return VIEW_CY - (x - self.cam_x)

    def to_screen(self, pos):
        return round(self.sx(pos.y)), round(self.sy(pos.x))

    def srect(self, x0, y0, x1, y1):
        """Rechteck des Spielfelds (von x0,y0 bis x1,y1) auf der Zeichenfläche."""
        left, right = sorted((round(self.sx(y0)), round(self.sx(y1))))
        top, bottom = sorted((round(self.sy(x0)), round(self.sy(x1))))
        return pygame.Rect(left, top, right - left, bottom - top)

    def draw_pitch(self):
        """Der sichtbare Ausschnitt des Spielfelds mit Rasenstreifen, Linien und Toren."""
        c = self.canvas
        c.fill(OUTSIDE)
        for i, x in enumerate(range(PITCH.left, PITCH.right, 40)):
            c.fill(GRASS_DARK if i % 2 else GRASS_LIGHT, self.srect(x, PITCH.top, min(x + 40, PITCH.right), PITCH.bottom))
        pygame.draw.rect(c, LINE, self.srect(PITCH.left, PITCH.top, PITCH.right, PITCH.bottom), 1)
        mid = self.sy(PITCH.centerx)
        pygame.draw.line(c, LINE, (self.sx(PITCH.top), mid), (self.sx(PITCH.bottom) - 1, mid))
        center = (round(self.sx(PITCH.centery)), round(mid))
        pygame.draw.circle(c, LINE, center, 32, 1)
        c.fill(LINE, (center[0] - 1, center[1] - 1, 2, 2))
        for left_side in (True, False):
            sign = 1 if left_side else -1
            goal_line = PITCH.left if left_side else PITCH.right
            for depth, half in ((BOX_DEPTH, BOX_HALF), (18, 32)):  # Strafraum und Torraum
                far = goal_line + sign * depth
                pygame.draw.rect(c, LINE, self.srect(goal_line, PITCH.centery - half, far, PITCH.centery + half), 1)
            spot = (round(self.sx(PITCH.centery)), round(self.sy(goal_line + sign * 36)))
            c.fill(LINE, (spot[0], spot[1], 1, 1))  # Elfmeterpunkt
            outer = goal_line - sign * GOAL_DEPTH
            net = self.srect(outer, GOAL_TOP, goal_line, GOAL_BOTTOM)
            c.fill((38, 70, 44), net)
            for ny in range(net.top, net.bottom, 2):
                for nx in range(net.left + (ny // 2) % 2, net.right, 2):
                    c.set_at((nx, ny), (96, 128, 100))
            pygame.draw.rect(c, LINE, net, 1)
            for post_y in (GOAL_TOP, GOAL_BOTTOM):
                c.fill((250, 250, 250), (round(self.sx(post_y)) - 1, round(self.sy(goal_line)) - 1, 2, 2))

    def draw_player(self, p):
        cx, cy = self.to_screen(p.pos)
        facing = Vector2(p.facing.y, -p.facing.x)  # Blickrichtung auf dem Bildschirm
        colors = KEEPER_COLORS if p.keeper else TEAM_COLORS
        shirt = colors[p.team]
        dark = tuple(max(0, c - 70) for c in shirt)
        pygame.draw.circle(self.canvas, (25, 70, 30), (cx + 1, cy + 2), 4)  # Schatten
        pygame.draw.circle(self.canvas, dark, (cx, cy), 4)
        pygame.draw.circle(self.canvas, shirt, (cx, cy), 3)
        hx, hy = round(facing.x * 2), round(facing.y * 2)
        self.canvas.fill(SKIN, (cx - 1 + hx, cy - 1 + hy, 3, 3))
        moving = p.vel.length() > 8
        if moving and int(self.time * 10) % 2:  # Füsse wechseln beim Laufen
            self.canvas.set_at((cx - 2 - round(facing.x * 2), cy + 3), (30, 30, 30))
        elif moving:
            self.canvas.set_at((cx + 2 - round(facing.x * 2), cy + 3), (30, 30, 30))

    def draw_world(self):
        match = self.match
        self.draw_pitch()
        for p in sorted(match.players, key=lambda q: self.sy(q.pos.x)):  # weiter unten im Bild steht weiter vorne
            self.draw_player(p)
        ball = match.ball
        bx, by = self.to_screen(ball.pos)
        height = int(ball.z)
        pygame.draw.circle(self.canvas, (25, 70, 30), (bx + 1, by + 2), 2)  # Schatten bleibt am Boden
        pygame.draw.circle(self.canvas, (250, 250, 250), (bx, by - height), 3 if height > 10 else 2)
        self.canvas.set_at((bx, by - height), (40, 40, 40))
        target = match.aim_target()
        if target is not None:  # Zielhilfe beim Aufladen des Abschlags: Linie und Kreuz an der Landestelle
            start = Vector2(self.to_screen(match.carrier.pos))
            end = Vector2(self.to_screen(target))
            steps = max(1, int((end - start).length() // 6))
            for i in range(1, steps):
                point = start + (end - start) * (i / steps)
                self.canvas.set_at((int(point.x), int(point.y)), (255, 235, 120))
            tx, ty = int(end.x), int(end.y)
            pygame.draw.line(self.canvas, (255, 235, 120), (tx - 3, ty - 3), (tx + 3, ty + 3))
            pygame.draw.line(self.canvas, (255, 235, 120), (tx - 3, ty + 3), (tx + 3, ty - 3))
        if match.controlled is not None and match.state != 'over':  # Markierung über deinem Spieler
            x, y = self.to_screen(match.controlled.pos)
            y += -11 + int(math.sin(self.time * 8) * 1.5)
            pygame.draw.polygon(self.canvas, (20, 20, 20), [(x - 4, y - 1), (x + 4, y - 1), (x, y + 5)])
            pygame.draw.polygon(self.canvas, (255, 255, 255), [(x - 3, y), (x + 3, y), (x, y + 4)])
        if match.carrier is not None and match.carrier.keeper and match.state == 'play':  # Zone, die die Gegner freihalten
            pygame.draw.circle(self.canvas, (150, 200, 150), self.to_screen(match.carrier.pos), int(KEEPER_SPACE), 1)
        pygame.draw.rect(self.canvas, HUD_BG, (0, 0, W, HUD_H))

    def text(self, font, message, center, color=(255, 255, 255), shadow=True):
        image = font.render(message, True, color)
        rect = image.get_rect(center=(center[0] * self.scale, center[1] * self.scale))
        if shadow:
            self.window.blit(font.render(message, True, (10, 25, 14)), rect.move(self.scale, self.scale))
        self.window.blit(image, rect)

    def draw(self):
        if self.mode == 'menu':
            self.draw_menu()
        else:
            self.draw_world()
            pygame.transform.scale(self.canvas, self.window.get_size(), self.window)
            self.draw_hud()
        pygame.display.flip()

    def draw_menu(self):
        self.draw_pitch()
        pygame.transform.scale(self.canvas, self.window.get_size(), self.window)
        shade = pygame.Surface(self.window.get_size(), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 150))
        self.window.blit(shade, (0, 0))
        self.text(self.font_big, 'FUSSBALL', (W / 2, 66), (250, 220, 60))
        lines = ['Du bist Blau und spielst nach oben, 5 gegen 5.',
                 'Laufen: Pfeile oder WASD / Stick',
                 'Schuss: X, J oder Leertaste (Stick = Richtung)',
                 'Kurve: Knopf nach dem Schuss halten, seitlich lenken',
                 'Pass: C oder K',
                 'Torwart: Schuss halten = weiter, loslassen = hoher Ball',
                 'Wer den Ball hat, ist etwas langsamer.',
                 'P: Pause   Esc: Ende']
        for i, line in enumerate(lines):
            self.text(self.font_small, line, (W / 2, 104 + i * 14))
        if int(self.time * 2) % 2 == 0:
            self.text(self.font, 'Enter oder Gamepad-Knopf: Anpfiff', (W / 2, 238), (250, 220, 60))

    def draw_hud(self):
        match = self.match
        self.text(self.font, f'BLAU {match.score[BLUE]} : {match.score[RED]} ROT', (W / 2, 11))
        self.text(self.font, match.clock_text(), (28, 11))
        if self.paused:
            self.text(self.font_big, 'PAUSE', (W / 2, H / 2))
        elif match.state == 'kickoff':
            self.text(self.font_big, 'ANSTOSS', (W / 2, HUD_H + 30))
        elif match.state == 'goal':
            who = 'BLAU' if match.last_scorer == BLUE else 'ROT'
            self.text(self.font_big, f'TOR für {who}!', (W / 2, H / 2 - 8), (250, 220, 60))
        elif match.state == 'over':
            self.text(self.font_big, 'ABPFIFF', (W / 2, H / 2 - 24), (250, 220, 60))
            self.text(self.font, match.result_text(), (W / 2, H / 2))
            self.text(self.font_small, 'Enter: neues Spiel   Esc: beenden', (W / 2, H / 2 + 22))


def main():
    FussballApp().run()


if __name__ == '__main__':
    sys.exit(main())
